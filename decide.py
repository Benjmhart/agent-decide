#!/usr/bin/env python3
"""decide: every agent's pending decision, on every machine you reach, answered from one screen.

  decide              the screen: each question in turn, Claude Code question-tool style; o jumps to the agent's chat
  decide ask          an agent: its question for you, JSON on stdin (decide schema shows the format)
  decide again        the screen over your earlier answers, newest first: answer one again (p in the screen does too)
  decide grill        the screen with grill rounds only (plain `decide` shows them after the quick decisions)
  decide stop         Claude's Stop hook: a reply asking the user something, with no question filed, is held for `decide ask`
  decide expire       take the defaults whose time has come, and tell agents of their errands past deadline (`decide expire install`: a timer, every minute)
  decide schema       the JSON format
  decide done         an agent: its question was settled another way (you answered in the chat): remove it
  decide hooks [remove]   Claude Code's AskUserQuestion hooks in ~/.claude/settings.json (its questions show up too)
  decide pre|post     run by those hooks
  decide relay TARGET...           one round: TARGET's answers for this machine applied, this machine's questions and
                                   errands pushed to it (a machine TARGET can't ssh to; it only connects out)
  decide relay install TARGET...   that every minute (a systemd user timer; without systemd, a crontab line)

decide reads no screen and runs no model: it shows only the question files agents write (one per pane, in
~/.local/state/decide/). Machines: ~/.config/decide/machines ("name ssh-target" per line), else what the connectors
know. Agents: through connectors, executables named decide-connector-NAME on PATH (herdr and tmux ship here; the
interface is in connectors/decide-connector-herdr). Standard library only, Python 3.10+.
"""
import contextlib, datetime, glob, json, os, re, shlex, shutil, socket, subprocess, sys, textwrap, time
from concurrent.futures import ThreadPoolExecutor
try:
    import curses
except ImportError:  # Windows: py -m pip install windows-curses
    curses = None

HOST = socket.gethostname().split(".")[0]
STATE_ROOT = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
MACHINES_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "decide", "machines")
PREFIX = "decide-connector-"
# A systemd timer or cron starts `decide expire` and `decide relay` with a bare PATH: the connectors and what they call
# (herdr) are often in ~/.local/bin, where commands sent over ssh look too. Last, so nothing of the caller's is shadowed
_bin = os.path.expanduser("~/.local/bin")
if _bin not in os.environ.get("PATH", "").split(os.pathsep):
    os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH") or os.defpath, _bin])


# --- the registry: machines from a file, agents through connectors (decide needs no particular multiplexer) ---------
# A connector is any executable named decide-connector-NAME on PATH (connectors/decide-connector-herdr describes the
# interface). decide runs it on the agent's own machine, over ssh for another.
def connectors():
    """The connectors on this machine's PATH, herdr first (the one an old question file without "via" used)."""
    found = {f[len(PREFIX):] for d in os.environ.get("PATH", "").split(os.pathsep) if os.path.isdir(d)
             for f in os.listdir(d) if f.startswith(PREFIX) and os.access(os.path.join(d, f), os.X_OK)}
    return sorted(found, key=lambda c: (c != "herdr", c))


def connect(m, ms, via, *args, timeout=15):
    """Run connector `via` with args on machine m ("" here); its stdout. RuntimeError when it fails. A relayed machine:
    its agents from its last snapshot; a prompt or keys queued in its outbox; nothing else."""
    if relayed(m, ms):
        if args[0] == "agents":
            return json.dumps(relay_bundle(m).get("agents", {}).get(via, []))
        if args[0] not in RELAY_VERBS:
            raise RuntimeError(f"{m} is reached by relay only: no {args[0]} over it")
        relay_op(m, {"op": "connect", "via": via, "args": list(args)})
        return ""
    cmd = [PREFIX + via, *args]
    if m:
        cmd = SSH + [ms[m][1], 'PATH="$HOME/.local/bin:$PATH" ' + shlex.join(cmd)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or f"{PREFIX}{via} {args[0]} failed")
    return r.stdout


def machines():
    """{label: (name shown, ssh target)}: this machine ("") and the others, from the machines file (one "name
    ssh-target" per line, # comments) or, without one, from the connectors that know machines (herdr's list)."""
    out = {"": (HOST, None)}
    for f in glob.glob(os.path.join(RELAY_DIR, "*.json")):   # a machine that relays to this one (ssh can't reach it)
        name = os.path.basename(f)[:-5]
        with contextlib.suppress(OSError):
            if name != HOST and time.time() - os.path.getmtime(f) < RELAY_FRESH:
                out[name] = (name, "relay")
    try:
        for ln in open(MACHINES_FILE, encoding="utf-8"):
            f = ln.split("#")[0].split()
            if len(f) >= 2 and f[0] != HOST:
                out.setdefault(f[0], (f[0], f[1]))
        return out
    except OSError:
        pass
    for c in connectors():
        try:
            for x in json.loads(connect("", out, c, "machines", timeout=10)):
                if x["name"] != HOST:
                    out.setdefault(x["name"], (x["name"], x["ssh"]))
        except (RuntimeError, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            pass
    return out


def whoami():
    """(connector, agent id) of the agent this process runs in, or (None, None). The pane comes from this process's
    ancestry (ident.py) where it shows one; a connector's answer (its environment) only where it doesn't. A claimed
    pane that isn't the one this runs in is refused (exit)."""
    import ident
    me = ident.whoami()
    for c in [me["via"]] if me else connectors():
        try:
            said = connect("", {}, c, "whoami", timeout=5).strip()
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            continue
        if me and said != me["pane"]:
            sys.exit(f"refused: this runs in {me['via']} pane {me['pane']} ({me['repo']}), not {said}: an agent speaks "
                     "only as itself")
        return c, said
    return (me["via"], me["pane"]) if me else (None, None)


def submit(machine, pane, text, via="herdr", ms=None):
    """Send text to the agent as a prompt."""
    connect(machine, ms or {}, via, "prompt", pane, text, timeout=20)


def jump(machine, pane, via="herdr"):
    """Show the agent's chat: the connector runs here and knows how to reach the other machine. Its message, if any."""
    try:
        return connect("", {}, via, "jump", machine, pane, timeout=25).strip()
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        return str(e)


ARROWS = {"A": "up", "B": "down", "C": "right", "D": "left"}


def rest(scr):
    """Whatever else is already waiting, read until 30 ms pass quiet. A hand never has the next key queued; a paste does."""
    got = ""
    scr.timeout(30)
    try:
        while True:
            n = scr.get_wch()
            got += n if isinstance(n, str) else ""
    except curses.error:
        pass
    finally:
        scr.timeout(1000)
    return got


def key(scr, paste=False):
    """One key as a name or a character; None when the screen's timeout passes first. A paste (keys already queued
    behind this one) is never keys: dropped, or with paste=True (a typed line) all of it as text, newlines as spaces
    (a pasted multi-line error must not press keys, nor send its lines as notes)."""
    try:
        c = scr.get_wch()
    except curses.error:
        return None
    if isinstance(c, str) and c != "\x1b":
        scr.nodelay(True)
        try:
            more = scr.get_wch()
        except curses.error:
            more = None
        scr.timeout(1000)
        if more is not None:
            text = c + (more if isinstance(more, str) else "") + rest(scr)
            return re.sub(r"[\r\n\t]+", " ", text) if paste else None
    if c in (curses.KEY_UP, curses.KEY_DOWN):
        return "up" if c == curses.KEY_UP else "down"
    if c in ("\n", "\r", curses.KEY_ENTER):
        return "enter"
    if c in ("\x7f", "\b", curses.KEY_BACKSPACE):
        return "backspace"
    if c == "\x1b":
        scr.nodelay(True)
        seq = ""
        try:
            while len(seq) < 4:
                n = scr.get_wch()
                seq += n if isinstance(n, str) else ""
                if seq[-1:].isalpha():
                    break
        except curses.error:
            pass
        finally:
            scr.timeout(1000)   # back to decide's 1 s redraw, never blocking
        if seq in ("[5~", "[6~"):
            return "pgup" if seq == "[5~" else "pgdn"
        return ARROWS.get(seq[-1:], "esc") if seq[:1] in ("[", "O") else "esc"
    if c in (curses.KEY_PPAGE, curses.KEY_NPAGE):
        return "pgup" if c == curses.KEY_PPAGE else "pgdn"
    return c


def write_durable(path, text):
    """Write a file so a crash or a power cut leaves the old one or the new one, never half of it: a temporary file,
    fsync, then rename over."""
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(path + ".tmp", path)


DRAFT = os.path.join(STATE_ROOT, "decide", "typing.txt")   # in decide/: a sandbox allows writes per folder


def prompt(scr, label, esc=""):
    """A line typed at the bottom; Esc returns esc. What is typed is kept in DRAFT as it is typed, so a crash (a pane
    killed, the screen's own bug) loses none of it: the next prompt starts from it, marked recovered."""
    curses.curs_set(1)
    s = ""
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname(DRAFT), exist_ok=True)
        s = open(DRAFT, encoding="utf-8").read()
        if s:
            label = "(recovered from a crash; Esc clears) " + label
    while True:
        with contextlib.suppress(OSError):
            write_durable(DRAFT, s) if s else os.remove(DRAFT)
        h, w = scr.getmaxyx()   # each time: the pane may have been resized while typing (it crashed: wmove ERR)
        with contextlib.suppress(curses.error):   # a pane too small to draw in: keep the typing, draw again later
            scr.move(h - 1, 0)
            scr.clrtoeol()
            scr.addstr(h - 1, 0, (label + s)[-max(1, w - 1):])
        c = key(scr, paste=True)
        if c == "enter":
            break
        if c == "esc":
            s = None
            break
        if c == "backspace":
            s = s[:-1]
        elif isinstance(c, str) and c not in ("up", "down", "left", "right") and c.isprintable():
            s += c
    curses.curs_set(0)
    with contextlib.suppress(OSError):
        os.remove(DRAFT)
    return esc if s is None else s.strip()


