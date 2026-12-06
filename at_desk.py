#!/usr/bin/env python3
"""at-desk: which machine the human is at: the one whose keyboard or mouse was used last.

  at-desk          that machine's name; "away" (exit 1) when none was used in the last 10 minutes, "unknown" (exit 2)
                   when none can tell. For scripts: `h=$(at-desk) && sudo-from "$h"`.
  at-desk --all    each machine and how long since its last input ("?" when it can't tell)

Asks every machine decide knows (~/.config/decide/machines, else the connectors') at once: `xprintidle` here and over
ssh (X only: Wayland, Windows and a phone read as can't tell). A remote desktop you drive (peek, Moonlight) counts as
input on the machine it shows. Answers are kept 20 s. Standard library only.
"""
import contextlib, json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from decide import HOST, SSH, STATE_ROOT, machines

AWAY_MS = 600000   # desk-presence's "away" too
KEEP = 20
CACHE = os.path.join(STATE_ROOT, "at-desk.json")
IDLE = 'DISPLAY="${DISPLAY:-:0}" xprintidle'


def idle_ms(m, ms):
    """Milliseconds since machine m's keyboard or mouse was last used, or None when it can't tell."""
    cmd = ["sh", "-c", IDLE] if not m else SSH + [ms[m][1], IDLE]
    with contextlib.suppress(OSError, subprocess.TimeoutExpired, ValueError):
        return int(subprocess.run(cmd, capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL).stdout)
    return None


def idle_all(ms=None, keep=KEEP):
    """{machine name: idle ms or None} for every machine, at most `keep` seconds old (the cache is aged forward)."""
    with contextlib.suppress(OSError, ValueError, KeyError):
        c = json.load(open(CACHE, encoding="utf-8"))
        age = time.time() - c["t"]
        if 0 <= age < keep and c.get("host") == HOST:
            return {k: None if v is None else v + int(age * 1000) for k, v in c["idle"].items()}
    ms = ms or machines()
    with ThreadPoolExecutor(len(ms)) as ex:
        idle = dict(zip((ms[m][0] for m in ms), ex.map(lambda m: idle_ms(m, ms), ms)))
    with contextlib.suppress(OSError):
        os.makedirs(STATE_ROOT, exist_ok=True)
        with open(CACHE + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"t": time.time(), "host": HOST, "idle": idle}, fh)
        os.replace(CACHE + ".tmp", CACHE)
    return idle


def freshest(idle):
    """The machine name with the freshest input, or None when none can tell."""
    known = {k: v for k, v in idle.items() if v is not None}
    return min(known, key=known.get) if known else None


def ago(ms):
    s = ms // 1000
    return f"{s}s" if s < 60 else f"{s // 60}m" if s < 3600 else f"{s // 3600}h{s % 3600 // 60:02d}m"


def main(a):
    if a not in ([], ["--all"]):
        sys.exit(__doc__)
    idle = idle_all()
    if a:
        for k, v in sorted(idle.items(), key=lambda kv: (kv[1] is None, kv[1] or 0)):
            print(f"{k:<16} {'?' if v is None else ago(v)}")
        return 0
    h = freshest(idle)
    if h is None:
        print("unknown"); return 2
    if idle[h] > AWAY_MS:
        print("away"); return 1
    print(h); return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
