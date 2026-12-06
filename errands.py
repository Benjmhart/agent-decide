#!/usr/bin/env python3
"""errands: what you have to do yourself, at a particular machine, on every machine herdr reaches (decide's sibling:
decide is for your decisions, errands for your hands).

  errands [--here]            the screen: each errand in turn (this machine's first; --here: only those): done, skip,
                              stale, unclear, stage it or a message (each prompts the agent that filed it, then the next), drop,
                              open the agent's chat
  errands list [--here]       the list as text, grouped by machine (what `errands` prints to a pipe or an agent)
  errands add --at HOST [--why TEXT] [--task ID] [--from WHEN] [--link URL [--browser NAME] [--point "TEXT|LABEL"]...] WHAT
                              an agent: you must do WHAT at HOST (or said you will when you are there). --link: the
                              page it happens on; the screen opens it in that browser when you choose it, the --point
                              targets marked by point-here ("css:SELECTOR|LABEL" for a selector), so no tab waits open.
                              --from 2026-12-09 or "2026-12-09 09:00": hidden until then, when it becomes relevant
  errands done ID [NOTE]      done: removes it and tells the agent that filed it (a prompt), NOTE included
  errands drop ID [REASON]    no longer needed: removes it without telling anyone

One JSON file per errand in ~/.local/state/errands/ on the filing agent's machine. Scripts waiting for you: each
*.sh in $ERRANDS_SCRIPTS (default $OPS) with a `# NEEDS-BEN: why` line and no .log beside it yet (the script writes
its .log when it runs). Standard library; shares decide.py's machine list and prompt.
"""
import contextlib, json, os, shlex, shutil, subprocess, sys, textwrap, time
from decide import HOST, STATE_ROOT, from_time, later, when, machines, submit, git_repo, whoami, jump, key, prompt, curses

DIR = os.path.join(STATE_ROOT, "errands")
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5"]
# Runs here or over ssh: this machine's errands and waiting scripts, as JSON.
PROBE = r'''
import glob, json, os, re
st = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
out = {"errands": [], "scripts": []}
for f in glob.glob(os.path.join(st, "errands", "*.json")):
    try: out["errands"].append(json.load(open(f, encoding="utf-8")))
    except (OSError, ValueError): pass
ops = os.environ.get("ERRANDS_SCRIPTS") or os.environ.get("OPS")
for s in sorted(glob.glob(os.path.join(ops, "*.sh")) if ops else []):
    try: m = re.search(r"^# NEEDS-BEN: *(.*)$", open(s, encoding="utf-8", errors="replace").read(), re.M)
    except OSError: continue
    if m and not os.path.exists(s[:-3] + ".log"):
        out["scripts"].append(["~" + s[len(os.path.expanduser("~")):] if s.startswith(os.path.expanduser("~") + "/") else s, m.group(1).strip()])
print(json.dumps(out))
'''


def probe(m, ms):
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
        items += [{"id": "", "at": ms[m][0], "what": f"run {s}", "why": w, "_m": m,
                   "agent": {"repo": "script", "machine": ms[m][0]}} for s, w in got["scripts"]]
    return ms, items, off


def now_and_later(items):
    """(errands to show now, those whose --from is still ahead)."""
    return [e for e in items if not later(e)], [e for e in items if later(e)]


def who(e):
    a = e["agent"]
    return "a script waiting for you" if a.get("repo") == "script" else f"the {a.get('repo')} agent on {a.get('machine')}"


def order(items):
    """This machine first, then by machine; within one, each agent's errands together, oldest first."""
    return sorted(items, key=lambda e: (e["at"] != HOST, e["at"], who(e), e.get("added", "")))


def card(e, n, width):
    """One errand as text: its number and id, what to do (wrapped), what it unblocks, who filed it."""
    pad = " " * 11   # under the text, past "  1. c59c  "
    out = textwrap.wrap(e["what"], width, initial_indent=f"{n:>3}. {e['id'] or '----'}  ", subsequent_indent=pad)
    if e.get("why"):
        out += textwrap.wrap(e["why"], width, initial_indent=pad + "Unblocks: ", subsequent_indent=pad + "          ")
    if e.get("tab"):
        t = e["tab"]
        out.append(pad + f"Tab: '{t.get('title') or t['url']}' in {t['browser']} (`tabs front {t['id'][:8]}`)")
    if e.get("link"):
        out.append(pad + f"Link: {e['link']['url']}" + (f" in {e['link']['browser']}" if e['link'].get('browser') else "")
                   + " (the errands screen opens it, marked)")
    out.append(pad + "For: " + who(e) + (f", filed {when(e.get('added'))}" if when(e.get("added")) else ""))
    return "\n".join(out)


