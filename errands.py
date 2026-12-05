#!/usr/bin/env python3
"""errands: what you have to do yourself, at a particular machine, on every machine herdr reaches (decide's sibling:
decide is for your decisions, errands for your hands).

  errands                     every open errand, grouped by the machine you must be at, and scripts waiting for you
  errands --here              only the ones at this machine
  errands go                  this machine's, one at a time: done / skip / drop / open the agent's chat
  errands add --at HOST [--why TEXT] WHAT    an agent: you must do WHAT at HOST (or said you will when you are there)
  errands done ID [NOTE]      done: removes it and tells the agent that filed it (a prompt), NOTE included
  errands drop ID [REASON]    no longer needed: removes it without telling anyone

One JSON file per errand in ~/.local/state/errands/ on the filing agent's machine. Scripts waiting for you: each
*.sh in $ERRANDS_SCRIPTS (default $OPS) with a `# NEEDS-BEN: why` line and no .log beside it yet (the script writes
its .log when it runs). Standard library; shares decide.py's machine list and prompt.
"""
import json, os, shlex, shutil, subprocess, sys, textwrap, time
from decide import HOST, STATE_ROOT, machines, submit, git_repo, whoami, jump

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
    out.append(pad + "For: " + who(e) + (f", filed {e['added'][:10]}" if e.get("added") else ""))
    return "\n".join(out)


HOWTO = """Work down the list. For each one:
  errands done ID [NOTE]   when you have done it: it is removed and the agent that filed it is told (NOTE too)
  errands drop ID          when it no longer matters: removed, nobody is told
  errands go               one at a time, at this machine: done / skip / drop / open the agent's chat
A script waiting for you has no id: run it, and its .log takes it off the list."""


def show(here=False):
    ms, items, off = gather()
    if here:
        items = [e for e in items if e["at"] == HOST]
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
    if off:
        print(f"\nnot checked (unreachable): {' '.join(off)}")
    if items:
        print("\n" + HOWTO)


def go():
    """This machine's errands, one at a time."""
    ms, items, _ = gather()
    todo = order([e for e in items if e["at"] == HOST])
    if not todo:
        return print(f"no errands here at {HOST}")
    width = min(shutil.get_terminal_size((100, 24)).columns, 120) - 1
    for n, e in enumerate(todo, 1):
        print(f"\n[{n} of {len(todo)}]\n" + card(e, n, width))
        if not e["id"]:
            input(" " * 11 + "(a script: run it; Enter for the next one) ")
            continue
        while True:
            c = input(" " * 11 + "d done · s skip · x drop · o open the agent's chat · q quit: ").strip().lower()
            if c in ("d", "x"):
                note = input(" " * 11 + "a note for the agent (Enter for none): ").strip() if c == "d" else ""
                close_one(e, ms, note, c == "d")
                break
            if c == "o":
                a = e["agent"]
                said = jump(e["_m"], a.get("pane", ""), a.get("via") or "herdr") if a.get("pane") else "no pane recorded"
                print(" " * 11 + f"{said or 'opened'}")
            elif c in ("s", ""):
                break
            elif c == "q":
                return
    print("\nall done here")


def add(args):
    at, why, what = None, "", []
    while args:
        a = args.pop(0)
        if a == "--at" and args: at = args.pop(0)
        elif a == "--why" and args: why = args.pop(0)
        else: what.append(a)
    if not at or not what:
        sys.exit("usage: errands add --at HOST [--why TEXT] WHAT")
    e = {"id": os.urandom(2).hex(), "at": at, "what": " ".join(what), "why": why,
         "added": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
         "agent": dict(zip(("via", "pane"), whoami()), repo=git_repo(os.getcwd()), machine=HOST)}
    os.makedirs(DIR, exist_ok=True)
    with open(os.path.join(DIR, e["id"] + ".json"), "w", encoding="utf-8") as fh:
        json.dump(e, fh, ensure_ascii=False, indent=1)
    print(f"errand {e['id']}: at {at}: {e['what']}")


def close(eid, note, tell):
    ms, items, _ = gather()
    hit = [e for e in items if e["id"] == eid]
    if not hit:
        sys.exit(f"no open errand {eid} (errands lists them)")
    close_one(hit[0], ms, note, tell)


def close_one(e, ms, note, tell):
    eid, m = e["id"], e["_m"]
    rel = f".local/state/errands/{eid}.json"
    if m:
        subprocess.run(SSH + [ms[m][1], "rm -f " + shlex.quote(rel)], capture_output=True, timeout=15, stdin=subprocess.DEVNULL)
    else:
        os.remove(os.path.join(DIR, eid + ".json"))
    pane = e["agent"].get("pane")
    if tell and pane:
        try:
            submit(m, pane, via=e["agent"].get("via") or "herdr", ms=ms, text=f"[errands] Ben did errand {eid} at {e['at']}: {e['what']}" + (f" -- {note}" if note else ""))
            print(f"done {eid}; told the {e['agent']['repo']} agent on {e['agent']['machine']}")
        except Exception as x:  # the pane is gone, or herdr is down: the errand is closed anyway
            print(f"done {eid}; could not tell its agent ({x})")
    else:
        print(f"{'done' if tell else 'dropped'} {eid}")


def main(a):
    if not a or a == ["--here"]:
        return show(here=bool(a))
    if a == ["go"]:
        return go()
    if a[0] == "add":
        return add(a[1:])
    if a[0] in ("done", "drop") and len(a) >= 2:
        return close(a[1], " ".join(a[2:]), a[0] == "done")
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
