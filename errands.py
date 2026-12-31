#!/usr/bin/env python3
"""errands: what you have to do yourself, at a particular machine, on every machine decide reaches (decide's sibling:
decide is for your decisions, errands for your hands).

  errands [--here]            the screen: each errand in turn (this machine's first; --here: only those): done, skip,
                              stale, unclear, stage it (here or on a machine you choose) or a message (each prompts the agent that filed it, then the next), drop,
                              open the agent's chat
  errands again [--here]      the screen from the errand you closed last (p in the screen goes back too): reopen one
                              done or dropped by mistake
  errands list [--here]       the list as text, grouped by machine (what `errands` prints to a pipe or an agent)
  errands add --at HOST --done-if TEXT --why TEXT [--task ID] [--from WHEN] [--by WHEN] [--check CMD] [--after ID]... [--copy TEXT]... [--again] [--no-page] [--only-human WHY] [--link URL [--browser NAME] [--point "TEXT|LABEL"]... [--js CODE|@FILE]]... WHAT
                              an agent: you must do WHAT at HOST (or said you will when you are there). First check
                              the machine's logs and state yourself: file only what a person must do or judge.
                              WHAT is the smallest piece only a person can do (a sign-in, a token, a key to touch,
                              their judgment): every step before and after it is the agent's (the page via --link and
                              --js, a rehearsed script, checking the result); one errand per such piece.
                              --why: why the task exists (what it is for, what waits on it), shown on the card.
                              --done-if: what they see when it worked ("the dock's lights go green"), so they can't
                              read a side remark as the task. Refused: a script (*.sh) it names that doesn't exist, a
                              near-copy of an open errand of yours (--again files it anyway), steps left out ("> ... >"),
                              and a web page (an admin, console, dashboard, web app, sheet) with no address: --link it
                              (--no-page: none is involved). Also refused: work on a page an agent can do once they are
                              signed in (note, copy, compare, fill, create...) with nothing only they can give: drive it,
                              and file the sign-in or approval with `tabs look` + `tabs wait`; --only-human WHY when an
                              agent can't. WHAT stands alone at that machine: which device or page,
                              every step, what to tell you after. --link: the
                              page it happens on; the screen opens it in that browser when you choose it, the --point
                              targets marked by point-here ("css:SELECTOR|LABEL" for a selector), so no tab waits open.
                              --js: JavaScript run in the page as it opens, fill(FIELD, VALUE) in scope (FIELD a label,
                              placeholder, name or "css:SELECTOR"): the form filled for them; leave submitting to them.
                              --link again for another page (each --browser/--point/--js belongs to the --link before it).
                              --from 2026-12-09 or "2026-12-09 09:00": hidden until then, when it becomes relevant
                              --by 2026-12-20 or "2026-12-20 18:00": a deadline: the list shows "due in Nd" and puts
                              the soonest first; once it passes, its agent is prompted once (by `decide expire`'s
                              timer) to set a later one (`errands edit ID --by`), drop it, or tell the user
                              --check CMD: a shell command that succeeds once it is done (`ssh-add -l | grep -q ed25519`,
                              `test -e ~/x.log`): `decide expire`'s timer runs it (in this folder, 20 s at most) each
                              minute and closes the errand itself when it exits 0, telling you as `errands done` would;
                              `errands edit ID --check ""` takes it off
                              --after ID (again for more): hidden until errand ID is off the list (done, dropped or
                              sent back), so the person never meets a step before the ones it needs
                              --copy TEXT (again for more): text they paste (a command, an address, a value): the
                              screen's c puts it on their clipboard. Never a secret: errand files are plain JSON
  errands edit ID [add's options] [WHAT]
                              your errand changed in place (same id and place in the list): what you give replaces
                              (--copy/--after/--link: all of them), the rest is kept; add's checks run on the result
  errands done ID [NOTE]      done: removes it and tells the agent that filed it (a prompt), NOTE included
  errands drop ID [REASON]    no longer needed: removes it without telling anyone

One JSON file per errand in ~/.local/state/errands/ on the filing agent's machine. Scripts waiting for you: each
*.sh in $ERRANDS_SCRIPTS (else $OPS, else ~/.local/state/ops) with a `# NEEDS-HUMAN: why` line and no .log beside it
yet (the script writes its .log when it runs); its OPS_FROM=<machine>:<pane> line names the agent its outcome goes
to, as an errand's filer. ERRANDS_STRICT=0 turns add's refusals into warnings. Standard library; shares decide.py's
machine list and prompt.
"""
import contextlib, datetime, glob, json, os, re, shlex, shutil, subprocess, sys, textwrap, time
from decide import fit, wrap, scroll, write_durable, relayed, relay_bundle, relay_op, browse, remember, history, HOST, STATE_ROOT, from_time, later, when, machines, submit, git_repo, whoami, jump, key, prompt, curses

DIR = os.path.join(STATE_ROOT, "errands")
WEB = re.compile(r"\b(admin|console|dashboard|web ?app|website|portal|spreadsheet|(?<!-)sheet|settings page|account page|web page)\b", re.I)
URL = re.compile(r"https?://|\b\d+\.\d+\.\d+\.\d+\b|\b[\w-]+\.(com|org|net|io|dev|app|city|ai|co)\b")
# where a link is that the errand can't give ("the link in the email we sent you")
WHERE = re.compile(r"\b(in|from) (the|your|our|my|that|this|their) (\w+ )?(e-?mail|mail|message|inbox|text|sms|chat|dm|"
                   r"notification|invite|invitation|letter)s?\b", re.I)
# The agent steers the page; the person only signs in and approves. On a page, work an agent can do once they are
# signed in (read, note, copy, compare, fill, create) with nothing only they can give (a sign-in, a payment, an
# approval, their own words or judgment, a device in their hands, a script they run). English heuristics: a wording
# they don't know passes, and ERRANDS_STRICT=0 turns every refusal into a warning.
DOABLE = re.compile(r"\b(note (its|the|down)|copy (the|its)|look up|find (the|its)|read off|compare|tell me (which|what|the|whether|if|its)|"
                    r"a screenshot|fill (in )?(the|its)|(create|add|make) (the|a|an) (group|user|account|entry|record|row|token|key|"
                    r"webhook|product|price|member)|check (that|whether|if|its|the)|turn (it )?on|switch (it )?(on|off)|set (the|its) )", re.I)
HUMAN = re.compile(r"\b(sign(ed|ing)? ?in|log(ged)? ?in|2fa|mfa|password|passkey|captcha|identity|selfie|pay(ment)?|card|billing|"
                   r"approve|send for signature|signature|terms|agree|unplug|plug|remote|phone|on the tv|play|feel|ugly|confusing|"
                   r"awkward|your own|typed by you|yourself|in your name|judge|decide|run:?\s|\w+\.sh)\b", re.I)
STEER = ("drive the page yourself (the browser-steering skill, if installed; `tabs use` for your tab) and file only what "
         "is theirs: a sign-in, an approval, a payment (`tabs look TAB \"sign in\"`, then `tabs wait TAB` in the "
         "background: it returns when they are through)")