HOWTO = """Work down the list. For each one:
  errands done ID [NOTE]   when you have done it: it is removed and the agent that filed it is told (NOTE too)
  errands drop ID          when it no longer matters: removed, nobody is told
  errands                  at a terminal: each one in turn: done, stale, unclear, stage it (the agent is asked), drop
A script waiting for you has no id: run it, and its .log takes it off the list."""


def show(here=False):
    ms, items, off = gather()
    if here:
        items = [e for e in items if e["at"] == HOST]
    items, ahead = now_and_later(items)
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
    if off:
        print(f"\nnot checked (unreachable): {' '.join(off)}")
    if items:
        print("\n" + HOWTO)


STALE = ("[errands] Ben flagged your errand {id} at {at} as stale: \"{what}\". Check whether it is still needed: if not, "
         "`errands drop {id}`; if it is, drop it and file it again as it stands now (`errands add`).{note}")
STAGE = ("[errands] Ben is about to do your errand {id} at {at}: \"{what}\". Stage it for him now on {at}: open what it "
         "needs in the right browser profile or app (the exact page, signed in where you can, fields filled as far as you "
         "may), or re-stage it if it was closed, then say in your reply that it is ready and where.{note}")
MESSAGE = "[errands] Ben, on your errand {id} at {at} (\"{what}\"): {note}"
UNCLEAR = ("[errands] Ben couldn't do your errand {id} at {at} from its instructions: \"{what}\".{note} Rewrite it so it "
           "stands alone at that machine (exact steps, paths, URLs, what to tell you after): `errands drop {id}`, then "
           "`errands add` again.")


