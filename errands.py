#!/usr/bin/env python3
"""errands: what you have to do yourself, at a particular machine, on every machine herdr reaches (decide's sibling:
decide is for your decisions, errands for your hands).

  errands                     every open errand, grouped by the machine you must be at, and scripts waiting for you
  errands --here              only the ones at this machine
  errands add --at HOST [--why TEXT] WHAT    an agent: you must do WHAT at HOST (or said you will when you are there)
  errands done ID [NOTE]      done: removes it and tells the agent that filed it (a prompt), NOTE included
  errands drop ID [REASON]    no longer needed: removes it without telling anyone

One JSON file per errand in ~/.local/state/errands/ on the filing agent's machine. Scripts waiting for you: each
*.sh in $ERRANDS_SCRIPTS (default $OPS) with a `# NEEDS-BEN: why` line and no .log beside it yet (the script writes
its .log when it runs). Standard library; shares decide.py's machine list and prompt.
"""
import json, os, shlex, subprocess, sys, time
from decide import HOST, STATE_ROOT, machines, submit, git_repo, whoami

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


def show(here=False):
    ms, items, off = gather()
    if here:
        items = [e for e in items if e["at"] == HOST]
    if not items:
        print("no errands" + (" here" if here else ""))
    for at in sorted({e["at"] for e in items}, key=lambda a: (a != HOST, a)):
        print(f"\n== at {at}" + ("  (you are here)" if at == HOST else ""))
        for e in sorted((e for e in items if e["at"] == at), key=lambda e: e.get("added", "")):
            a = e["agent"]
            who = a["repo"] if a["repo"] == "script" else f"{a['repo']} agent on {a['machine']}"
            print(f"  {e['id'] or '    '}  {e['what']}  ({who}{', ' + e['added'][:10] if e.get('added') else ''})")
            if e.get("why"):
                print(f"        {e['why']}")
    if off:
        print(f"\nnot checked (unreachable): {' '.join(off)}")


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
    e = hit[0]; m = e["_m"]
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
    if a[0] == "add":
        return add(a[1:])
    if a[0] in ("done", "drop") and len(a) >= 2:
        return close(a[1], " ".join(a[2:]), a[0] == "done")
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