ELIDED = re.compile(r"(>|->)\s*(\.\.\.|…)\s*(>|->)")
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
# Runs here or over ssh: this machine's errands and waiting scripts, as JSON.
PROBE = r'''
import glob, json, os, re, socket
def GONE(text):   # the scripts a text names ($OPS/x.sh, ~/..., /...) that don't exist (deleted since)
    base = os.environ.get("OPS") or os.path.expanduser("~/.local/state/ops")
    text = re.sub(r"\w+://\S+", " ", text)   # a URL is never a path (https://ntfy.sh)
    ps = re.findall(r"(?:\$\{?OPS\}?|~|(?<![\w.-])/)[^\s\"'`()]*\.sh\b", text)
    ps = [re.sub(r"^\$\{?OPS\}?", base, os.path.expanduser(p)) for p in ps]
    # `ops [@host] NAME` runs $OPS/NAME.sh on host (here without one): checked here only
    # ponytail: NAME must have a hyphen (the <host>-<topic>-<date> convention), so prose like "ops next" never matches
    for host, name in re.findall(r"\bops\s+(?:@([\w.-]+)\s+)?([\w.]+-[\w.-]*\w)", text):
        if not host or host.split(".")[0] == socket.gethostname().split(".")[0]:
            ps.append(os.path.join(base, name if name.endswith(".sh") else name + ".sh"))
    return [p for p in ps if p.startswith("/") and not os.path.exists(p)]
def FROM(body):
    """[pane, connector] of the agent its OPS_FROM names, wherever it is set (in an if, "${OPS_FROM:-w2:pA}"): a herdr
    pane (w2:pA) or a tmux one (%3), either after "MACHINE:"; or a repo ("${HERDR_PANE_ID:-desk:myrepo}"): the agent
    here working in that repo, as a decide-connector-* on PATH reports it. ["", ""] when none is found."""
    f = re.search(r"(?:^|[\s;(])OPS_FROM=(\S+)", body, re.M)
    if not f: return ["", ""]
    for pat, via in ((r"(?:[\w.-]+:)?w\w+:p\w+", "herdr"), (r"(?:[\w.-]+:)?%\d+", "tmux")):
        p = re.search(pat, f.group(1))
        if p: return [p.group(0), via]
    d = re.search(r":-([^}]+)\}", f.group(1))
    repo = (d.group(1) if d else f.group(1)).split(":")[-1]
    import subprocess
    cs = {}
    for d in os.environ.get("PATH", "").split(os.pathsep) + [os.path.expanduser("~/.local/bin")]:
        for x in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if x.startswith("decide-connector-"): cs.setdefault(x[17:], os.path.join(d, x))
    for c in sorted(cs, key=lambda c: (c != "herdr", c)):
        try:
            r = subprocess.run([cs[c], "agents"], capture_output=True, text=True, timeout=10)
            hit = next((a["id"] for a in json.loads(r.stdout) if os.path.basename(a.get("cwd") or "") == repo), "")
        except Exception:
            continue
        if hit: return [hit, c]
    return ["", ""]
st = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
out = {"errands": [], "scripts": []}
ops = os.environ.get("ERRANDS_SCRIPTS") or os.environ.get("OPS") or os.path.expanduser("~/.local/state/ops")
for f in glob.glob(os.path.join(st, "errands", "*.json")):
    try: e = json.load(open(f, encoding="utf-8"))
    except (OSError, ValueError): continue
    # paths name the errand's machine: only that machine can tell they are gone
    e["_gone"] = GONE(e.get("what", "")) if e.get("at") == socket.gethostname().split(".")[0] else []
    out["errands"].append(e)
for s in sorted(glob.glob(os.path.join(ops, "*.sh"))):
    try: body = open(s, encoding="utf-8", errors="replace").read()
    except OSError: continue
    m = re.search(r"^# NEEDS-(?:HUMAN|BEN): *(.*)$", body, re.M)   # NEEDS-BEN: an older spelling
    if m and not os.path.exists(s[:-3] + ".log"):
        out["scripts"].append(["~" + s[len(os.path.expanduser("~")):] if s.startswith(os.path.expanduser("~") + "/") else s,
                               m.group(1).strip(), *FROM(body)])
print(json.dumps(out))
'''