def tui(scr, here=False):
    """Every errand in turn, this machine's first (Ben 2026-12-05: "a tui that traverses a list of requests similar to
    decide"). Done, skip, stale and unclear (each prompts the agent and moves on), drop, open the agent's chat."""
    import threading
    curses.curs_set(0)
    curses.use_default_colors()
    scr.keypad(True)
    scr.timeout(1000)
    ms, items, off = gather()
    todo = order(now_and_later([e for e in items if e["at"] == HOST] if here else items)[0])
    log, busy = [], [0]
    lock = threading.Lock()

    def bg(what, fn):
        def run():
            try:
                r = fn()
            except Exception as x:   # the pane is gone, herdr is down: say so in the log, never crash the screen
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
        submit(e["_m"], a["pane"], via=a.get("via") or "herdr", ms=ms, text=text)
        return f"told {who(e)}"

    def draw(e, n, items_, sel):
        h, w = scr.getmaxyx()
        scr.erase()
        y = 0

        def put(text, attr=0, ind=""):
            nonlocal y
            for ln in textwrap.wrap(text, max(20, w - 1 - len(ind))) or [""]:
                if y < h - 1:
                    scr.addstr(y, 0, (ind + ln)[:w - 1], attr)
                    y += 1
        put(f"[{n} of {len(todo)}]  at {e['at']}" + ("  (you are here)" if e["at"] == HOST else "") + f"  ·  for {who(e)}"
            + (f", filed {when(e.get('added'))}" if when(e.get("added")) else ""), curses.A_BOLD)
        put("")
        put(e["what"])
        if e.get("why"):
            put("")
            put("Unblocks: " + e["why"], curses.A_DIM)
        put("")
        for i, (k, label) in enumerate(items_):
            put(f"{'❯' if i == sel else ' '} {label}", curses.A_REVERSE if i == sel else 0)
        put("")
        put("Enter choose · ↑/↓ move · " + ("f front · " if e.get("tab") and e["at"] == HOST else "") + ("l link · " if e.get("link") and e["at"] == HOST else "") + "d done · s skip · t stale · u unclear · b stage · m message · x drop · o open the chat · q quit", curses.A_DIM)
        with lock:
            lines = ([f"telling {busy[0]} agent(s)…"] if busy[0] else []) + log[-max(0, h - y - 2):]
        for ln in lines:
            put(ln, curses.A_DIM)
        scr.refresh()

    for n, e in enumerate(todo, 1):
        if e["id"]:
            opts = [("d", "✔ Done (a note for the agent, optional)"), ("s", "Skip")]
            if e.get("tab") and e["at"] == HOST:
                opts.append(("f", "⇱ Bring the tab to the front"))
            if e.get("link") and e["at"] == HOST:
                opts.insert(0, ("l", f"🌐 Open the page, marked: {e['link']['url']}" +
                                (f" in {e['link']['browser']}" if e["link"].get("browser") else "")))
            opts += [("t", "⌛ Stale: ask the agent whether it still matters"),
                     ("u", "✎ Instructions not enough: ask the agent to rewrite it"),
                     ("b", "▶ Stage it: ask the agent to set it up (or again) in the browser or app"),
                     ("m", "✉ Message the agent (\"step 1 done, automate the rest if you can\"); it stays open"),
                     ("x", "✖ Drop: no longer needed (nobody is told)"), ("o", "↗ Open the agent's chat")]
        else:
            opts = [("s", "Next (a script: run it; its .log takes it off the list)")]
        sel = 0
        while True:
            draw(e, n, opts, sel)
            c = key(scr)
            if c in ("up", "k"):
                sel = (sel - 1) % len(opts)
                continue
            if c in ("down", "j"):
                sel = (sel + 1) % len(opts)
                continue
            if c in ("q", "esc"):
                return log
            k = opts[sel][0] if c == "enter" else c
            if k not in {o[0] for o in opts}:
                continue
            fill = dict(id=e["id"], at=e["at"], what=e["what"])
            if k == "d":
                note = prompt(scr, "A note for the agent (Enter for none): ")
                bg(f"{e['id']} done", lambda e=e, note=note: close_one(e, ms, note, True, quiet=True))
            elif k == "t":
                bg(f"{e['id']} stale", lambda e=e, f=fill: tell(e, STALE.format(**f, note="")))
            elif k == "u":
                note = prompt(scr, "What is missing (Enter to skip): ")
                bg(f"{e['id']} unclear", lambda e=e, f=fill, note=note: tell(e, UNCLEAR.format(**f, note=f" Ben: {note}" + ("" if note[-1] in ".?!" else ".") if note else "")))
            elif k == "m":
                note = prompt(scr, "Message to the agent: ")
                if not note:
                    continue   # nothing typed: still this errand
                bg(f"{e['id']} message", lambda e=e, f=fill, note=note: tell(e, MESSAGE.format(**f, note=note)))
            elif k == "b":
                bg(f"{e['id']} stage", lambda e=e, f=fill: tell(e, STAGE.format(**f, note="")))
            elif k == "x":
                bg(f"{e['id']} dropped", lambda e=e: close_one(e, ms, "", False, quiet=True))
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
            elif k == "l":
                import tabs
                owner = {x: e["agent"].get(x) for x in ("via", "pane", "repo", "machine")}
                bg(f"{e['id']} link", lambda e=e, owner=owner: tabs.open_link(e["link"], owner, task_of(e)))
                continue   # the same errand: the page opens (and its marks appear) while you read it
            elif k == "o":
                a = e["agent"]
                said = jump(e["_m"], a.get("pane", ""), a.get("via") or "herdr") if a.get("pane") else "no pane recorded"
                with lock:
                    log.append(f"{e['id']}: {said or 'opened its chat'}")
                continue   # back from the chat, the same errand
            break
    end = time.time() + 20
    while busy[0] and time.time() < end:   # a prompt on its way is finished, not cut off
        time.sleep(0.2)
    return log


def go(here=False):
    if not curses:
        sys.exit("errands needs curses for its screen (errands list prints the list)")
    log = curses.wrapper(tui, here)
    print("\n".join(log) if log else "no changes")


def task_of(e):
    """The work task an errand's link tab belongs to: its --task, else the errand itself."""
    return e.get("task") or f"errand {e['id']}"