def wrap(text, w, attr=0, ind="", hang=None):
    """text as (row, attr) rows for a pane w wide, after ind. Each of its lines wraps on its own (lists and headings
    keep their line breaks), continued under its words: past the line's indent and list mark (- * 1.), or hang
    columns in when given (an option continues under its label)."""
    rows = []
    for line in text.split("\n"):
        sub = ind + " " * (hang if hang is not None else len(re.match(r"\s*(?:[-*+]\s+|\d+[.)]\s+)?", line)[0]))
        rows += [(ln[:w - 1], attr) for ln in textwrap.wrap(line, max(20, w - 1), initial_indent=ind,
                                                            subsequent_indent=sub[:w // 2]) or [ind]]
    return rows


def fit(R, upper, opts, a0, a1, hint, tail, off=0):
    """A card's rows, in R rows: upper (the context), opts (the choices; the chosen one is opts[a0:a1]), hint (the
    keys), tail (status and log), each a list of (text, attr). Fits: all of it, tail in the rows left. Taller: the
    hint on the last rows and the options above it (scrolled to the chosen one if they don't all fit); the context
    in the rows left, from line off, with a line saying how much more there is (PgUp/PgDn, [ ]). (rows, off kept in
    bounds)."""
    if len(upper) + len(opts) + 1 + len(hint) <= R:
        rows = upper + opts + [("", 0)] + hint
        return rows + tail[-(R - len(rows)):] if R > len(rows) else rows, 0
    hint = hint[-max(1, R // 3):]
    space = R - len(hint)
    n = min(len(opts), max(space - 4, a1 - a0, 1))   # the options, leaving the context 4 rows if they can
    first = max(0, min(a0, a1 - n, len(opts) - n))
    room = space - n - 1   # the context's rows, less the scroll line
    rows = []
    if room > 0:
        off = max(0, min(off, len(upper) - room))
        left = len(upper) - off - room
        rows = upper[off:off + room] + [(f"{'↑' if off else ' '}{'↓' if left > 0 else ' '} {off + max(0, left)} more lines"
                                         " · PgUp/PgDn or [ ] scroll", curses.A_BOLD if curses else 0)]
    else:
        off = 0
    return rows + opts[first:first + n] + hint, off


def scroll(scr, c, off):
    """A PgUp/PgDn ([ ]) key's new context offset, half a screen on; None for any other key."""
    if c not in ("pgup", "pgdn", "[", "]"):
        return None
    return off + (scr.getmaxyx()[0] // 2) * (-1 if c in ("pgup", "[") else 1)


def browse(scr, title, lines, sel=0):
    """Every open ask on one screen, one line each, to pick any rather than go through them in order: ↑/↓ move, Enter opens the chosen one, Tab/Esc/q goes back. Its index, or None."""
    if not lines:
        return None
    sel = max(0, min(sel, len(lines) - 1))
    while True:
        h, w = scr.getmaxyx()
        scr.erase()
        body = max(1, h - 3)
        top = max(0, min(sel - body // 2, len(lines) - body))
        scr.addstr(0, 0, f"{title}  ({len(lines)})"[:w - 1], curses.A_BOLD)
        for y, ln in enumerate(lines[top:top + body], 1):
            on = top + y - 1 == sel
            scr.addstr(y, 0, (("❯ " if on else "  ") + ln)[:w - 1], curses.A_REVERSE if on else 0)
        scr.addstr(h - 1, 0, "Enter open · ↑/↓ move · Tab/q back"[:w - 1], curses.A_DIM)
        scr.refresh()
        c = key(scr)
        if c in ("up", "k"):
            sel = (sel - 1) % len(lines)
        elif c in ("down", "j"):
            sel = (sel + 1) % len(lines)
        elif c == "enter":
            return sel
        elif c in ("\t", "esc", "q"):
            return None


# --- decide: every agent's pending decision, on every machine, answered from one screen ------------
# decide reads no screen and runs no model: it shows only question files the agents wrote, one per pane, in
# ~/.local/state/decide/. An agent writes one with `decide ask` (JSON on stdin: task, context, questions);
# Claude Code's AskUserQuestion writes one through a hook (`decide hooks`). An agent that asked in prose is prompted
# to restate it that way. Answers go back by the agent's own selector (keys, while its AskUserQuestion is open) or as
# a prompt, and the file is removed.
DECIDE_DIR = os.path.join(STATE_ROOT, "decide")
DECIDE_ASK = ("[decide] The user answers questions from one screen now. Your last reply looked like a question to them. "
              "If it isn't a decision they must make now (a list of what still waits on them, something only they can do: "
              "file that with `errands add`, an offer for later such as \"if X, tell me\", or a question they have already "
              "answered), file nothing: say in one line that you have no question for them, and end your turn. Otherwise restate it as "
              "a decide question: pipe JSON into `decide ask` (run `decide schema` for the format: the task's number and "
              "name, 2-4 sentences of context, each question with its options and your recommendation, or \"answer\": "
              "\"short\" or \"long\" for one they answer in their own words). In your reply, "
              "write the same question out in full too (what happened, the options and their tradeoffs, your "
              "recommendation), so they can answer in your chat; don't just point them to decide. Then end your turn.")
DECIDE_SCHEMA = """{"task": {"id": "story 0.15", "title": "macOS support"},
 "context": "2-4 sentences: what happened, why it needs the user, what each choice costs.",
 "questions": [{"header": "0.15 AC7", "question": "How should 0.15 close?", "multiSelect": false,
   "options": [{"label": "Merge, route to 0.21", "description": "Ships today; the flaky test moves to 0.21", "recommended": true},
               {"label": "Hold 0.15 for green", "description": "Clean close, but blocks 0.16 a day or more"}]},
   {"header": "0.16 name", "question": "What should the 0.16 release be called in the changelog?", "answer": "short"}],
 "link": {"url": "optional: the page the question is about", "browser": "personal",
          "point": [{"text": "Merge pull request", "label": "this merges it"}, {"sel": "#checks", "label": "the flaky test"}],
          "js": "optional: run in the page as it opens, e.g. await fill('Title', 'Fix the flaky test')"},
 "from": "optional: 2026-12-09 or 2026-12-09 09:00: hidden from the user until then (when it becomes relevant)",
 "repo": "optional: defaults to this folder's git repo"}
A grill round (rounds of questions, each with your recommendation): give each question "recommend" (your
recommended answer, worded so "yes" accepts it) in place of "options"; the question itself carries its own context
(what it is about, the choices a/b/c, 80+ characters), so one round can cover unrelated topics. They answer yes, in
their own words ("a, with mini bosses b"), or Y: yes to all the rest. Number the headers (Q1, Q2...); the task's title
names the topic and the round ("Rocketpunch M2 controls, round 2 of ~3"). Rounds show after quick decisions.
"last": true on the final round (the one confirming the brief): decide closes after it instead of waiting 3 minutes.
A default with a deadline (optional, 3+ days away): "default": {"at": "2026-12-21 09:00", "category": "code", "undo": "revert the
commit"}: unanswered by then, your recommendation is taken, logged, and you are prompted; you carry on with it from now.
Every question needs your recommendation; no default for money, publishing, security or taste (category checked).
Required: task.id and task.title; context of 2-4 full sentences (the user answers from the card alone, without your
chat; with several questions, it covers each one: no row, ticket or term they must already know);
each question with 2+ options, each option a description of its tradeoff; exactly one option recommended, or
"no_recommendation": "why" on the question. A question with no choices to offer (a name, a value, their view, an
explanation) takes "answer": "short" (one line, typed on the card) or "long" (paragraphs, written in their editor)
instead of options; a "suggestion" (optional) shows what you would write. The user can always type their own answer or open your pane: don't add
those as options. "link" (optional): the user opens that page from the card, in that browser (a name from tabs' browsers
file), with the "point" targets marked by point-here and "js" run first (fill(FIELD, VALUE) in scope: FIELD a label,
placeholder, name or "css:SELECTOR"; fill the form, leave submitting to the user); leave the tab unopened yourself. Also write the question out in full in
your reply: they may answer in your chat (then run `decide done`).
`decide done` withdraws your question; a new `decide ask` replaces it."""


def decide_file(pane):
    return os.path.join(DECIDE_DIR, pane.replace(":", "_") + ".json")


# A default with a deadline (Ben 2026-12-17): unanswered by "at", the agent's own recommendation is taken, logged, and
# the agent told; meanwhile it works on that assumption. Never for what can't be taken back or is the user's alone.
NO_DEFAULT = re.compile(r"money|pay|spend|cost|price|buy|purchas|publi|post|release|send|secur|secret|credential|"
                        r"password|permission|access|taste|design|style|brand|tone", re.I)


DEFAULT_MIN_DAYS = 3


def default_valid(d):
    df = d["default"]
    if not isinstance(df, dict):
        return '"default" is {"at": ..., "category": ..., "undo": ...}'
    if not from_time(df.get("at")):
        return '"default": "at" is when the default is taken, an ISO date and time ("2026-12-18 09:00")'
    shown = time.time()   # a hidden card ("from") is shown only then: its 3 days count from there
    with contextlib.suppress(TypeError, ValueError):
        shown = max(shown, datetime.datetime.strptime(from_time(d.get("from")), "%Y-%m-%dT%H:%M:%S%z").timestamp())
    soonest = shown + DEFAULT_MIN_DAYS * 86400   # Ben 2026-12-17: a card's deadline is never less than 3 days
    if datetime.datetime.strptime(from_time(df["at"]), "%Y-%m-%dT%H:%M:%S%z").timestamp() < soonest:
        return (f'"default": "at" is {DEFAULT_MIN_DAYS} days after the user first sees it at the soonest (they may be '
                f'away that long): {time.strftime("%Y-%m-%d %H:%M", time.localtime(soonest))} or later')
    cat = str(df.get("category") or "").strip()
    if not cat:
        return ('"default": "category" names what kind of question this is (code, docs, scope, order, tooling...); '
                'it is checked: money, publishing, security and taste questions take no default')
    if NO_DEFAULT.search(cat):
        return (f'"default": no default for a {cat} question (money, publishing, security and taste are the user\'s '
                'alone): ask without "default" and wait for the answer')
    if len(str(df.get("undo") or "").strip()) < 15:
        return '"default": "undo" says how you reverse what you do on the default if the user answers otherwise'
    for i, q in enumerate(d["questions"], 1):
        if not (q.get("recommend") or q.get("suggestion") or any(o.get("recommended") for o in q.get("options") or [])):
            return (f'"default": question {i} has no recommendation (a recommended option, "recommend", or a '
                    '"suggestion" for an open question): the default is your own stated plan, nothing else')
    return None


def default_answers(d):
    """The answers the default gives: each question's recommendation."""
    out = []
    for q in d["questions"]:
        if q.get("recommend"):
            out.append(("yes", None))
        elif q.get("answer"):
            out.append(("typed", q["suggestion"]))
        else:
            n = next(n for n, o in enumerate(q["options"], 1) if o.get("recommended"))
            out.append(("ticks", {n}) if q.get("multiSelect") else ("pick", n))
    return out


def decide_expire(now=None):
    """`decide expire` (a timer, every minute): each question here whose default's time has passed takes its default:
    the agent is prompted with it, it is logged in decide's history (so `decide again` can still change it), and the
    question is removed. Messages."""
    out = []
    for f in sorted(glob.glob(os.path.join(DECIDE_DIR, "*.json"))):
        try:
            d = json.load(open(f, encoding="utf-8"))
            at = datetime.datetime.strptime(d["default"]["at"], "%Y-%m-%dT%H:%M:%S%z")
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if at.timestamp() > (now or time.time()):
            continue
        ag, t = d.get("agent") or {}, d.get("task") or {}
        a = {"machine": "", "pane_id": ag.get("pane"), "workspace": ag.get("repo") or "?", "host": HOST,
             "via": ag.get("via") or "herdr"}
        said = answer_text(d, default_answers(d))
        if not decide_remove("", None, a["pane_id"] or "", d.get("id"), "claim"):
            continue   # being answered right now, or gone
        try:
            submit("", a["pane_id"], via=a["via"], text=(
                f"[decide] No answer by {d['default']['at']}: your default is taken ({t.get('id')}):\n" + "\n".join(said)
                + "\nCarry on with it. It is logged; if the user answers otherwise later, it reaches you as a change: "
                f"undo then as you said ({d['default']['undo']})."))
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            decide_remove("", None, a["pane_id"], d.get("id"), "back")
            out.append(f"{a['workspace']} ({a['pane_id']}): default due, agent not reached ({e}); tried again next run")
            continue
        decide_remove("", None, a["pane_id"], d.get("id"))
        with contextlib.suppress(OSError):
            remember("decide", {"agent": a, "card": d, "said": said, "default": True})
        out.append(f"{a['workspace']} ({a['pane_id']}): default taken: " + "; ".join(said))
    return out


def decide_valid(d):
    """The reason a question file is not usable, or None."""
    if not isinstance(d, dict):
        return "not a JSON object"
    t = d.get("task")
    if not (isinstance(t, dict) and str(t.get("id") or "").strip() and str(t.get("title") or "").strip()):
        return 'task needs "id" (its number) and "title" (its name)'
    ctx = str(d.get("context") or "").strip()
    if len(ctx) < 100 or len(re.findall(r"[.!?](\s|$)", ctx)) < 2:
        return ('"context" needs 2-4 full sentences (100+ characters): what happened, why it needs the user, what is '
                'at stake. They answer from this card alone, without your chat')
    qs = d.get("questions")
    if not (isinstance(qs, list) and qs):
        return '"questions" needs at least one question'
    for i, q in enumerate(qs, 1):
        if not (isinstance(q, dict) and str(q.get("question") or "").strip()):
            return f'question {i} needs "question"'
        if "answer" in q:   # an open question: typed, not picked
            if q["answer"] not in ("short", "long") or "options" in q or "recommend" in q:
                return f'question {i}: "answer" is "short" or "long", and takes the place of "options"'
            body = re.sub(r"^[^?:]{1,80}:\s*", "", q["question"].strip())   # "Juspay: show it?" asks "show it?"
            if q["answer"] == "long" and (YESNO.match(body) or CHOICES.search(body)):
                return (f'question {i} ({q.get("header") or q["question"][:30]}): it is answered yes/no or by a pick, '
                        'not in paragraphs: "options" (one recommended), or "recommend" (worded so "yes" takes it; Enter '
                        'says yes, they can still type). "long" is for what only their paragraphs can say')
            continue
        if "recommend" in q:   # a grill question: "yes" takes the recommendation, anything else is typed
            if not str(q["recommend"] or "").strip() or "options" in q or "answer" in q:
                return (f'question {i}: "recommend" is your recommended answer, worded so "yes" accepts it; it takes '
                        'the place of "options" and "answer"')
            if len(q["question"]) < 80:
                return (f'question {i} ({q.get("header") or q["question"][:30]}): a grill question carries its own '
                        'context: write what it is about and the choices in full sentences (80+ characters)')
            continue
        os_ = q.get("options")
        if not (isinstance(os_, list) and len(os_) >= 2 and all(isinstance(o, dict) and str(o.get("label") or "").strip() for o in os_)):
            return f'question {i} needs at least two "options", each with a "label"'
        if not all(len(str(o.get("description") or "").strip()) >= 15 for o in os_):
            return (f'question {i}: every option needs a "description" with its tradeoff: what it costs or risks, '
                    'what it gets')
        n = sum(bool(o.get("recommended")) for o in os_)
        if n > 1:
            return f"question {i}: at most one option is recommended"
        if n == 0 and not str(q.get("no_recommendation") or "").strip():
            return (f'question {i}: mark the option you recommend ("recommended": true), or say in "no_recommendation" '
                    'why you cannot')
        words = re.findall(r"[a-z0-9][\w.\-]{4,}", q["question"].lower()) + re.findall(r"[\w.\-]{3,}", str(q.get("header") or "").lower())
        if len(qs) > 1 and len(q["question"]) < 80 and not any(w in (ctx + " " + str(t["id"]) + " " + str(t["title"])).lower() for w in words):
            # a short question about a row or term the context never names can't be answered from the card
            return (f'question {i} ({q.get("header") or q["question"][:30]}) is about something "context" never '
                    'mentions: say there what it is and why it needs the user, or write the question as full sentences')
        if not isinstance(q.get("multiSelect", False), bool):
            return f'question {i}: "multiSelect" is true or false'
    if "default" in d:
        why = default_valid(d)
        if why:
            return why
    if "from" in d and not from_time(d["from"]):
        return '"from" is an ISO date or date and time ("2026-12-09" or "2026-12-09 09:00"), when the user should first see it'
    if "link" in d:
        import tabs
        return tabs.link_valid(d["link"])
    return None


def when(iso):
    """'2026-12-06 14:05 (3h ago)' from a stored "%Y-%m-%dT%H:%M:%S%z" time, so a stale entry shows; '' when unreadable."""
    try:
        t = datetime.datetime.strptime(iso, "%Y-%m-%dT%H:%M:%S%z")
    except (TypeError, ValueError):
        return ""
    s = max(0, time.time() - t.timestamp())
    age = f"{int(s // 86400)}d" if s >= 86400 else f"{int(s // 3600)}h" if s >= 3600 else f"{int(s // 60)}m"
    return f"{t.astimezone():%Y-%m-%d %H:%M} ({age} ago)"


def from_time(text):
    """A "from" time as stored ("%Y-%m-%dT%H:%M:%S%z"): an ISO date or date and time ("2026-12-09", "2026-12-09 09:00",
    with a zone or this machine's); None when unreadable. A date alone is that day's start."""
    try:
        t = datetime.datetime.fromisoformat(str(text).strip())
    except ValueError:
        return None
    return (t if t.tzinfo else t.astimezone()).strftime("%Y-%m-%dT%H:%M:%S%z")


HISTORY_KEEP = 200


def remember(name, entry):
    """Add to a short history in STATE_ROOT/NAME/history.jsonl (decide's answers, errands' closed errands), so the
    screens can go back to one. The newest HISTORY_KEEP are kept."""
    entry = dict(entry, at_time=time.time(), at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    old = history(name)[-(HISTORY_KEEP - 1):]
    path = history_file(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        fh.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in old + [entry])
    os.replace(path + ".tmp", path)


def history_file(name):
    """STATE_ROOT/NAME/history.jsonl: inside the folder (decide/, errands/), the one place a sandboxed agent may write."""
    return os.path.join(STATE_ROOT, name, "history.jsonl")


def history(name):
    """That history, oldest first; unreadable lines are left out."""
    out = []
    with contextlib.suppress(OSError):
        f = history_file(name)
        old = os.path.join(STATE_ROOT, f"{name}-history.jsonl")   # before 0.37: beside the folder; read until rewritten
        for ln in open(f if os.path.exists(f) else old, encoding="utf-8"):
            with contextlib.suppress(ValueError):
                out.append(json.loads(ln))
    return out


def later(x):
    """An errand's or a question's "from" time when it is still ahead (it stays hidden until then), else None."""
    with contextlib.suppress(TypeError, ValueError):
        t = datetime.datetime.strptime(x.get("from"), "%Y-%m-%dT%H:%M:%S%z")
        if t.timestamp() > time.time():
            return t
    return None


def git_repo(cwd):
    try:
        top = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=5)
        return os.path.basename(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else os.path.basename(cwd)
    except (OSError, subprocess.TimeoutExpired):
        return os.path.basename(cwd)


def decide_write(d, pane, source, via="herdr"):
    d = dict(d, source=source, id=os.urandom(4).hex(), asked_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
             agent={"repo": d.get("repo") or git_repo(os.getcwd()), "machine": HOST, "pane": pane, "via": via})
    os.makedirs(DECIDE_DIR, exist_ok=True)
    f = decide_file(pane)
    with open(f + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(f + ".tmp", f)
    return f


def decide_ask(text):
    """`decide ask`: validate the agent's JSON and write its pane's question file. A message, or exit 1 with why."""
    via, pane = whoami()
    if not pane:
        sys.exit(f"decide ask: no connector here knows this agent (connectors on PATH: {', '.join(connectors()) or 'none'};"
                 " run it from an agent in herdr or tmux)")
    try:
        d = json.loads(text)
    except ValueError as e:
        sys.exit(f"decide ask: not JSON: {e}")
    why = decide_valid(d)
    if why:
        sys.exit(f"decide ask: {why}\n\n{DECIDE_SCHEMA}")
    if "from" in d:
        d["from"] = from_time(d["from"])
    if "default" in d:
        d["default"]["at"] = from_time(d["default"]["at"])
    lost = []
    with contextlib.suppress(OSError, ValueError, AttributeError, TypeError):
        asked = {q.get("question") for q in d["questions"]}
        lost = [q.get("question") for q in json.load(open(decide_file(pane), encoding="utf-8")).get("questions", [])
                if q.get("question") not in asked]
    decide_write(d, pane, "ask", via)
    if any(q.get("recommend") for q in d["questions"]) and not later(d):
        msg = ("decide ask: grill round written. Keep it out of your chat: say in one line that the round is in decide "
               "(how many questions, on what) and end your turn. Their answers arrive as one prompt, in their own words "
               "(\"yes\" names your recommendation). Write what is settled into your brief file, then ask the next round "
               "the same way (decide waits 3 minutes for it), until nothing is open; the last round (\"last\": true) asks them to confirm "
               "the brief. If they answer in your chat instead, run `decide done`.")
    elif d.get("default"):
        msg = (f"decide ask: written, with your default at {d['default']['at']}. Write the question out in full in your "
               "reply (and that you go with your recommendation unless they answer by then), then carry on now on "
               "your recommendation: it is your stated plan. At that time decide prompts you that the default was "
               "taken. If they answer otherwise first, their answer arrives as a prompt: undo as you said.")
    elif later(d):
        msg = (f"decide ask: written; the user sees it from {d['from']} (hidden until then). Say so in your reply, "
               "with the question in full, and end your turn. Their answer arrives as a prompt; `decide done` withdraws it.")
    else:
        msg = ("decide ask: written. Now write the same question out in full in your reply (context, options with their "
               "tradeoffs, your recommendation) so the user can answer in your chat, and end your turn. Their answer "
               "arrives as a prompt. If they answer in the chat, or the question no longer matters, run `decide done`.")
    if lost:   # one card per pane: what the old one asked and this one doesn't is gone unless the agent asks it again
        msg += ("\nIt is REPLACING your earlier card, whose questions this one leaves out:\n" + "".join(f"  - {q}\n" for q in lost)
                + "If they are still open, ask again with them and these on one card, word for word: the "
                "user may have answered some already, and decide keeps an answer only for the same question.")
    return msg


def decide_hook(when):
    """Claude's hooks: PreToolUse on AskUserQuestion writes the pane's file from the tool's own questions (no task or
    context: AskUserQuestion has none); PostToolUse on it, and any prompt, removes a selector's file. A `decide ask`
    file stays through prompts: a /loop wakeup or a notice from another tool is a prompt too, and would delete the
    question before the user saw it. decide removes it with the answer; `decide done` too."""
    if when != "pre" and not glob.glob(os.path.join(DECIDE_DIR, "*.json")):
        return   # the usual case on every prompt: no question waiting here, no connector started
    via, pane = whoami()
    if not pane:
        return
    if when == "pre":
        try:
            ti = json.load(sys.stdin).get("tool_input") or {}
        except ValueError:
            return
        qs = [{"header": q.get("header", ""), "question": q.get("question", ""), "multiSelect": bool(q.get("multiSelect")),
               "options": [{"label": o.get("label", "").removesuffix(" (Recommended)"), "description": o.get("description", ""),
                            "recommended": o.get("label", "").endswith("(Recommended)")} for o in q.get("options") or []]}
              for q in ti.get("questions") or []]
        if qs:
            decide_write({"task": {}, "context": "", "questions": qs}, pane, "selector", via)
    else:
        try:
            ev = json.load(sys.stdin).get("hook_event_name", "")
        except ValueError:
            ev = ""
        try:
            if ev == "UserPromptSubmit" and json.load(open(decide_file(pane), encoding="utf-8")).get("source") == "ask":
                return
        except (OSError, ValueError):
            pass
        try:
            os.remove(decide_file(pane))
        except OSError:
            pass


# The Stop hook (Ben 2026-12-17, agent momentum): a turn that ends asking the user something in its chat only is
# held until the agent files it with `decide ask`, so no question drowns under later output in the chat. The check is
# herdr-queues' ❓ (asks_text there): the last paragraph asks with "?" or a request, and is no offer for later.
ASK = re.compile(r"\b(?:tell me|let me know|reply with|send me|your call)\b|(?:^|[.!:]\s+|\n\s*(?:[-*]|\d+\.)?\s*)"
                 r"(?:(?:then|now|please|so),?\s+)*(?:reply|run|confirm|choose|pick|approve|paste|answer|decide|type)\b", re.I)
CODE = re.compile(r"^(?:```|    |\t)")
OFFER = re.compile(r"\s*(?:[-*]|\d+\.)?\s*(?:\*\*)?(?:if|when|whenever|once|as soon as)\b", re.I)
QUOTED = re.compile(r'"[^"\n]*"|“[^”\n]*”|`[^`\n]*`')


def asks_text(text):
    paras = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    while len(paras) > 1 and CODE.match(paras[-1]):
        paras.pop()
    last = QUOTED.sub("", paras[-1] if paras else "")
    last = " ".join(x for x in re.split(r"(?<=[.!?])\s+|\n+", last) if "?" in x or not OFFER.match(x))
    return "?" in last or bool(ASK.search(last))


def last_reply(ev):
    """The text of this turn's last reply: the hook's own field, else the transcript's last assistant text."""
    if ev.get("last_assistant_message"):
        return ev["last_assistant_message"]
    with contextlib.suppress(OSError, TypeError):
        with open(ev["transcript_path"], "rb") as fh:
            fh.seek(max(0, os.path.getsize(ev["transcript_path"]) - 524288))
            lines = fh.read().splitlines()
        for ln in reversed(lines):
            with contextlib.suppress(ValueError):
                e = json.loads(ln)
                text = [c.get("text", "") for c in (e.get("message") or {}).get("content") or []
                        if isinstance(c, dict) and c.get("type") == "text"] if e.get("type") == "assistant" else []
                if text:
                    return text[-1]
    return ""


def decide_stop(stdin):
    """`decide stop`, Claude's Stop hook: the block (JSON to print) when the reply asks the user something and this
    pane has no question file; else None. Once per turn (stop_hook_active): the agent may say it has no question."""
    try:
        ev = json.loads(stdin)
    except ValueError:
        return None
    if ev.get("stop_hook_active") or not asks_text(last_reply(ev)):
        return None
    via, pane = whoami()
    if not pane or os.path.exists(decide_file(pane)):
        return None
    return json.dumps({"decision": "block", "reason": DECIDE_ASK})


# The relay: a machine kept outbound-only (nothing can ssh to it) shows its errands and questions on another. The
# relaying machine runs `decide relay TARGET` every minute: it takes TARGET's outbox (what the user did there with
# its items), applies what it allows, and pushes a snapshot (agents, questions, errands). TARGET shows
# the snapshot as one more machine; every write to that machine goes into the outbox instead of over ssh.
RELAY_DIR = os.path.join(STATE_ROOT, "relay")
RELAY_FRESH = 600   # s: an older snapshot means the relay stopped: its machine is not shown
RELAY_VERBS = ("prompt", "keys", "text")
# a card claimed by an answer from TARGET, by pane ("w1_p1"): False when it was no longer there to claim (answered
# here, its default taken, a new card), so that answer's keys and prompt are refused. A refusal is kept RELAY_HOLD s
# in TARGET's held file: an outbox taken between an answer's claim and its prompt refuses that prompt next round
RELAY_HELD = {}
RELAY_HOLD = 180


def relay_held(t, kept=None):
    """Load TARGET t's refusals into RELAY_HELD (kept None; their times back), or save RELAY_HELD's (kept: those times)."""
    f, now = os.path.join(RELAY_DIR, re.sub(r"[^\w.-]", "_", t) + ".held.json"), time.time()
    if kept is None:
        kept = {}
        with contextlib.suppress(OSError, ValueError, AttributeError):
            kept = {k: at for k, at in json.load(open(f, encoding="utf-8")).items() if now - at < RELAY_HOLD}
        RELAY_HELD.clear()
        RELAY_HELD.update(dict.fromkeys(kept, False))
        return kept
    os.makedirs(RELAY_DIR, exist_ok=True)
    write_durable(f, json.dumps({k: kept.get(k, now) for k, v in RELAY_HELD.items() if v is False}))


def relayed(m, ms):
    return bool(m) and (ms or {}).get(m, (None, None))[1] == "relay"


def relay_op(m, op):
    os.makedirs(RELAY_DIR, exist_ok=True)
    with open(os.path.join(RELAY_DIR, m + ".outbox.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(dict(op, at=time.time()), ensure_ascii=False) + "\n")


def relay_ops(m):
    """What the user did here for machine m that it has not applied yet (its outbox, and any it took but hasn't confirmed)."""
    ops = []
    for f in sorted(glob.glob(os.path.join(RELAY_DIR, m + ".outbox*.jsonl"))):
        with contextlib.suppress(OSError):
            for ln in open(f, encoding="utf-8"):
                with contextlib.suppress(ValueError):
                    ops.append(json.loads(ln))
    return ops


def relay_bundle(m):
    """Machine m's last snapshot, less what is already answered or closed here and on its way."""
    try:
        with open(os.path.join(RELAY_DIR, m + ".json"), encoding="utf-8") as fh:
            b = json.load(fh)
    except (OSError, ValueError):
        return {}
    er = b.setdefault("errands", {"errands": [], "scripts": []})
    for op in relay_ops(m):
        p = op.get("path") or ""
        if op.get("op") == "rm":
            b["decide"] = [x for x in b.get("decide", []) if ".local/state/decide/" + str(x.get("agent", {}).get("pane", "")).replace(":", "_") + ".json" != p]
            er["errands"] = [x for x in er.get("errands", []) if f".local/state/errands/{x.get('id')}.json" != p]
        elif op.get("op") == "write":
            with contextlib.suppress(ValueError, TypeError):
                er["errands"] = [x for x in er.get("errands", []) if f".local/state/errands/{x.get('id')}.json" != p] + [json.loads(op["content"])]
        elif op.get("op") == "append":
            er["scripts"] = [x for x in er.get("scripts", []) if x[0][:-3] + ".log" != p]
    return b


def relay_apply(op, src):
    """One op from TARGET's outbox, here, if it is one decide or errands makes: a prompt (marked as from src) or keys
    to one of this machine's agents, or removing/writing a question or errand file, or a line in a waiting
    script's log. Anything else is refused: TARGET can't reach past these. A message."""
    k, home = op.get("op"), os.path.expanduser("~")
    state = lambda p: os.path.join(STATE_ROOT, p[len(".local/state/"):])   # the op's path names it from $HOME
    if k == "connect":
        via, args = op.get("via"), op.get("args") or []
        if via not in connectors() or len(args) != 3 or args[0] not in RELAY_VERBS or not all(isinstance(x, str) for x in args):
            return f"refused: {str(args)[:60]}"
        if args[1] not in {a["pane_id"] for a in agents_on("", {"": (HOST, None)}, via)}:
            return f"refused: {args[1]} is no agent here"
        if RELAY_HELD.get(args[1].replace(":", "_")) is False:
            return f"refused: {args[1]}'s question was answered here or went first"
        if args[0] == "prompt":
            args = [args[0], args[1], args[2] + f"\n(relayed from {src})"]   # its [decide]/[errands] prefix stays first
        connect("", {}, via, *args, timeout=20)
        return f"{args[0]} to {args[1]}"
    p = op.get("path")
    if not isinstance(p, str):
        return "refused: no path"
    card = re.fullmatch(r"\.local/state/decide/([\w.-]+)\.json", p)
    cid = op.get("id") if isinstance(op.get("id"), str) and re.fullmatch(r"[\w-]{1,64}", op["id"]) else None   # it names a file
    if k == "claim" and card and cid:   # as a local answer claims it: the same rename
        ok = subprocess.run([sys.executable, "-c", CLAIM, "claim", state(p), cid], capture_output=True, timeout=15).returncode == 0
        RELAY_HELD[card[1]] = ok
        return f"claimed {p}" if ok else f"not claimed {p}: answered here or gone"
    if k == "rm" and re.fullmatch(r"\.local/state/(decide|errands)/[\w.-]+\.json", p):
        with contextlib.suppress(OSError, ValueError):   # a card's rm names its id: the agent's next card stays
            if not op.get("id") or json.load(open(state(p), encoding="utf-8")).get("id") == op["id"]:
                os.remove(state(p))
        if card and cid:   # the end of its claim, if it had one
            with contextlib.suppress(OSError):
                os.remove(state(p) + "." + cid)
            RELAY_HELD.pop(card[1], None)
        return f"removed {p}"
    if k == "write" and re.fullmatch(r"\.local/state/errands/\w+\.json", p):
        try:
            e = json.loads(op.get("content") or "")
        except ValueError:
            return "refused: not JSON"
        if not isinstance(e, dict) or f".local/state/errands/{e.get('id')}.json" != p:
            return "refused: not that errand"
        # an errand's check is a command `decide expire` runs here: only this machine sets it, a target never does
        old = {}
        with contextlib.suppress(OSError, ValueError):
            old = json.load(open(state(p), encoding="utf-8"))
        for k_ in ("check", "check_cwd"):
            e.pop(k_, None)
            if isinstance(old, dict) and k_ in old:
                e[k_] = old[k_]
        os.makedirs(os.path.dirname(state(p)), exist_ok=True)
        with open(state(p), "w", encoding="utf-8") as fh:
            fh.write(json.dumps(e, ensure_ascii=False, indent=1))
        return f"wrote {p}"
    if k == "append":
        ops = os.path.realpath(os.environ.get("ERRANDS_SCRIPTS") or os.environ.get("OPS") or os.path.join(home, ".local/state/ops"))
        f = os.path.realpath(os.path.expanduser(p))
        if os.path.dirname(f) == ops and f.endswith(".log") and os.path.exists(f[:-4] + ".sh") and isinstance(op.get("content"), str):
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(op["content"])
            return f"logged {p}"
    return f"refused: {k} {p[:60]}"


def relay_here():
    """This machine's snapshot: each connector's agents, the question files, the errands and waiting scripts."""
    import errands
    ags = {}
    for c in connectors():
        with contextlib.suppress(RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
            ags[c] = json.loads(connect("", {}, c, "agents"))
    return {"host": HOST, "at": time.time(), "agents": ags, "decide": decide_files("", {}),
            "errands": errands.probe("", {}) or {"errands": [], "scripts": []}}


def relay(targets):
    """`decide relay TARGET...`: one round per target: take its outbox for this machine, apply it, push a snapshot."""
    me = shlex.quote(HOST)
    for t in targets:
        take = ("cd .local/state/relay 2>/dev/null || exit 0; f=" + me + ".outbox.jsonl; [ -e \"$f\" ] && mv \"$f\" "
                + me + ".outbox.taking-$$.jsonl; for g in " + me + ".outbox.taking-*.jsonl; do [ -e \"$g\" ] && echo \"#FILE $g\" && cat \"$g\"; done; true")
        r = subprocess.run(SSH + [t, "sh -c " + shlex.quote(take)], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        if r.returncode:
            print(f"{t}: unreachable ({r.stderr.strip()[:120]})")
            continue
        taken, kept = [], relay_held(t)
        for ln in r.stdout.splitlines():
            if ln.startswith("#FILE "):
                taken.append(ln[6:].strip())
                continue
            try:
                op = json.loads(ln)
                said = relay_apply(op, t) if isinstance(op, dict) else "refused: not an op"
            except ValueError:
                said = "refused: not JSON"
            except Exception as x:   # one op failing (an agent gone) must not stop the rest
                said = f"failed ({x})"
            print(f"{t}: {said}")
        relay_held(t, kept)
        push = ("mkdir -p .local/state/relay && cd .local/state/relay && cat > " + me + ".json.tmp && mv " + me + ".json.tmp "
                + me + ".json" + "".join(" && rm -f " + shlex.quote(f) for f in taken if re.fullmatch(r"[\w.-]+", f)))
        r = subprocess.run(SSH + [t, "sh -c " + shlex.quote(push)], input=json.dumps(relay_here(), ensure_ascii=False), capture_output=True, text=True, timeout=30)
        print(f"{t}: snapshot " + ("pushed" if r.returncode == 0 else f"not pushed ({r.stderr.strip()[:120]})"))


def timer_install(name, args, what):
    """A systemd user timer: `decide ARGS...` every minute, as decide-NAME. Without systemctl, the crontab line."""
    cmd = shlex.join([sys.executable, os.path.abspath(__file__), *args])
    if not shutil.which("systemctl"):
        print(f"no systemd here: add this line with `crontab -e` to {what} every minute:\n* * * * * {cmd} >/dev/null 2>&1")
        return
    d = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user")
    os.makedirs(d, exist_ok=True)
    changed = False   # run on every setup pass: an unchanged unit is left alone (no reload, no restart)
    for f, text in ((f"decide-{name}.service", f"[Unit]\nDescription=decide {name}: {what}\n\n[Service]\nType=oneshot\n"
                     "ExecStart=" + cmd + "\n"),
                    (f"decide-{name}.timer", f"[Unit]\nDescription=decide {name} every minute\n\n[Timer]\nOnBootSec=1min\n"
                     "OnUnitActiveSec=1min\n\n[Install]\nWantedBy=timers.target\n")):
        path = os.path.join(d, f)
        with contextlib.suppress(OSError):
            if open(path, encoding="utf-8").read() == text:
                continue
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        changed = True
    if changed:
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    on = subprocess.run(["systemctl", "--user", "is-active", "--quiet", f"decide-{name}.timer"]).returncode == 0
    if changed or not on:
        subprocess.run(["systemctl", "--user", "enable", "--now", f"decide-{name}.timer"], check=True)
    print(f"decide-{name}.timer {'on' if changed or not on else 'already on, unchanged'}: every minute, {what} "
          f"(journalctl --user -u decide-{name})")


def relay_install(targets):
    timer_install("relay", ["relay", *targets], "this machine's questions and errands to " + " ".join(targets))


READ_FILES = ("import glob, json, os; d = os.path.join(os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state'), 'decide'); "
              "out = []\nfor f in glob.glob(os.path.join(d, '*.json')):\n  try: out.append(json.load(open(f, encoding='utf-8')))\n"
              "  except (OSError, ValueError): pass\nprint(json.dumps(out))")


def decide_files(m, ms):
    """The question files on machine m (here, over ssh, or its relay snapshot); None when it can't be reached."""
    if relayed(m, ms):
        return relay_bundle(m).get("decide", [])
    if not m:
        out = []
        for f in glob.glob(os.path.join(DECIDE_DIR, "*.json")):
            try:
                with open(f, encoding="utf-8") as fh:
                    out.append(json.load(fh))
            except (OSError, ValueError):
                pass
        return out
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", ms[m][1], "python3 -c " + shlex.quote(READ_FILES)],
                           capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


# an answer claims its card by renaming it first, so decide_send and `decide expire` never both answer one, and a late
# remove never takes the agent's next card; "back" gives back a claim whose answer didn't go, "done" ends it
CLAIM = ("import json, os, sys\nhow, p, i = sys.argv[1:4]\nc = p + '.' + i\n"
         "if how == 'claim':\n try: os.rename(p, c)\n except OSError: sys.exit(1)\n"
         " try: ok = json.load(open(c, encoding='utf-8')).get('id') == i\n except (OSError, ValueError): ok = False\n"
         " if not ok: os.replace(c, p) if not os.path.exists(p) else os.remove(c)\n sys.exit(0 if ok else 1)\n"
         "try: os.replace(c, p) if how == 'back' and not os.path.exists(p) else os.remove(c)\nexcept OSError: pass\n")


def decide_remove(m, ms, pane, cid, how="done"):
    """Claim ("claim"), give back ("back") or remove ("done") pane's card cid on machine m. True once claimed."""
    rel = ".local/state/decide/" + pane.replace(":", "_") + ".json"
    if relayed(m, ms):   # its machine claims the card and removes it later, only while the file still holds cid
        if how in ("claim", "done"):
            relay_op(m, {"op": "rm" if how == "done" else "claim", "path": rel, "id": cid})
        return True
    cmd = ["python3", "-c", CLAIM, how, rel, str(cid)]
    if m:
        cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", ms[m][1], shlex.join(cmd)]
    else:
        cmd[0], cmd[4] = sys.executable, decide_file(pane)
    try:
        return subprocess.run(cmd, capture_output=True, timeout=15, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def agents_on(m, ms, via=None):
    """The agents on machine m from every connector here (or just `via`), in decide's own terms."""
    out = []
    for c in [via] if via else connectors():
        try:
            ags = json.loads(connect(m, ms, c, "agents"))
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
            continue
        out += [{"pane_id": a["id"], "workspace": a.get("name") or a["id"], "agent": a.get("agent"),
                 "agent_status": a.get("state") or "unknown", "state_change_seq": a.get("seq"),
                 "asked_in_prose": bool(a.get("asked_in_prose")), "stalled": a.get("stalled"), "via": c, "machine": m,
                 "host": ms[m][0]}
                for a in ags if isinstance(a, dict) and a.get("id")]
    return out


LAST = {}   # machine: its cards at the last poll that reached it


def gather(m, ms, asked):
    """[(agent, file or None, note)] on machine m: each live agent's question file (a selector's only while it is
    blocked on it); a blocked agent with none ("open the pane"); an agent that asked in prose, prompted once (per
    stop) to restate its question as a file. A machine that misses a poll (a loaded link) keeps its cards: one vanished
    while it was being answered, as withdrawn."""
    ags, files = agents_on(m, ms), decide_files(m, ms)
    if files is None:
        return LAST.get(m, [])
    files, out = {d.get("agent", {}).get("pane"): d for d in files}, []
    for a in ags:
        d, st, p = files.get(a["pane_id"]), a.get("agent_status"), a["pane_id"]
        if d and later(d):   # not yet: it asked properly, so no prose nudge either
            continue
        if d and (d.get("source") != "selector" or st in ("blocked", "unknown")):   # unknown: a connector without state
            out.append((a, d, ""))
        elif st == "blocked":
            out.append((a, None, "waiting on you in its chat: a permission prompt or a menu that decide can't show here"))
        elif a.get("asked_in_prose"):
            k = f"{a['host']}/{p}/{a.get('state_change_seq')}"
            if k not in asked:
                try:
                    submit(m, p, DECIDE_ASK, a["via"], ms)
                    asked.add(k)
                except (RuntimeError, OSError, subprocess.TimeoutExpired):
                    continue
            out.append((a, None, "asked in prose: asked to restate it for decide, waiting"))
    listed = {a.get("via") for a in ags}   # a connector that lists nobody now, its card's file still there: a missed poll
    out += [c for c in LAST.get(m, []) if c[1] and c[0].get("via") not in listed
            and (files.get(c[0]["pane_id"]) or {}).get("id") == c[1].get("id")]
    LAST[m] = out
    return out


def decide_pending(ms, asked):
    with ThreadPoolExecutor(max(1, len(ms))) as ex:
        return [x for part in ex.map(lambda m: gather(m, ms, asked), ms) for x in part]


# a question answered yes/no ("Do the ports belong in the portfolio?") or by a pick ("(a) apply, (b) skip"): never
# "long" (their editor) for one word. English heuristics.
YESNO = re.compile(r"(do|does|did|is|are|was|were|may|can|could|should|shall|will|would|has|have|had|show|keep|ship|"
                   r"merge|restart|apply|use|add|drop|send|publish)\b", re.I)
CHOICES = re.compile(r"\(a\)|(^|\s)a\)\s|\boption a\b", re.I)


def write_long(scr, q):
    """A long answer, written in $VISUAL/$EDITOR (else nano, else vi) over the paused screen; "" when left empty."""
    import tempfile
    mark = "#> "   # the question, shown at the top; these lines are removed
    with tempfile.NamedTemporaryFile("w+", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write("".join(mark + ln + "\n" for ln in (q["question"] + "\n(lines starting #> are removed; save and quit "
                                                                   "to send, an empty answer sends nothing)").splitlines()))
        f.write("\n" + (q.get("suggestion") or "") + "\n")
    ed = os.environ.get("VISUAL") or os.environ.get("EDITOR") or shutil.which("nano") or "vi"
    curses.def_prog_mode()
    curses.endwin()
    try:
        subprocess.run(shlex.split(ed) + [f.name])
        text = open(f.name, encoding="utf-8").read()
    finally:
        os.unlink(f.name)
        curses.reset_prog_mode()
        scr.refresh()
    return "\n".join(ln for ln in text.splitlines() if not ln.startswith(mark)).strip()


def selector_keys(d, answers):
    """The keys that give an open AskUserQuestion these answers, question by question: a digit picks (an option's
    place), the place after the options is "Type something." (then the text and Enter); a multi-select's digits tick
    and Tab moves on; several questions or a multi-select end on the review page, whose 1 submits."""
    steps = []
    for q, (kind, v) in zip(d["questions"], answers):
        if kind == "typed":
            steps += [("keys", str(len(q["options"]) + 1)), ("text", v), ("keys", "enter")]
        elif q.get("multiSelect"):
            steps += [("keys", str(n)) for n in sorted(v)] + [("keys", "tab")]
        else:
            steps.append(("keys", str(v)))
    if len(d["questions"]) > 1 or any(q.get("multiSelect") for q in d["questions"]):
        steps.append(("keys", "1"))
    return steps


def answer_text(d, answers):
    lines = []
    for q, (kind, v) in zip(d["questions"], answers):
        said = f"yes (your recommendation: {q['recommend']})" if kind == "yes" else v if kind == "typed" else ", ".join(q["options"][n - 1]["label"] for n in sorted(v)) or "none of them" \
            if q.get("multiSelect") else q["options"][v - 1]["label"]
        lines.append(f"{q.get('header') or q['question']}: {said}")
    return lines


def decide_send(a, d, answers, ms):
    """Back to the agent: by its selector while it is still blocked on this file's AskUserQuestion, else as a prompt.
    The agent and its file are read again first; a file that changed or went is not answered. A message."""
    m, p = a["machine"], a["pane_id"]
    files = decide_files(m, ms)
    if files is None:
        return f"{ms[m][0]} can't be reached now: not sent"
    now = {x.get("agent", {}).get("pane"): x for x in files}.get(p)
    if not now or now.get("id") != d.get("id"):
        return "its question changed or went since: not sent"
    cur = next((x for x in agents_on(m, ms, a["via"]) if x["pane_id"] == p), None)
    if not cur:
        return "the agent is gone: not sent"
    said, seq = answer_text(d, answers), cur.get("state_change_seq")
    if d.get("source") == "selector" and cur.get("agent_status") not in ("blocked", "unknown"):
        return "its question is no longer open: not sent"
    if not decide_remove(m, ms, p, d.get("id"), "claim"):
        return "its question changed or went since: not sent"
    try:
        if d.get("source") == "selector":
            for kind, v in selector_keys(d, answers):
                connect(m, ms, a["via"], kind, p, v)
        else:
            submit(m, p, via=a["via"], ms=ms, text="[decide] The user's answer" + (f" ({d['task']['id']})" if d.get("task", {}).get("id") else "") + ":\n"
                   + "\n".join(said))
    except BaseException:
        decide_remove(m, ms, p, d.get("id"), "back")
        raise
    decide_remove(m, ms, p, d.get("id"))
    try:
        remember("decide", {"agent": a, "card": d, "said": said})
    except OSError as e:
        said = [*said, f"(not kept in the history: {e})"]
    if relayed(m, ms):
        return "; ".join(said) + f": queued for {ms[m][0]} (it collects within a minute)"
    if cur.get("agent_status") == "working":   # it was before too: no sign that it took anything
        return "; ".join(said) + ": sent (the agent is working; it reads it at its next step)"
    for _ in range(12):
        time.sleep(0.5)
        x = next((x for x in agents_on(m, ms, a["via"]) if x["pane_id"] == p), None)
        if x and (x.get("state_change_seq") != seq or x.get("agent_status") == "working"):
            return "; ".join(said) + ": sent, the agent took it"
    return "; ".join(said) + ": sent (the agent hasn't started yet)"


def decide_resend(h, answers, ms):
    """A new answer to a question answered before (h, from the history): always a prompt, the earlier answer named, so
    the agent can undo what it did on it. The same answer again is said to be that, never a change. A message."""
    a, d = h["agent"], h["card"]
    said, tid = answer_text(d, answers), (d.get("task") or {}).get("id")
    if said == h["said"]:   # kept once already: no second line in the history
        submit(a["machine"], a["pane_id"], via=a["via"], ms=ms, text=(
            "[decide] The user gives the same answer again to your earlier question" + (f" ({tid})" if tid else "") + ":\n"
            + "\n".join(said) + "\nNothing changed: if you already acted on it, there is nothing to do."))
        return "; ".join(said) + ": sent again, unchanged"
    submit(a["machine"], a["pane_id"], via=a["via"], ms=ms, text=(
        "[decide] The user changes their answer to your earlier question" + (f" ({tid})" if tid else "") + ". They had said: "
        + "; ".join(h["said"]) + ". Now:\n" + "\n".join(said)
        + "\nIf you already acted on the earlier answer, undo or adjust what you can, and say what you changed."))
    with contextlib.suppress(OSError):
        remember("decide", {"agent": a, "card": d, "said": said})
    return "; ".join(said) + ": sent as a changed answer"


STAGE_ASK = ("[decide] The user is about to answer your question ({task}) and wants what it is about staged for them on {on}: "
             "open the page or app it needs there in the right browser profile (`tabs use`; signed in where you can, "
             "fields filled as far as you may), then say in your reply that it is ready and where. Don't ask the question "
             "again: their answer still comes through decide.")
RESTATE_WAIT = 90   # s an agent asked in prose gets to restate it with `decide ask` before it shows as a card
FOLLOWUP_WAIT = 8   # s decide stays open after the last answer, for the agent's next question
GRILL_WAIT = 180   # s it stays open after a grill round's answers, for the agent's next round


def is_grill(d):
    return bool(d) and any(q.get("recommend") for q in d.get("questions") or [])


def decide_ui(scr, ms, back=0, only=None):
    """Each agent's file in turn, each question in it in turn: the recommended option first (★, Enter takes it), the
    others, Type an answer, Open the pane, Skip. Space ticks in a multi-select. q quits. Returns the log.
    Polling and sending run in the background, so the screen never stalls: it redraws every second. An agent that asked in prose is prompted to restate it and shows on a waiting line,
    not a card, until it does (or RESTATE_WAIT passes); decide closes FOLLOWUP_WAIT s after the queue is done.
    p goes back a card: one skipped in this run comes back as it was; one answered (this run's or the history's, newest first) is asked again and the new answer
    goes as a prompt that names the old one. back: start that many cards back (decide again)."""
    import threading
    curses.curs_set(0)
    curses.use_default_colors()
    scr.keypad(True)
    scr.timeout(1000)
    asked, log, seen = set(), [], set()
    # opened with o: the card comes round again after the others, still unanswered (not gone from the run)
    reopen = set()
    # {(machine, pane): {question: answer}}: what was answered on a card not sent yet, so it survives the card being left
    # (o, Tab, s), a send that failed, and its agent filing a newer card (another id) that asks the same again
    kept = {}
    lock, S = threading.Lock(), {"cards": [], "restating": {}, "polls": 0, "sending": 0, "quiet": time.time(), "run": True,
                                 "grill": set()}   # whose grill round was answered: their next rounds are waited for
    ident = lambda a, d, note: (a["machine"], a["pane_id"], d and d.get("id"), note)
    qkey = lambda q: json.dumps({k: v for k, v in q.items() if k != "header"}, sort_keys=True)   # Q1 may be Q3 on the next card
    who_of = lambda a: f"{a['workspace']} on {a['host']}"
    PROSE = "asked in prose"

    def poll():
        while S["run"]:
            try:
                res = decide_pending(ms, asked)
            except Exception as e:   # the screen must not wait on a poller that died
                with lock:
                    res = list(S["cards"])   # unknown, not withdrawn
                    log.append(f"poll failed: {e}")
            now = time.time()
            with lock:
                first, cards = S["restating"], []
                restating = {}
                for a, d, note in res:
                    k = (a["machine"], a["pane_id"])
                    if not d and note.startswith(PROSE):
                        restating[k] = first.get(k, (now, a))[0], a
                        if now - restating[k][0] < RESTATE_WAIT:
                            continue
                        note = (f"asked in prose and didn't restate it for decide in {RESTATE_WAIT} s; "
                                "its chat has the question")
                    cards.append((a, d, note))
                # grill rounds after the quick cards (a long round must not bury a one-tap decision); `decide grill`: only them
                cards = sorted((c for c in cards if only != "grill" or is_grill(c[1])), key=lambda c: is_grill(c[1]))
                S["cards"], S["restating"], S["polls"] = cards, ({} if only == "grill" else restating), S["polls"] + 1
            for _ in range(6):
                if not S["run"]:
                    return
                time.sleep(0.5)

    def send(a, d, answers, prev=None):
        try:
            r = decide_resend(prev, answers, ms) if prev else decide_send(a, d, answers, ms)
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            r = f"not sent ({e})"
        with lock:
            if r.startswith("not sent (") or r.endswith(": not sent"):   # what was typed is kept, and the card, if still open, comes round
                r += "; you said: " + "; ".join(answer_text(d, answers))
                if not prev:
                    reopen.add(ident(a, d, ""))
            elif not prev:   # it went: asked again later, it is a new question
                for q in d["questions"]:
                    kept.get((a["machine"], a["pane_id"]), {}).pop(qkey(q), None)
            log.append(f"{who_of(a)}: {r}")
            S["sending"] -= 1
            S["quiet"] = time.time()

    def nxt():
        with lock:
            todo = [c for c in S["cards"] if ident(*c) not in seen]
            return todo or [c for c in S["cards"] if ident(*c) in reopen]

    def status():
        with lock:
            lines = [f"sending {S['sending']} answer(s)…"] if S["sending"] else []
            lines += [f"waiting for {who_of(a)} to restate its prose question for decide ({int(time.time() - t)} s)"
                      for t, a in S["restating"].values()]
            return lines, list(log)

    def show(head, body, items, sel, ticks, multi, off=0):
        """Draw the card; the context's scroll offset, kept in bounds. A card taller than the pane keeps its key hints
        on the last row and its options above them (scrolled to the chosen one if they don't all fit), and scrolls
        the context in the rows left (PgUp/PgDn, [ ])."""
        h, w = scr.getmaxyx()
        scr.erase()
        R = h - 1   # the last row stays empty, as curses can't write its last cell

        upper = [ln for t, a in head for ln in wrap(t, w, a)] + wrap("", w) + [ln for t in body for ln in wrap(t, w)] + wrap("", w)
        opts, a0, a1 = [], 0, 0
        for i, (kind, v) in enumerate(items):
            on = curses.A_REVERSE if i == sel else 0
            a0 = len(opts) if i == sel else a0
            if kind == "opt":
                n, o = v
                box = ("[x] " if n in ticks else "[ ] ") if multi else ""
                opts += wrap(f"{'❯' if i == sel else ' '} {'★' if o.get('recommended') else ' '} {box}{o['label']}", w, on,
                             hang=4 + len(box))
                if o.get("description"):
                    opts += wrap(o["description"], w, curses.A_DIM, "       ")
            else:
                opts += wrap(f"{'❯' if i == sel else ' '}   {v}", w, on, hang=4)
            a1 = len(opts) if i == sel else a1
        hint = wrap(("Enter choose · ↑/↓ move" + (" · space tick" if multi else "") + " · o open the agent's chat · s skip · "
                     + ("b stage here · e stage on… · " if any(k == "stage_here" for k, _ in items) else "")
                     if items else "") + "Tab list all · p back · q quit", w, curses.A_DIM)
        st, lg = status()
        tail = [r for ln in lg[-R:] + st for r in wrap(ln, w, curses.A_DIM)]   # fit keeps the last rows: the status, and the newest log above it
        rows, off = fit(R, upper, opts, a0, a1, hint, tail, off)
        for y, (ln, attr) in enumerate(rows[:R]):
            scr.addstr(y, 0, ln, attr)
        scr.refresh()
        return off

    def ask(head, body, items, multi=False, ticks=None, cid=None):
        """The chosen item's (kind, value), with the ticks for "done"; None to quit; ("gone", None) when a newer poll
        no longer has this card (the agent withdrew it with `decide done`, or it was answered in the chat)."""
        sel, ticks, off = 0, set(ticks or ()), 0
        with lock:
            n0 = S["polls"]
        while True:
            with lock:
                if cid and S["polls"] > n0 + 1 and all(ident(*c) != cid for c in S["cards"]):
                    return ("gone", None)
            more = len(nxt())
            off = show([(head[0][0] + (f"   ({more} more)" if more else ""), head[0][1])] + head[1:], body, items, sel, ticks, multi, off)
            c = key(scr)
            if c is None:
                continue
            kind, v = items[sel]
            if scroll(scr, c, off) is not None:   # the context of a card taller than the pane
                off = scroll(scr, c, off)
            elif c in ("up", "k"):
                sel = (sel - 1) % len(items)
            elif c in ("down", "j"):
                sel = (sel + 1) % len(items)
            elif c in ("q", "esc"):
                return None
            elif c == "o":
                return ("open", None)
            elif c == "s":
                return ("skip", None)
            elif c == "p":
                return ("back", None)
            elif c == "\t":
                return ("browse", None)
            elif c == "l" and any(k == "link" for k, _ in items):
                return ("link", None)
            elif c == "Y" and any(k == "yesall" for k, _ in items):
                return ("yesall", None)
            elif c in ("b", "e") and any(k == "stage_here" for k, _ in items):
                return ("stage_here" if c == "b" else "stage_on", None)
            elif kind == "opt" and multi and c in (" ", "enter"):
                ticks ^= {v[0]}
            elif c == "enter":
                return ("ticks", ticks) if kind == "done" else (kind, v)

    def stage(a, d, who, on):
        """Get what the card is about ready on machine `on` (a label, "" here): its page opened there, marked, when it
        has a link; else its agent asked to stage it there."""
        name = ms.get(on, (on,))[0]
        try:
            if d.get("link"):
                import tabs
                said = tabs.open_link(d["link"], d["agent"], (d.get("task") or {}).get("id") or "decision", on=on)
            else:
                submit(a["machine"], a["pane_id"], STAGE_ASK.format(task=(d.get("task") or {}).get("id") or "decision",
                                                                    on=name), a["via"], ms)
                said = "the agent is asked to set it up"
        except (Exception, SystemExit) as x:   # no browsers file, machine or agent gone: say so, keep the screen
            said = f"failed ({x})"
        with lock:
            log.append(f"{who}: staged on {name}: {said}")

    def open_link(d, who):
        import tabs
        try:
            said = tabs.open_link(d["link"], d["agent"], (d.get("task") or {}).get("id") or "decision")
        except (Exception, SystemExit) as x:   # no browsers file, browser gone: say so, keep the screen
            said = f"failed ({x})"
        with lock:
            log.append(f"{who}: link {said}")

    threading.Thread(target=poll, daemon=True).start()
    runs, pos, front = [], back, None   # runs: cards skipped this run; pos 0 is the live queue, n the n-th card back

    def pick_card(cur):
        """Tab: every open question, one line each; the chosen one comes next (cur, unchanged, on Tab/q)."""
        with lock:
            cards = list(S["cards"])

        def line(a, d, note):
            t = (d or {}).get("task") or {}
            return ((f"[{t['id']}] " if t.get("id") else "") + who_of(a) + ": "
                    + (d["questions"][0]["question"] + (f"  (+{len(d['questions']) - 1})" if len(d["questions"]) > 1 else "")
                       if d else note))
        n = browse(scr, "decide: every open question", [line(*c) for c in cards],
                   next((j for j, c in enumerate(cards) if ident(*c) == cur), 0))
        return cur if n is None else ident(*cards[n])

    def earlier():
        return sorted(runs + history("decide"), key=lambda h: h.get("at_time", 0), reverse=True)
    try:
        while True:
            prev = None
            if pos:
                L = earlier()
                if not L:
                    log.append("nothing earlier to go back to")
                    pos = 0
                    continue
                if pos > len(L):
                    log.append("nothing earlier to go back to")
                    pos = len(L)
                h = L[pos - 1]
                if "skip" in h:   # skipped this run: back in the queue as it was, if it is still open
                    with lock:
                        live = any(ident(*c) == h["skip"] for c in S["cards"])
                    runs.remove(h)
                    if live:
                        seen.discard(h["skip"])
                        front, pos = h["skip"], 0
                    continue
                a, d, note, prev = h["agent"], h["card"], "", h
            else:
                todo = nxt()
                if not todo:
                    with lock:
                        busy = S["sending"] or S["restating"] or not S["polls"]
                        if busy:
                            S["quiet"] = time.time()
                        done = not busy and (not seen or time.time() - S["quiet"] > (GRILL_WAIT if S["grill"] else FOLLOWUP_WAIT))
                    if done:
                        return log
                    show([("decide", curses.A_BOLD)], ["Looking for questions on " + ", ".join(v[0] for v in ms.values()) + "…"
                          if not S["polls"] else (f"Waiting for the next grill round of {', '.join(sorted(S['grill']))} (q quits)." if S["grill"] else
                          "Nothing to answer right now; checking for follow-ups.") + " p goes back to an earlier answer."], [], 0, set(), False)
                    c = key(scr)
                    if c in ("q", "esc"):
                        return log
                    if c == "p":
                        pos = 1
                    continue
                todo.sort(key=lambda c: ident(*c) != front)
                a, d, note = todo[0]
                seen.add(ident(a, d, note))
                reopen.discard(ident(a, d, note))
            who = who_of(a)
            if not d:
                r = ask([(who, curses.A_BOLD)], [note], [("open", "↗ Open the agent's chat"), ("skip", "Skip")],
                        cid=ident(a, d, note))
                if r is None:
                    return log
                if r[0] == "back":
                    seen.discard(ident(a, d, note))
                    pos = 1
                    continue
                if r[0] == "browse":
                    seen.discard(ident(a, d, note))
                    front = pick_card(ident(a, d, note))
                    seen.discard(front)
                    continue
                said = jump(a["machine"], a["pane_id"], a["via"]) if r[0] == "open" else ""
                if r[0] == "open":
                    reopen.add(ident(a, d, note))
                log.append(f"{who}: " + {"open": "opened (it comes round again)", "skip": "skipped", "gone": "no longer waiting"}[r[0]]
                           + (f" ({said})" if said else ""))
                continue
            t = d.get("task") or {}
            head = [((f"[{t.get('id')}] {t.get('title')}  ·  " if t.get("id") else "") + who +
                     (f"  ·  asked {when(d.get('asked_at'))}" if when(d.get("asked_at")) else ""), curses.A_BOLD)]
            if prev:
                head.append((f"↺ {'Default taken' if prev.get('default') else 'Answered'} {when(prev.get('at')) or 'earlier'}: " + "; ".join(prev["said"])
                             + ". A new answer goes to the agent as a change (s: forward, p: further back).", curses.A_BOLD))
            if a.get("stalled"):
                head.append((f"⚠ Its agent is stalled: {a['stalled']}. Your answer waits in its prompt until it is back"
                             + ("" if d.get("link") else "; so does staging") + ".", curses.A_BOLD))
            if d.get("default") and not prev:
                head.append((f"⏱ Unanswered by {when(d['default']['at']) or d['default']['at']}, the agent takes its "
                             "recommendation (★); it already works on it. Undo if you answer otherwise: "
                             + d["default"]["undo"], curses.A_BOLD))
            if d.get("context"):
                head.append((d["context"], 0))
            qs = d["questions"]
            mine = {} if prev else kept.setdefault((a["machine"], a["pane_id"]), {})
            had = dict(mine)   # offered again on a question gone back to
            auto = [k for k in map(qkey, qs) if k in had]
            if len(auto) == len(qs):   # all of them: the last is shown, so nothing goes without a look
                auto.pop()
            answers, i = [], 0
            if auto:
                head.append(("↺ Answered before, kept (p goes back to them): " + "; ".join(
                    answer_text({"questions": [q]}, [had[qkey(q)]])[0] for q in qs if qkey(q) in auto), curses.A_BOLD))
            while i < len(qs):
                q = qs[i]
                if qkey(q) in auto:
                    auto.remove(qkey(q))
                    answers.append(had[qkey(q)])
                    i += 1
                    continue
                multi = bool(q.get("multiSelect"))
                opts = sorted(enumerate(q.get("options") or [], 1), key=lambda x: not x[1].get("recommended"))
                items = [("opt", x) for x in opts]
                if q.get("recommend"):   # a grill question: yes, or their own words (often a partial pick: "a, with b")
                    left = sum(bool(x.get("recommend")) and qkey(x) not in auto for x in qs[i:])
                    items += [("yes", f"✔ Yes: {q['recommend']}"), ("type", "✎ Answer in your own words"),
                              ("long", "✎ Answer in your editor")]
                    if left > 1:
                        items.append(("yesall", f"✔ Yes to all {left} recommendations left in “{t.get('title') or 'this card'}” (Y)"))
                if q.get("answer"):   # an open question: the answer is typed (long: in their editor)
                    items.append(("type", "✎ Type the answer (one line: yes, no, a few words)"))
                    if q["answer"] == "long":
                        items.append(("long", "✎ Write the answer in your editor"))
                if multi:
                    items.append(("done", "✔ Done: send the ticked ones"))
                if not q.get("answer") and not q.get("recommend") and (prev or not (multi and d.get("source") == "selector")):  # a typed answer to an open multi-select needs the pane
                    items.append(("type", "✎ Type an answer"))
                if qkey(q) in had:
                    items.insert(0, ("again", "✔ As before: " + answer_text({"questions": [q]}, [had[qkey(q)]])[0]))
                if d.get("link"):
                    items.append(("link", f"🌐 Open the page, marked (l): {d['link']['url']}" +
                                  (f" in {d['link']['browser']}" if d["link"].get("browser") else "")))
                if d.get("link") or (d.get("source") != "selector" and a.get("via") != "bench"):
                    what = "open the page there, marked" if d.get("link") else "ask the agent to set it up there"
                    items += [("stage_here", f"▶ Stage it here ({HOST}): {what} (b)"),
                              ("stage_on", f"▶ Stage it on a machine you choose: {what} (e)")]
                items += [("open", "↗ Open the agent's chat (o)"), ("skip", "Skip")]
                body = [f"[{q.get('header') or 'question'}]" + (f"  {i + 1}/{len(qs)}" if len(qs) > 1 else ""), q["question"]]
                if q.get("no_recommendation"):
                    body.append(f"No recommendation: {q['no_recommendation']}")
                if q.get("suggestion"):
                    body.append(f"Suggested: {q['suggestion']}")
                while (r := ask(head, body, items, multi, cid=None if prev else ident(a, d, note))) and r[0] in ("link", "stage_here", "stage_on"):
                    if r[0] == "link":
                        threading.Thread(target=open_link, args=(d, who), daemon=True).start()   # then answer this one
                        continue
                    on = ""
                    if r[0] == "stage_on":
                        labels = sorted(ms, key=lambda k: ms[k][0])
                        j = browse(scr, "stage it on which machine?", [ms[k][0] for k in labels],
                                   labels.index(a["machine"]) if a["machine"] in labels else 0)
                        if j is None:
                            continue   # backed out: still this question
                        on = labels[j]
                    threading.Thread(target=stage, args=(a, d, who, on), daemon=True).start()
                if r is None:
                    return log
                if r[0] == "yesall":
                    while i < len(qs) and qs[i].get("recommend"):
                        answers.append(had[qkey(qs[i])] if qkey(qs[i]) in auto else ("yes", None))   # a kept answer stays
                        if not prev:
                            mine[qkey(qs[i])] = answers[-1]
                        i += 1
                    continue
                if r[0] in ("type", "long"):
                    text = write_long(scr, q) if r[0] == "long" else prompt(scr, "Your answer: ")
                    r = ("typed", text) if text else ("skip", None)
                if r[0] == "again":
                    r = had[qkey(q)]
                if r[0] == "browse":   # this card stays in the queue, unanswered; the chosen one comes next
                    cur = None if prev else ident(a, d, note)
                    seen.discard(cur)
                    front, pos, answers = pick_card(cur), 0, None
                    seen.discard(front)
                    break
                if r[0] == "back" and i:   # the card's previous question
                    i -= 1
                    had[qkey(qs[i])] = answers.pop()
                    mine.pop(qkey(qs[i]), None)
                    continue
                if r[0] == "back":
                    if not prev:
                        seen.discard(ident(a, d, note))   # unanswered: it stays in the queue
                    pos += 1
                    answers = None
                    break
                if r[0] in ("open", "skip", "gone"):
                    said = jump(a["machine"], a["pane_id"], a["via"]) if r[0] == "open" else ""
                    if r[0] == "open" and not prev:
                        reopen.add(ident(a, d, note))
                    if prev:
                        pos -= 1 if r[0] == "skip" else 0
                    elif r[0] == "gone":   # withdrawn, or its agent filed a newer card (one per pane): that one is next
                        with lock:
                            new = next((c for c in S["cards"] if c[1] and (c[0]["machine"], c[0]["pane_id"]) == (a["machine"], a["pane_id"])), None)
                        front = ident(*new) if new else front
                        again = {qkey(x) for x in new[1]["questions"]} if new else ()
                        lost = [t for t, x in zip(answer_text(d, answers), qs) if qkey(x) not in again]
                        log.append(f"{who}: " + ("replaced by its newer card, shown next" if new else "question withdrawn")
                                   + ("; not asked any more, so not sent: " + "; ".join(lost) if lost else ""))
                    else:
                        log.append(f"{who}: " + {"open": "opened (it comes round again)", "skip": "skipped"}[r[0]]
                                   + (f" ({said})" if said else ""))
                        if r[0] == "skip":
                            runs.append({"skip": ident(a, d, note), "agent": a, "card": d, "at_time": time.time()})
                    answers = None
                    break
                answers.append(("pick", r[1][0]) if r[0] == "opt" else r)
                if not prev:
                    mine[qkey(q)] = answers[-1]
                i += 1
            if answers:
                with lock:
                    S["sending"] += 1
                    # its quick card after, or a round marked "last" (Ben 2026-12-20): no round to wait for from it
                    (S["grill"].add if any(q.get("recommend") for q in qs) and not d.get("last") else S["grill"].discard)(who)
                threading.Thread(target=send, args=(a, d, answers, prev), daemon=True).start()
                if prev:
                    pos -= 1
    finally:
        S["run"] = False
        end = time.time() + 15
        while S["sending"] and time.time() < end:   # an answer on its way is finished, not cut off
            time.sleep(0.2)


def decide(back=0, only=None):
    if not curses:
        sys.exit("decide needs curses (Windows: py -m pip install windows-curses)")
    log = curses.wrapper(decide_ui, machines(), back, only)
    print("\n".join(log) if log else "decide: no questions waiting")



# The hook commands run `decide` from PATH (installed by your setup): a checkout's path changes on every upgrade. "post" starts Python only when this pane has a question file.
HOOK = {"pre": 'command -v decide >/dev/null && decide pre; true',
        "post": '[ -n "$(ls "${XDG_STATE_HOME:-$HOME/.local/state}/decide/" 2>/dev/null)" ] && decide post; true',
        "stop": 'command -v decide >/dev/null && decide stop; true'}
# 0.1-0.3's herdr-only commands: still decide's own, so `decide hooks` replaces them
OLD_HOOKS = {'[ -n "$HERDR_PANE_ID" ] && command -v decide >/dev/null && decide pre; true',
             '[ -e "${XDG_STATE_HOME:-$HOME/.local/state}/decide/$(printf %s "$HERDR_PANE_ID" | tr : _).json" ] && decide post; true'}
HOOK_EVENTS = [("PreToolUse", "AskUserQuestion", "pre"), ("PostToolUse", "AskUserQuestion", "post"),
               ("PostToolUseFailure", "AskUserQuestion", "post"), ("UserPromptSubmit", None, "post"), ("Stop", None, "stop")]


def install_hooks(settings, remove=False):
    """Claude settings with decide's hooks added (or removed), others untouched; idempotent."""
    hooks = settings.setdefault("hooks", {})
    mine = lambda h: (h.get("command") or "") in set(HOOK.values()) | OLD_HOOKS
    for ev in list(hooks):
        for m in hooks[ev]:
            m["hooks"] = [h for h in m.get("hooks", []) if not mine(h)]
        hooks[ev] = [m for m in hooks[ev] if m.get("hooks")]
        if not hooks[ev]:
            del hooks[ev]
    if not remove:
        for ev, matcher, what in HOOK_EVENTS:
            hooks.setdefault(ev, []).append(dict({"matcher": matcher} if matcher else {},
                                                 hooks=[{"type": "command", "command": HOOK[what]}]))
    if not hooks:
        del settings["hooks"]
    return settings


def main(args):
    cmd = args[0] if args else ""
    if cmd == "ask":
        print(decide_ask(sys.stdin.read()))
    elif cmd == "schema":
        print(DECIDE_SCHEMA)
    elif cmd in ("pre", "post"):
        decide_hook(cmd)
    elif cmd == "done":
        try:
            os.remove(decide_file(whoami()[1] or ""))
            print("decide done: your question is removed")
        except OSError:
            print("decide done: no question was waiting")
    elif cmd == "hooks":
        path = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "settings.json")
        try:
            cur = json.load(open(path, encoding="utf-8"))
        except FileNotFoundError:
            cur = {}
        new = install_hooks(json.loads(json.dumps(cur)), remove=args[1:2] == ["remove"])
        if new != cur:
            with open(path + ".decide-tmp", "w", encoding="utf-8") as fh:
                json.dump(new, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(path + ".decide-tmp", path)
        print(f"{path}: hooks {'removed' if args[1:2] == ['remove'] else 'in'} ({'changed' if new != cur else 'already so'}); "
              "Claude sessions pick them up when they (re)start")
    elif cmd == "relay" and args[1:2] == ["install"] and args[2:]:
        relay_install(args[2:])
    elif cmd == "relay" and args[1:]:
        relay(args[1:])
    elif cmd == "":
        decide()
    elif cmd == "again":
        decide(back=1)
    elif cmd == "grill":
        decide(only="grill")
    elif cmd == "stop":
        out = decide_stop(sys.stdin.read())
        if out:
            print(out)
    elif cmd == "expire" and args[1:2] == ["install"]:
        timer_install("expire", ["expire"], "take the defaults whose time has come")
    elif cmd == "expire":
        import errands   # errand deadlines: the same timer
        for ln in decide_expire() + errands.overdue() + errands.checked():
            print(ln)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