def probe(m, ms):
    if relayed(m, ms):
        return relay_bundle(m).get("errands")
    cmd = ["python3", "-c", PROBE] if not m else SSH + [ms[m][1], "python3 -c " + shlex.quote(PROBE)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def gather():
    ms, off, items = machines(), [], []
    for m in ms:
        got = probe(m, ms)
        if got is None:
            off.append(ms[m][0]); continue
        items += [dict(e, _m=m) for e in got["errands"]]
        items += [script_item(m, ms, s, w, f, *v[:1]) for s, w, f, *v in got["scripts"]]
    return ms, once(items), off


def names(e, s):
    """Whether errand e, at the script's machine, names the waiting script s: its file name, or `ops NAME`'s without .sh
    (only a NAME with a hyphen, as GONE)."""
    stem = os.path.basename(s["script"])[:-3]
    return e["at"] == s["at"] and bool(re.search(
        r"(?<![\w.-])" + re.escape(stem) + (r"(\.sh)?(?![\w-]|\.\w)" if "-" in stem else r"\.sh\b"), e.get("what", "")))


def once(items):
    """items without the waiting scripts an errand on the list now names: one step, one row. Once that errand is closed,
    a script that still has no .log (it never ran) is listed again, and says so."""
    shown = [e for e in now_and_later(items)[0] if e["id"]]
    past, out = [h for h in history("errands") if h["errand"].get("id")], []
    for e in items:
        if not e["id"]:
            if any(names(x, e) for x in shown):
                continue
            h = next((h for h in reversed(past) if names(h["errand"], e)), None)
            if h:
                e["why"] += (f" (errand {h['errand']['id']}, which names it, was closed: {h['closed']}; the script has no .log, "
                             "so it hasn't run. w: won't run, x: no longer needed)")
        out.append(e)
    return out


def script_item(m, ms, s, why, ops_from, via="herdr"):
    """A waiting script as an errand. Its OPS_FROM is "PANE" (an agent on the script's machine) or "MACHINE:PANE",
    reached through connector via: that agent is its filer, told its outcome like an errand's. _am: the agent's
    machine (None: not reachable)."""
    e = {"id": "", "at": ms[m][0], "what": f"run {s}", "why": why, "_m": m, "script": s, "ops_from": ops_from,
         "agent": {"repo": "script", "machine": ms[m][0]}, "_am": m}
    if ops_from:
        name, pane = ops_from.split(":", 1) if ops_from.count(":") > (via == "herdr") else (ms[m][0], ops_from)
        e["_am"] = next((k for k, v in ms.items() if v[0] == name), None)
        e["agent"] = {"repo": "script", "machine": name, "pane": pane, "via": via}
    return e


def now_and_later(items, every=None):
    """(errands to show now, those whose --from is still ahead, those --after an errand still open in every)."""
    open_ids = {x["id"] for x in (items if every is None else every) if x.get("id")}
    waits = [e for e in items if set(e.get("after") or ()) & open_ids]
    return ([e for e in items if not later(e) and e not in waits], [e for e in items if later(e) and e not in waits],
            waits)


def who(e):
    a = e["agent"]
    if a.get("repo") == "script":
        return (f"the agent in {a['pane']} on {a['machine']} (its script)" if a.get("pane")
                else "a script with no OPS_FROM line: your note goes only into its .log")
    return f"the {a.get('repo')} agent on {a.get('machine')}" + ("" if a.get("pane") else " (no pane known: it isn't told)")


def due(e):
    """An errand's deadline ("by") as a timestamp, or None."""
    with contextlib.suppress(TypeError, ValueError):
        return datetime.datetime.strptime(e.get("by"), "%Y-%m-%dT%H:%M:%S%z").timestamp()
    return None


def due_text(e):
    """'due in 2d (2026-12-20 09:00)', 'overdue 3h (...)', '' without a deadline."""
    t = due(e)
    if t is None:
        return ""
    s = t - time.time()
    n = abs(s)
    span = f"{int(n // 86400)}d" if n >= 86400 else f"{int(n // 3600)}h" if n >= 3600 else f"{int(n // 60)}m"
    return f"{'due in ' + span if s >= 0 else '⚠ overdue ' + span} ({time.strftime('%Y-%m-%d %H:%M', time.localtime(t))})"


def order(items):
    """This machine first, then by machine; within one, the soonest deadline first, then each agent's errands
    together, oldest first."""
    return sorted(items, key=lambda e: (e["at"] != HOST, e["at"], due(e) is None, due(e) or 0, who(e), e.get("added", "")))


def overdue(now=None):
    """`decide expire` runs this too (every minute): each errand filed here whose deadline has passed prompts the agent
    that filed it, once per deadline ("by_told"), to file it again later, drop it, or tell the user. Messages."""
    out = []
    for f in sorted(glob.glob(os.path.join(DIR, "*.json"))):
        with contextlib.suppress(OSError, ValueError, KeyError):
            e = json.load(open(f, encoding="utf-8"))
            t, a = due(e), e["agent"]
            if t is None or t > (now or time.time()) or e.get("by_told") == e["by"] or not a.get("pane"):
                continue
            try:
                submit("", a["pane"], via=a.get("via") or "herdr", text=(
                    f"[errands] Errand {e['id']} at {e['at']} is past its deadline ({e['by']}), not done: {e['what']}\n"
                    f"Still needed? A later deadline: `errands edit {e['id']} --by WHEN`; no longer needed: `errands drop "
                    f"{e['id']}`; or, if it can't wait, tell the user in your reply what slips."))
            except (RuntimeError, OSError, subprocess.SubprocessError) as x:
                out.append(f"errand {e['id']}: overdue, agent not reached ({x}); tried again next run")
                continue
            now_ = json.load(open(f, encoding="utf-8"))   # again: closed or edited while it was told, it stays so
            write_durable(f, json.dumps(dict(now_, by_told=e["by"]), ensure_ascii=False, indent=1))
            out.append(f"errand {e['id']}: overdue, told {who(e)}")
    return out


CHECK_SECS = 20   # a --check gets this long each minute


def checked():
    """`decide expire` runs this too (every minute): each errand filed here with a --check whose command now exits 0 is
    closed, and the agent that filed it told. Messages."""
    out = []
    for f in sorted(glob.glob(os.path.join(DIR, "*.json"))):
        with contextlib.suppress(OSError, ValueError, KeyError):
            e = json.load(open(f, encoding="utf-8"))
            if not e.get("check") or later(e):
                continue
            ok = False
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                # own process group: a timeout kills the whole pipeline (a hung `ssh ... | grep` too), not only sh
                pr = subprocess.Popen(["sh", "-c", e["check"]], cwd=e.get("check_cwd") or None, start_new_session=True,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    ok = pr.wait(timeout=CHECK_SECS) == 0
                except subprocess.TimeoutExpired:
                    os.killpg(pr.pid, 9)   # sh is not reaped yet, so its group id can't be anyone else's
                    pr.wait()
            if ok and os.path.exists(f):   # not closed meanwhile
                out.append(f"errand {e['id']}: its check passed; " + close_one(
                    dict(e, _m=""), {}, f"its check passed ({e['check']})", True, quiet=True))
    return out


def card(e, n, width):
    """One errand as text: its number and id, what to do (wrapped), why it exists, who filed it."""
    pad = " " * 11   # under the text, past "  1. c59c  "
    out = textwrap.wrap(e["what"], width, initial_indent=f"{n:>3}. {e['id'] or '----'}  ", subsequent_indent=pad)
    if e.get("only_human"):
        out += textwrap.wrap(e["only_human"], width, initial_indent=pad + "Why you: ", subsequent_indent=pad + "         ")
    if e.get("done_if"):
        out += textwrap.wrap(e["done_if"], width, initial_indent=pad + "Done if: ", subsequent_indent=pad + "         ")
    if e.get("why"):
        out += textwrap.wrap(e["why"], width, initial_indent=pad + "Why: ", subsequent_indent=pad + "     ")
    if due_text(e):
        out.append(pad + "By: " + due_text(e))
    if e.get("check"):
        out.append(pad + "Closes itself: once it's done (the agent's check runs each minute)")
    for g in e.get("_gone") or []:
        out.append(pad + f"⚠ {g} no longer exists: likely stale")
    if e.get("tab"):
        t = e["tab"]
        out.append(pad + f"Tab: '{t.get('title') or t['url']}' in {t['browser']} (`tabs front {t['id'][:8]}`)")
    for c in e.get("copy") or []:
        out.append(pad + "Copy: " + short_copy(c) + " (c on the errands screen puts it on your clipboard)")
    for ln in links_of(e):
        out.append(pad + f"Link: {ln['url']}" + (f" in {ln['browser']}" if ln.get('browser') else "")
                   + " (the errands screen opens it, marked)")
    out.append(pad + "For: " + who(e) + (f", filed {when(e.get('added'))}" if when(e.get("added")) else ""))
    return "\n".join(out)


HOWTO = """Work down the list. For each one:
  errands edit ID [add's options] [WHAT]
                              your errand changed in place (same id and place in the list): what you give replaces
                              (--copy/--after/--link: all of them), the rest is kept; add's checks run on the result
  errands done ID [NOTE]   when you have done it: it is removed and the agent that filed it is told (NOTE too)
  errands drop ID          when it no longer matters: removed, nobody is told
  errands                  at a terminal: each one in turn: done, stale, unclear, stage it here or elsewhere (the agent is asked), drop
A script waiting for you has no id: run it, and its .log takes it off the list."""


def show(here=False):
    ms, every, off = gather()
    items = [e for e in every if e["at"] == HOST] if here else every
    items, ahead, waits = now_and_later(items, every)
    width = min(shutil.get_terminal_size((100, 24)).columns, 120) - 1
    if not items:
        print("no errands" + (" here" if here else ""))
    else:
        mine = sum(e["at"] == HOST for e in items)
        print(f"{len(items)} errand{'s' * (len(items) > 1)} for you" + (f", {mine} here at {HOST}" if mine else "") +
              (f" (also at: {', '.join(sorted({e['at'] for e in items} - {HOST}))})" if not here and len(items) > mine else ""))
    n, at = 0, None
    for e in order(items):
        if e["at"] != at:
            at = e["at"]
            print(f"\n== at {at}" + ("  (you are here)" if at == HOST else ""))
        n += 1
        print("\n" + card(e, n, width))
    if ahead:
        print(f"\nlater: {len(ahead)} more, hidden until their date (" +
              ", ".join(f"{e['id']} from {later(e):%Y-%m-%d %H:%M}" for e in sorted(ahead, key=later)) + ")")
    if waits:
        print(f"\nwaiting: {len(waits)} more, hidden until the errands they come after are off the list (" +
              ", ".join(f"{e['id']} after {' '.join(e['after'])}" for e in waits) + ")")
    if off:
        print(f"\nnot checked (unreachable): {' '.join(off)}")
    if items:
        print("\n" + HOWTO)


STALE = ("[errands] The user flagged your errand {id} at {at} as stale: \"{what}\". It is off their list now. If it is still "
         "needed, file it again as it stands now (`errands add`); if not, nothing to do.{note}")
STAGE = ("[errands] The user is about to do your errand {id} at {at}: \"{what}\". Stage it for them now on {on}: open what it "
         "needs in the right browser profile or app (the exact page, signed in where you can, fields filled as far as you "
         "may), or re-stage it if it was closed, then say in your reply that it is ready and where.{note}")
FRONT = ("[errands] The user wants the tab or window you staged for errand {id} (\"{what}\") in front now, where you staged "
         "it: bring it to the front (`tabs front TAB` for a browser tab), or stage it again if it was closed, then say so in "
         "your reply.")
MESSAGE = "[errands] The user, on your errand {id} at {at} (\"{what}\"): {note}"
STALE_S = ("[ops] The user flagged your script {script} at {at} as stale. Check whether it is still needed: if not, delete it "
           "(or write its .log saying why); if it is, rewrite it as things stand now.{note}")
MESSAGE_S = "[ops] The user, on your script {script} at {at}: {note}"
UNCLEAR_S = ("[ops] The user couldn't run your script {script} at {at} from what it says.{note} Make its # NEEDS-HUMAN "
             "line say exactly what they must do and have ready (which password, key or device), and what it will ask "
             "them.")
UNCLEAR = ("[errands] The user couldn't do your errand {id} at {at} from its instructions: \"{what}\".{note} It is off "
           "their list now. Their note comes first: if it asks you to do it yourself (steer the browser, automate it), do that and "
           "file nothing. Otherwise file it again with `errands add`, rewritten so it stands alone at that machine (exact "
           "steps, paths, URLs, everything their note says is missing, what to tell you after).")


def tui(scr, here=False, back=0):
    """Every errand in turn, this machine's first, like decide's screen. Done, skip, stale and unclear (each prompts
    the agent and moves on), drop, open the agent's chat. p goes back one, past this run's into the ones closed before
    (the history): a closed one can be reopened. back: start that many back (errands again)."""
    import threading
    curses.curs_set(0)
    curses.use_default_colors()
    scr.keypad(True)
    scr.timeout(1000)
    ms, items, off = gather()
    todo = order(now_and_later([e for e in items if e["at"] == HOST] if here else items, items)[0])
    open_ids = {e["id"] for e in items}
    closed = [dict(h["errand"], _closed=h["closed"], _closed_at=h.get("at")) for h in history("errands")
              if h["errand"]["id"] not in open_ids and (not here or h["errand"]["at"] == HOST)]
    seq, base = closed + todo, len(closed)
    log, busy = [], [0]
    lock = threading.Lock()
    last = {}
    for h in history("errands"):
        last[h["errand"]["id"]] = h.get("closed")
    sent_back = {i for i, c in last.items() if c == "sent back"} - open_ids   # earlier steps sent back, not refiled
    stalls = {}   # (machine, pane): why its agent stopped (a usage limit, an API error), from its connector

    def look_stalls():
        from decide import agents_on
        for m, via in {(e.get("_am", e["_m"]), e["agent"].get("via") or "herdr") for e in todo if e["agent"].get("pane")}:
            if m is not None:
                for a in agents_on(m, ms, via):
                    if a.get("stalled"):
                        stalls[(m, a["pane_id"])] = a["stalled"]
    threading.Thread(target=look_stalls, daemon=True).start()

    def stall(e):
        return stalls.get((e.get("_am", e["_m"]), e["agent"].get("pane")))

    def bg(what, fn):
        def run():
            try:
                r = fn()
            except Exception as x:   # the pane is gone, its connector is down: say so in the log, never crash the screen
                r = f"failed ({x})"
            with lock:
                log.append(f"{what}: {r}")
                busy[0] -= 1
        with lock:
            busy[0] += 1
        threading.Thread(target=run, daemon=True).start()

    def tell(e, text):
        a = e["agent"]
        if not a.get("pane"):
            raise RuntimeError("no pane recorded for its agent")
        m = e.get("_am", e["_m"])
        if m is None:
            raise RuntimeError(f"its agent is on {a['machine']}, which isn't reachable from here")
        submit(m, a["pane"], via=a.get("via") or "herdr", ms=ms, text=text)
        return f"told {who(e)}"

    def send_back(e, text):
        """Stale or unclear: an errand leaves the list as it goes back, so the person never meets it again before the
        agent's rewrite; r reopens it. A script stays until its .log. Told first: an agent that can't be reached knows
        nothing, so its errand stays on the list."""
        said = tell(e, text)
        if e["id"]:
            close_one(e, ms, "", False, quiet=True, how="sent back")
        return said

    def release(e):
        """Stale or unclear: the errands filed --after e show now, marked as waiting on it (sent_back), and are added
        to this pass; the agent's message names them, to rewrite or drop too. The note for that message."""
        if not e["id"]:
            return ""
        sent_back.add(e["id"])
        deps = [x for x in items if e["id"] in (x.get("after") or ()) and x.get("id")]
        seq.extend(x for x in deps if x not in seq and (not here or x["at"] == HOST) and not later(x))
        return (" Your errands filed --after it now show to the user, marked as waiting on it: "
                + "; ".join(f'{x["id"]} "{x.get("what", "")[:80]}"' for x in deps)
                + ". Rewrite or drop them too if this changes them.") if deps else ""

    def draw(e, n, items_, sel, off=0):
        """The errand; the context's scroll offset kept in bounds (a card taller than the pane: decide's fit)."""
        h, w = scr.getmaxyx()
        scr.erase()
        upper, opts, hint = [], [], []
        cur = upper

        def put(text, attr=0, hang=None):
            cur.extend(wrap(text, w, attr, hang=hang))
        put((f"[{e['_closed']} {when(e.get('_closed_at')) or 'earlier'}]" if e.get("_closed") else f"[{n} of {len(todo)}]")
            + f"  at {e['at']}" + ("  (you are here)" if e["at"] == HOST else "") + f"  ·  for {who(e)}"
            + (f", filed {when(e.get('added'))}" if when(e.get("added")) else ""), curses.A_BOLD)
        put("")
        put(e["what"])
        if e.get("only_human"):
            put(hang=9, text="Why you: " + e["only_human"])
        if e.get("done_if"):
            put(hang=9, text="Done if: " + e["done_if"])
        for a_ in e.get("after") or []:
            if a_ in sent_back:
                put(f"⚠ Unmet prerequisite: errand {a_}, which this one comes after, was sent back to its agent "
                    "(stale or unclear), not done.", curses.A_BOLD)
        if stall(e):
            put(f"⚠ Its agent is stalled: {stall(e)}. What you send it waits until it is back"
                + ("; b/e open the page themselves." if e["id"] and links_of(e) else "."), curses.A_BOLD)
        for g in e.get("_gone") or []:
            put(f"⚠ {g} no longer exists: likely stale (t asks the agent)", curses.A_BOLD)
        if e.get("why"):
            put("")
            put("Why: " + e["why"], curses.A_DIM)
        put("")
        cur, a0, a1 = opts, 0, 0
        for i, (k, label) in enumerate(items_):
            a0 = len(opts) if i == sel else a0
            put(f"{'❯' if i == sel else ' '} {label}", curses.A_REVERSE if i == sel else 0, 2)
            a1 = len(opts) if i == sel else a1
        cur = hint
        put("Enter choose · ↑/↓ move · " + ("r reopen · s skip · o open the chat · " if e.get("_closed") else "d ran · s skip · w won't run · " + ("t stale · u unclear · m message · " if e["agent"].get("pane") else "") + "x drop · " + ("o open the chat · " if e["agent"].get("pane") else "") if not e["id"] else "f front · " + ("c copy · " if e.get("copy") else "") + ("l link" + ("s (all)" if len(links_of(e)) > 1 else "") + " · " if links_of(e) and e["at"] == HOST else "") + "d done · s skip · t stale · u unclear · b stage here · e stage on… · m message · x drop · o open the chat · ") + "Tab list all · p back · q quit", curses.A_DIM)
        with lock:
            lines = log[-max(1, h):] + ([f"telling {busy[0]} agent(s)…"] if busy[0] else [])   # fit keeps the last rows
        tail = [r for ln in lines for r in wrap(ln, w, curses.A_DIM)]
        rows, off = fit(h - 1, upper, opts, a0, a1, hint, tail, off)
        for y, (ln, attr) in enumerate(rows[:h - 1]):
            scr.addstr(y, 0, ln, attr)
        scr.refresh()
        return off

    i = max(0, base - back)
    while i < len(seq):
        e, n = seq[i], i - base + 1
        if e.get("_closed"):
            opts = [("r", "↺ Reopen: " + ("not done after all (files it again and tells the agent)" if e["_closed"] == "done"
                                         else "still needed (files it again)")),
                    ("s", "Skip"), ("o", "↗ Open the agent's chat")]
        elif e["id"]:
            opts = [("d", "✔ Done (a note for the agent, optional)"), ("s", "Skip")]
            opts.append(("f", "⇱ Bring the tab to the front" + ("" if e.get("tab") and e["at"] == HOST
                                                                else ": ask the agent to front what it staged")))
            cs = e.get("copy") or []
            opts[:0] = [("c" if len(cs) == 1 else f"c{j}", f"⧉ Copy to your clipboard: {short_copy(c)}") for j, c in enumerate(cs)]
            if links_of(e) and e["at"] == HOST:
                ls = links_of(e)
                opts[:0] = ([("l", f"🌐 Open all {len(ls)} pages, marked (l)")] if len(ls) > 1 else []) + [
                    ("l" if len(ls) == 1 else f"l{j}", f"🌐 Open the page, marked: {ln['url']}" + (f" in {ln['browser']}" if ln.get("browser") else ""))
                    for j, ln in enumerate(ls)]
            if e.get("_gone"):
                opts.insert(0, ("t", "⌛ Stale (it names a script that is gone): ask the agent whether it still matters"))
            else:
                opts.append(("t", "⌛ Stale: ask the agent whether it still matters"))
            opts += [("u", "✎ Instructions not enough: ask the agent to rewrite it"),
                     ("b", f"▶ Stage it here ({HOST}): ask the agent to set it up (or again) in the browser or app"),
                     ("e", "▶ Stage it on a machine you choose: the same, there"),
                     ("m", "✉ Message the agent"),
                     ("x", "✖ Drop: no longer needed (nobody is told)"), ("o", "↗ Open the agent's chat")]
        else:
            told = ", and its agent is told" if e["agent"].get("pane") else ""
            opts = [("d", "✔ Ran it (a note: how it went): off the list" + told),
                    ("s", "Skip for now (a script: run it; its .log takes it off the list)"),
                    ("w", "✖ Won't run it (a note: why): off the list" + told)]
            if e["agent"].get("pane"):
                opts += [("t", "⌛ Stale: ask the agent whether it still matters"),
                         ("u", "✎ Not clear enough: ask the agent to rewrite it"),
                         ("m", "✉ Message the agent (it stays on the list)")]
            opts.append(("x", "✖ Drop: no longer needed (its .log says so; nobody is told)"))
            if e["agent"].get("pane"):
                opts.append(("o", "↗ Open the agent's chat"))
        sel, off = 0, 0
        while True:
            off = draw(e, n, opts, sel, off)
            c = key(scr)
            if scroll(scr, c, off) is not None:   # the context of an errand taller than the pane
                off = scroll(scr, c, off)
                continue
            if c in ("up", "k"):
                sel = (sel - 1) % len(opts)
                continue
            if c in ("down", "j"):
                sel = (sel + 1) % len(opts)
                continue
            if c in ("q", "esc"):
                return log
            if c == "p":
                if i:
                    i -= 1
                    break
                with lock:
                    log.append("nothing earlier to go back to")
                continue
            if c == "\t":   # every errand, one line each: Enter goes to it
                n_ = browse(scr, "errands: every open one" + (" here" if here else ""),
                            [(f"[{x['_closed']}] " if x.get("_closed") else "") + f"{x['at']} · {x['agent'].get('repo') or '?'} · {x['what']}"
                             for x in seq[base:]], i - base)
                if n_ is not None:
                    i = base + n_
                    break
                continue
            k = opts[sel][0] if c == "enter" else c
            if k not in {o[0] for o in opts}:
                continue
            fill = dict(id=e["id"], at=e["at"], what=e["what"], script=e.get("script"))
            S = "_S" if not e["id"] else ""   # a script's texts
            if not e["id"] and k in "dwx":   # a script's outcome: its .log, and its agent told
                note = "" if k == "x" else prompt(scr, ("How it went" if k == "d" else "Why not") +
                                                  (", for the agent" if e["agent"].get("pane") else ", for its .log") + " (Enter for none, Esc back): ", None)
                if note is None:
                    continue   # backed out: still this one
                kind = {"d": "ran", "w": "skipped", "x": "dropped"}[k]
                bg(f"{e['script']} {kind}", lambda e=e, note=note, kind=kind: script_done(e, ms, note, kind))
            elif k == "d":
                note = prompt(scr, "A note for the agent (Enter for none, Esc back): ", None)
                if note is None:
                    continue   # not done: still this errand
                bg(f"{e['id']} done", lambda e=e, note=note: close_one(e, ms, note, True, quiet=True))
                e["_closed"], e["_closed_at"] = "done", time.strftime("%Y-%m-%dT%H:%M:%S%z")
            elif k == "t":
                dep = release(e)
                bg(f"{e['id'] or e['script']} stale", lambda e=e, f=fill, dep=dep: send_back(e, globals()["STALE" + S].format(**f, note=dep)))
                if e["id"]:
                    e["_closed"], e["_closed_at"] = "sent back", time.strftime("%Y-%m-%dT%H:%M:%S%z")
            elif k == "u":
                note = prompt(scr, "What is missing (Enter to skip, Esc back): ", None)
                if note is None:
                    continue
                dep = release(e)
                bg(f"{e['id'] or e['script']} unclear", lambda e=e, f=fill, note=note, dep=dep: send_back(e, globals()["UNCLEAR" + S].format(**f, note=(f" The user: {note}" + ("" if note[-1] in ".?!" else ".") if note else "") + dep)))
                if e["id"]:
                    e["_closed"], e["_closed_at"] = "sent back", time.strftime("%Y-%m-%dT%H:%M:%S%z")
            elif k == "m":
                note = prompt(scr, "Message to the agent: ")
                if not note:
                    continue   # nothing typed: still this errand
                bg(f"{e['id'] or e['script']} message", lambda e=e, f=fill, note=note: tell(e, globals()["MESSAGE" + S].format(**f, note=note)))
            elif k in "be":
                on = HOST
                if k == "e":
                    names = sorted({v[0] for v in ms.values()})
                    j = browse(scr, f"stage errand {e['id']} on which machine?", names,
                               names.index(e["at"]) if e["at"] in names else 0)
                    if j is None:
                        continue   # backed out: still this errand
                    on = names[j]
                if stall(e) and links_of(e):   # its agent can't set it up now: open its pages there, marked
                    import tabs
                    owner = {x: e["agent"].get(x) for x in ("via", "pane", "repo", "machine")}
                    key_ = "" if on == HOST else next((m for m, v in ms.items() if v[0] == on), "")
                    for ln in links_of(e):
                        bg(f"{e['id']} link on {on}", lambda ln=ln, owner=owner, e=e, key_=key_: tabs.open_link(ln, owner, task_of(e), on=key_))
                    continue   # the same errand: do it there
                bg(f"{e['id']} stage on {on}", lambda e=e, f=fill, on=on: tell(e, STAGE.format(**f, on=on, note="")))
            elif k == "x":
                bg(f"{e['id']} dropped", lambda e=e: close_one(e, ms, "", False, quiet=True))
                e["_closed"], e["_closed_at"] = "dropped", time.strftime("%Y-%m-%dT%H:%M:%S%z")
            elif k == "r":
                try:
                    said = reopen(e, ms)
                except Exception as x:   # its machine is unreachable: say so, keep the screen
                    said = f"not reopened ({x})"
                with lock:
                    log.append(f"{e['id']}: {said}")
                break   # the same errand (i unchanged), open again: drawn with its usual choices
            elif k == "f" and not (e.get("tab") and e["at"] == HOST):   # a staged tab: its agent knows where
                bg(f"{e['id']} front", lambda e=e, f=fill: tell(e, FRONT.format(**f)))
            elif k == "f":
                import tabs
                t = e["tab"]
                try:
                    said = tabs.front_tab(t["browser"], t["id"], t.get("url"))
                except (Exception, SystemExit) as x:   # no browsers file, browser gone: say so, keep the screen
                    said = f"failed ({x})"
                with lock:
                    log.append(f"{e['id']}: {said}")
                continue   # the same errand: now do it
            elif k.startswith("c"):
                c = (e.get("copy") or [""])[0 if k == "c" else int(k[1:])]
                try:
                    said = to_clipboard(c)
                except OSError as x:
                    said = f"not copied ({x})"
                with lock:
                    log.append(f"{e['id']}: {said}")
                continue   # the same errand: now paste it
            elif k.startswith("l"):
                import tabs
                owner = {x: e["agent"].get(x) for x in ("via", "pane", "repo", "machine")}
                for ln in links_of(e) if k == "l" else [links_of(e)[int(k[1:])]]:   # each page its own tab
                    bg(f"{e['id']} link", lambda ln=ln, owner=owner, e=e: tabs.open_link(ln, owner, task_of(e)))
                continue   # the same errand: the page opens (and its marks appear) while you read it
            elif k == "o":
                a = e["agent"]
                said = ("no pane recorded" if not a.get("pane") else f"{a['machine']} isn't reachable from here"
                        if e.get("_am", e["_m"]) is None else jump(e.get("_am", e["_m"]), a["pane"], a.get("via") or "herdr"))
                with lock:
                    log.append(f"{e['id']}: {said or 'opened its chat'}")
                continue   # back from the chat, the same errand
            i += 1
            break
    end = time.time() + 20
    while busy[0] and time.time() < end:   # a prompt on its way is finished, not cut off
        time.sleep(0.2)
    return log


def go(here=False, back=0):
    if not curses:
        sys.exit("errands needs curses for its screen (errands list prints the list)")
    log = curses.wrapper(tui, here, back)
    print("\n".join(log) if log else "no changes")


def task_of(e):
    """The work task an errand's link tab belongs to: its --task, else the errand itself."""
    return e.get("task") or f"errand {e['id']}"


def refuse(why):
    """One of add's checks failed: exit with why, or with ERRANDS_STRICT=0 a warning and the errand is filed anyway."""
    if os.environ.get("ERRANDS_STRICT", "1") == "0":
        print("warning: " + why, file=sys.stderr)
    else:
        sys.exit(why)


def mine_open():
    """This agent's open errands filed on this machine."""
    me, out = whoami()[1], []
    for f in glob.glob(os.path.join(DIR, "*.json")):
        with contextlib.suppress(OSError, ValueError):
            o = json.load(open(f, encoding="utf-8"))
            if me and o.get("agent", {}).get("pane") == me:
                out.append(o)
    return sorted(out, key=lambda o: o.get("added", ""))


def file_errand(at, what, why="", eid=None, added=None, **extra):
    """Write an errand file for this agent (tabs adds "tab"; edit passes its id and time); the errand."""
    e = {"id": eid or os.urandom(2).hex(), "at": at, "what": what, "why": why,
         "added": added or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
         "agent": dict(zip(("via", "pane"), whoami()), repo=git_repo(os.getcwd()), machine=HOST), **extra}
    if not e["agent"].get("pane"):   # filed over ssh, from cron: the person's answer would reach nobody
        print(f"errands: WARNING: no agent pane found here, so nobody is told when errand {e['id']} is done. File it from "
              "your own pane, on the machine you run on (--at names theirs), or check `errands list` yourself", file=sys.stderr)
    os.makedirs(DIR, exist_ok=True)
    write_durable(os.path.join(DIR, e["id"] + ".json"), json.dumps(e, ensure_ascii=False, indent=1))
    return e


def short_copy(c):
    one = " ".join(c.split())
    return one if len(one) <= 60 else one[:57] + "…"


def to_clipboard(text):
    """Put text on this machine's clipboard: wl-copy, xclip, xsel, pbcopy or clip, else OSC 52 (the terminal's own
    clipboard, which also reaches a desk over ssh). What happened, as text."""
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-ib"], ["pbcopy"], ["clip"]):
        if shutil.which(cmd[0]):
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                if subprocess.run(cmd, input=text, text=True, timeout=5,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                    return f"copied ({cmd[0]})"
    import base64
    with open("/dev/tty", "w") as t:
        t.write("\033]52;c;" + base64.b64encode(text.encode()).decode() + "\a")
    return "copied (through the terminal)"


def links_of(e):
    """An errand's pages: "links", or 0.10's single "link"."""
    return e.get("links") or ([e["link"]] if e.get("link") else [])


def edit(args):
    """errands edit ID [add's options] [WHAT]: the errand changed in place, same id, same place in the list (no gap
    for a drop and add again): what is given replaces, the rest is kept; every add check runs on the result."""
    if not args:
        sys.exit(__doc__)
    f = os.path.join(DIR, args[0] + ".json")
    try:
        old = json.load(open(f, encoding="utf-8"))
    except (OSError, ValueError):
        sys.exit(f"errands edit: no open errand {args[0]} filed here (`errands list` shows the ids)")
    if old["agent"].get("pane") != whoami()[1]:
        sys.exit(f"errands edit: errand {args[0]} is {who(old)}'s: only the agent that filed it changes it")
    add(args[1:], old)


def add(args, old=None):
    at, why, what, task, frm, ls = None, "", [], None, None, []   # ls: [url, browser, points] per --link
    done_if, again, no_page, only, after, copy = None, False, False, None, [], []
    by = check = None
    if old:   # edit: the old errand's fields unless given again
        at, why, done_if, task, only = old["at"], old.get("why", ""), old.get("done_if"), old.get("task"), old.get("only_human")
        after, copy, again, no_page = list(old.get("after", [])), list(old.get("copy", [])), True, True
        given = set(args)
        after = [] if "--after" in given else after
        copy = [] if "--copy" in given else copy
    while args:
        a = args.pop(0)
        if a == "--at" and args: at = args.pop(0)
        elif a == "--done-if" and args: done_if = args.pop(0)
        elif a == "--again": again = True
        elif a == "--no-page": no_page = True
        elif a == "--only-human" and args: only = args.pop(0)
        elif a == "--why" and args: why = args.pop(0)
        elif a == "--task" and args: task = args.pop(0)
        elif a == "--from" and args: frm = args.pop(0)
        elif a == "--by" and args: by = args.pop(0)
        elif a == "--check" and args: check = args.pop(0)
        elif a == "--after" and args: after.append(args.pop(0))
        elif a == "--copy" and args: copy.append(args.pop(0))
        elif a == "--link" and args: ls.append([args.pop(0), None, [], None])
        elif a == "--browser" and args and ls: ls[-1][1] = args.pop(0)
        elif a == "--point" and args and ls: ls[-1][2].append(args.pop(0))
        elif a == "--js" and args and ls:
            code = args.pop(0)
            ls[-1][3] = open(code[1:], encoding="utf-8").read() if code.startswith("@") else code
        elif a in ("--browser", "--point", "--js"): sys.exit(f"errands add: {a} belongs to a --link: put it after one")
        else: what.append(a)
    if old and not what:
        what = [old["what"]]
    if not at or not what:
        sys.exit(__doc__)
    what = " ".join(what)
    if not (done_if or "").strip():   # without it, a side remark ("a new terminal opens there") is read as the task
        refuse('errands add: --done-if TEXT is required: what the person sees when it worked ("the dock\'s lights go green", '
               '"the script\'s log ends with ok"), so a side remark is never read as the task')
    if not why.strip():
        refuse('errands add: --why TEXT is required: why the task exists, what it is for and what waits on it '
               '("story 4.2 deploys once the key is enrolled"), shown on the card')
    if ELIDED.search(what):
        refuse('errands add: "> ... >" leaves out steps: write every click, as they will see it')
    if not ls and not URL.search(what) and (m := re.search(r"\b(open (the )?link|the link|open it)\b", what, re.I)) \
            and not WHERE.search(what):   # "the link in the email we sent you" says where it is
        refuse(f'errands add: "{m.group(0)}" but no link: --link URL (or the URL in the text), or say what to open')
    if not (ls or no_page or what.startswith("Look at the tab") or URL.search(what)) and WEB.search(what + " " + why):
        refuse("errands add: it happens on a web page but gives no address: --link URL (or the URL in the text). "
               "--no-page if no page is involved after all")
    on_page = ls or not no_page and (URL.search(what) or WEB.search(what + " " + why))
    if on_page and not only and DOABLE.search(what):
        if not HUMAN.search(what):
            refuse(f'errands add: "{DOABLE.search(what).group(0).strip()}" on a page is work you can do: {STEER}. '
                   'If you can\'t (no browser you may drive at that machine, or it needs their words or judgment): '
                   '--only-human "why", shown on the card')
        else:
            print(f"errands add: NOTE: the page part (\"{DOABLE.search(what).group(0).strip()}\") is yours: {STEER}",
                  file=sys.stderr)
    ns = {}
    exec(PROBE.split("ops = os.environ")[0], ns)
    if at == HOST and (gone := ns["GONE"](what)):   # a path at another machine is that machine's to check
        refuse(f"errands add: {', '.join(gone)} doesn't exist: write the script first, or fix the path")
    import difflib
    me = whoami()[1]
    for f in [] if again else os.listdir(DIR) if os.path.isdir(DIR) else []:
        with contextlib.suppress(OSError, ValueError, KeyError):
            o = json.load(open(os.path.join(DIR, f), encoding="utf-8"))
            if o["agent"].get("pane") == me and o["at"] == at and \
                    difflib.SequenceMatcher(None, o["what"].lower(), what.lower()).ratio() > 0.8:
                refuse(f"errands add: your open errand {o['id']} asks nearly the same: \"{o['what']}\". They would "
                       f"answer it twice. Keep it, or `errands drop {o['id']}` and file this; --again files both")
                break
    extra = {"task": task, "done_if": done_if} if task else {"done_if": done_if}
    if only:
        extra["only_human"] = only
    for x in after:   # the person meets it only once these are off the list
        if not os.path.exists(os.path.join(DIR, x + ".json")):
            refuse(f"errands add: --after {x}: no open errand {x} filed here (`errands list` shows the ids)")
    if after:
        extra["after"] = after
    if copy:
        extra["copy"] = copy
    if by:   # Ben 2026-12-17: errands get deadlines too
        extra["by"] = from_time(by) or sys.exit(f'errands add: --by {by}: an ISO date or date and time ("2026-12-20" or '
                                                 '"2026-12-20 18:00")')
        if due(extra) <= time.time():
            sys.exit(f"errands add: --by {by} has passed: a deadline still ahead")
    if check:   # Ben 2026-12-20: errands that close themselves
        extra.update(check=check, check_cwd=os.getcwd())
    if frm:
        extra["from"] = from_time(frm) or sys.exit(f'errands add: --from {frm}: an ISO date or date and time '
                                                    '("2026-12-09" or "2026-12-09 09:00")')
    if ls:
        import tabs
        links = [tabs.link_from(*x) for x in ls]
        for link in links:
            if why_not := tabs.link_valid(link):
                sys.exit("errands add: " + why_not)
            if not (link.get("point") or link.get("js") or tabs.SIGNIN.search(link["url"] + " " + what)):
                refuse(f"errands add: --link {link['url']}: mark what they must find or click on it (--point "
                       "\"TEXT|LABEL\" after the --link: point-here draws a box and an arrow there) and fill what you may "
                       "(--js, every required field), so the page needs no search. A sign-in page needs neither")
        extra.update({"link": links[0]} if len(links) == 1 else {"links": links})
    if old:
        mine = ("id", "at", "what", "why", "added", "agent", "task", "done_if", "only_human", "after", "copy")
        extra = {**{k: v for k, v in old.items() if k not in mine and not (ls and k in ("link", "links"))
                    and not (check == "" and k in ("check", "check_cwd"))}, **extra}   # --check "": none
        e = file_errand(at, what, why, eid=old["id"], added=old["added"], **extra)
        return print(f"errand {e['id']} changed: at {at}: {e['what']}")
    e = file_errand(at, what, why, **extra)
    earlier = [o for o in mine_open() if o["id"] != e["id"] and o["id"] not in after]
    if earlier:
        print("errands add: NOTE: your other open errands: " + "; ".join(f"{o['id']} \"{o['what'][:50]}\"" for o in earlier)
              + f". If this one needs any of them done first: `errands edit {e['id']} --after ID`",
              file=sys.stderr)
    print(f"errand {e['id']}: at {at}: {e['what']}" + (f"\nhidden until {e['from']}" if frm else "") + "".join(
          f"\nlink: {u}, opened (and marked) when the user chooses it; after, `tabs use --browser {b or 'NAME'} "
          f"--task \"{task_of(e)}\" --for link {u}` is that tab" for u, b, *_ in ls))


def close(eid, note, tell):
    ms, items, _ = gather()
    hit = [e for e in items if e["id"] == eid]
    if not hit:
        sys.exit(f"no open errand {eid} (errands lists them)")
    try:
        close_one(hit[0], ms, note, tell)
    except (RuntimeError, OSError, subprocess.SubprocessError) as x:
        sys.exit(f"errand {eid} not closed: {ms[hit[0]['_m']][0]} can't be reached ({x})")


def close_one(e, ms, note, tell, quiet=False, how=None):
    """Remove the errand; with tell, prompt the agent that filed it. Prints what happened, or returns it (quiet).
    how: what the history records (default done or dropped; "sent back" for stale or unclear)."""
    out = []
    print_ = out.append if quiet else print
    eid, m = e["id"], e["_m"]
    rel = f".local/state/errands/{eid}.json"
    if relayed(m, ms):
        relay_op(m, {"op": "rm", "path": rel})
    elif m:
        r = subprocess.run(SSH + [ms[m][1], "rm -f " + shlex.quote(rel)], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
        if r.returncode:   # still open there: never said to be closed
            raise RuntimeError(r.stderr.strip() or f"ssh exit {r.returncode}")
    else:
        with contextlib.suppress(FileNotFoundError):   # its check closed it first: the note still goes to its agent
            os.remove(os.path.join(DIR, eid + ".json"))
    if tell and e.get("tab") and not m:   # done: the human has looked, so the tab's 👉 goes
        import tabs
        with contextlib.suppress(Exception, SystemExit):
            tabs.unflag(e["tab"]["browser"], e["tab"]["id"], e["tab"].get("url"))
    with contextlib.suppress(OSError):
        remember("errands", {"errand": {k: v for k, v in e.items() if k not in ("_closed", "_closed_at")},
                             "closed": how or ("done" if tell else "dropped")})
    pane = e["agent"].get("pane")
    if tell and pane:
        try:
            submit(m, pane, via=e["agent"].get("via") or "herdr", ms=ms, text=f"[errands] The user did errand {eid} at {e['at']}: {e['what']}" + (f" -- {note}" if note else ""))
            print_(f"done {eid}; told {who(e)}")
        except Exception as x:  # the pane is gone, or its connector is down: the errand is closed anyway
            print_(f"done {eid}; could not tell its agent ({x})")
    else:
        print_(f"done {eid}; nobody to tell (filed from no agent's pane)" if tell else f"dropped {eid}")
    return "; ".join(out)


def script_done(e, ms, note="", kind="skipped"):
    """A waiting script's outcome (the user ran it, won't, or it's no longer needed) into its .log, which takes it off the
    list, and the agent in its OPS_FROM told (not for dropped). Without OPS_FROM the log is all there is. A message."""
    s = e["script"]
    text = ({"ran": "RAN: the user says they ran this script; this log is not its output",
             "skipped": "SKIPPED: the user chose not to run this script",
             "dropped": "DROPPED: the user marked this script no longer needed"}[kind]
            + f" (errands, {time.strftime('%Y-%m-%d %H:%M')})" + (f": {note}" if note else "") + "\n")
    log, m = s[:-3] + ".log", e["_m"]
    if relayed(m, ms):
        relay_op(m, {"op": "append", "path": log, "content": text})
    elif m:
        dest = '"$HOME"/' + shlex.quote(log[2:]) if log.startswith("~/") else shlex.quote(log)
        r = subprocess.run(SSH + [ms[m][1], "cat >> " + dest], input=text, capture_output=True, text=True, timeout=15)
        if r.returncode:
            raise RuntimeError(r.stderr.strip() or f"ssh exit {r.returncode}")
    else:
        with open(os.path.expanduser(log), "a", encoding="utf-8") as fh:
            fh.write(text)
    a = e["agent"]
    if kind == "dropped" or not a.get("pane"):
        return "off the list" + ("" if kind == "dropped" else "; no OPS_FROM: the note is in its log")
    if e.get("_am") is None:
        return f"off the list; its agent is on {a['machine']}, which isn't reachable from here"
    did = "ran" if kind == "ran" else "won't run"   # outside the f-string: a quote of the other kind in one needs 3.12
    submit(e["_am"], a["pane"], via=a.get("via") or "herdr", ms=ms, text=f"[ops] The user {did} {s}"
           + (f": {note}" if note else "") + f". Its log says so: {log}")
    return f"off the list; told the agent in {a['pane']}"


def reopen(e, ms):
    """File a closed errand again, as it was, on its machine; one marked done tells its agent. A message."""
    m, was = e["_m"], e.pop("_closed")
    for k in ("_closed_at", "check", "check_cwd"):   # a check that closed it would close it again within a minute
        e.pop(k, None)
    body = json.dumps({k: v for k, v in e.items() if not k.startswith("_")}, ensure_ascii=False, indent=1)
    if relayed(m, ms):
        relay_op(m, {"op": "write", "path": f".local/state/errands/{e['id']}.json", "content": body})
    elif m:
        r = subprocess.run(SSH + [ms[m][1], "mkdir -p .local/state/errands && cat > " + shlex.quote(f".local/state/errands/{e['id']}.json")],
                           input=body, capture_output=True, text=True, timeout=15)
        if r.returncode:
            e["_closed"] = was
            raise RuntimeError(r.stderr.strip() or f"ssh exit {r.returncode}")
    else:
        os.makedirs(DIR, exist_ok=True)
        write_durable(os.path.join(DIR, e["id"] + ".json"), body)
    pane = e["agent"].get("pane")
    if was == "done" and pane:
        submit(m, pane, via=e["agent"].get("via") or "herdr", ms=ms, text=f"[errands] The user reopened errand {e['id']} at "
               f"{e['at']}: not done after all, ignore the earlier \"The user did\": {e['what']}")
        return f"reopened; told {who(e)}"
    return "reopened"


def main(a):
    here = "--here" in a
    a = [x for x in a if x != "--here"]
    if not a:   # the screen at a terminal; a pipe or an agent gets the list
        return go(here) if sys.stdin.isatty() and sys.stdout.isatty() else show(here)
    if a == ["list"]:
        return show(here)
    if a == ["go"]:
        return go(here)
    if a == ["again"]:
        return go(here, back=1)
    if a[0] == "add":
        return add(a[1:])
    if a[0] == "edit":
        return edit(a[1:])
    if a[0] in ("done", "drop") and len(a) >= 2:
        return close(a[1], " ".join(a[2:]), a[0] == "done")
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