def file_errand(at, what, why="", **extra):
    """Write an errand file for this agent (tabs adds "tab"); the errand."""
    e = {"id": os.urandom(2).hex(), "at": at, "what": what, "why": why,
         "added": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
         "agent": dict(zip(("via", "pane"), whoami()), repo=git_repo(os.getcwd()), machine=HOST), **extra}
    os.makedirs(DIR, exist_ok=True)
    with open(os.path.join(DIR, e["id"] + ".json"), "w", encoding="utf-8") as fh:
        json.dump(e, fh, ensure_ascii=False, indent=1)
    return e


def add(args):
    at, why, what, task, url, browser, points, frm = None, "", [], None, None, None, [], None
    while args:
        a = args.pop(0)
        if a == "--at" and args: at = args.pop(0)
        elif a == "--why" and args: why = args.pop(0)
        elif a == "--task" and args: task = args.pop(0)
        elif a == "--from" and args: frm = args.pop(0)
        elif a == "--link" and args: url = args.pop(0)
        elif a == "--browser" and args: browser = args.pop(0)
        elif a == "--point" and args: points.append(args.pop(0))
        else: what.append(a)
    if not at or not what or (browser or points) and not url:
        sys.exit(__doc__)
    extra = {"task": task} if task else {}
    if frm:
        extra["from"] = from_time(frm) or sys.exit(f'errands add: --from {frm}: an ISO date or date and time '
                                                    '("2026-12-09" or "2026-12-09 09:00")')
    if url:
        import tabs
        link = tabs.link_from(url, browser, points)
        if why_not := tabs.link_valid(link):
            sys.exit("errands add: " + why_not)
        extra["link"] = link
    e = file_errand(at, " ".join(what), why, **extra)
    print(f"errand {e['id']}: at {at}: {e['what']}" + (f"\nhidden until {e['from']}" if frm else "") + (f"\nlink: {url}, opened (and marked) when Ben chooses it; "
          f"after, `tabs use --browser {browser or 'NAME'} --task \"{task_of(e)}\" --for link {url}` is that tab"
          if url else ""))


def close(eid, note, tell):
    ms, items, _ = gather()
    hit = [e for e in items if e["id"] == eid]
    if not hit:
        sys.exit(f"no open errand {eid} (errands lists them)")
    close_one(hit[0], ms, note, tell)


def close_one(e, ms, note, tell, quiet=False):
    """Remove the errand; with tell, prompt the agent that filed it. Prints what happened, or returns it (quiet)."""
    out = []
    print_ = out.append if quiet else print
    eid, m = e["id"], e["_m"]
    rel = f".local/state/errands/{eid}.json"
    if m:
        subprocess.run(SSH + [ms[m][1], "rm -f " + shlex.quote(rel)], capture_output=True, timeout=15, stdin=subprocess.DEVNULL)
    else:
        os.remove(os.path.join(DIR, eid + ".json"))
    if tell and e.get("tab") and not m:   # done: the human has looked, so the tab's 👉 goes
        import tabs
        with contextlib.suppress(Exception, SystemExit):
            tabs.unflag(e["tab"]["browser"], e["tab"]["id"], e["tab"].get("url"))
    pane = e["agent"].get("pane")
    if tell and pane:
        try:
            submit(m, pane, via=e["agent"].get("via") or "herdr", ms=ms, text=f"[errands] Ben did errand {eid} at {e['at']}: {e['what']}" + (f" -- {note}" if note else ""))
            print_(f"done {eid}; told {who(e)}")
        except Exception as x:  # the pane is gone, or herdr is down: the errand is closed anyway
            print_(f"done {eid}; could not tell its agent ({x})")
    else:
        print_(f"{'done' if tell else 'dropped'} {eid}")
    return "; ".join(out)


def main(a):
    here = "--here" in a
    a = [x for x in a if x != "--here"]
    if not a:   # the screen at a terminal; a pipe or an agent gets the list
        return go(here) if sys.stdin.isatty() and sys.stdout.isatty() else show(here)
    if a == ["list"]:
        return show(here)
    if a == ["go"]:
        return go(here)
    if a[0] == "add":
        return add(a[1:])
    if a[0] in ("done", "drop") and len(a) >= 2:
        return close(a[1], " ".join(a[2:]), a[0] == "done")
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
