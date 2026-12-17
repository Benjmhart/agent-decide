"""ident: who a process is, from its ancestry, never from what it says. One file, no side effects on import, so other
tools can import it (`from ident import whoami`).

  whoami(pid) -> {"kind": "pane", "pane", "via", "repo", "machine"} | None

Walks the process's ancestors to the one the multiplexer started for its pane (a child of the herdr server or the tmux
server) and reads the pane id from that process's starting environment (/proc/PID/environ: what herdr or tmux gave
it, which a later `export` or `HERDR_PANE_ID=x cmd` doesn't change). repo is the basename of that pane process's
folder's git toplevel. None: no pane in the ancestry (not run from an agent's pane, a PID namespace that hides it,
or no /proc).

Provenance, not enforcement: every agent runs as the same user, and a process that wants to can still fake it
(ptrace, a pane process of its own). It stops an agent from claiming another's pane by mistake or by a plain
environment variable. A bench (a sandboxed agent) is not found here: decide-broker knows it by the socket it
connected on.
"""
import os, socket, subprocess

HOST = socket.gethostname().split(".")[0]
SERVERS = {"herdr": "HERDR_PANE_ID", "tmux": "TMUX_PANE"}   # the process whose children are panes: the pane's id


def _ppid(pid):
    with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
        return int(f.read().rsplit(")", 1)[1].split()[1])   # comm may hold spaces and ")"


def _name(pid):
    """The program's name: its executable's basename, else its comm."""
    try:
        return os.path.basename(os.readlink(f"/proc/{pid}/exe")).split(" ")[0]
    except OSError:
        with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as f:
            return f.read().strip()


def _env(pid):
    with open(f"/proc/{pid}/environ", "rb") as f:
        return dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)


def _repo(cwd):
    try:
        r = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=5)
        top = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        top = ""
    return os.path.basename(top or cwd)


def whoami(pid=None):
    """The pane PID runs in (default: this process), from its ancestry; None when there is none."""
    pid = pid or os.getpid()
    try:
        for _ in range(64):   # a loop in /proc can't happen, but a bound costs nothing
            ppid = _ppid(pid)
            if ppid <= 1:
                return None
            via = next((v for v in SERVERS if _name(ppid).startswith(v)), None)
            if via:
                pane = _env(pid).get(SERVERS[via].encode(), b"").decode(errors="replace")
                if not pane:
                    return None
                return {"kind": "pane", "pane": pane, "via": via, "repo": _repo(os.readlink(f"/proc/{pid}/cwd")),
                        "machine": HOST}
            pid = ppid
    except (OSError, ValueError, IndexError):
        pass
    return None


if __name__ == "__main__":
    import json, sys
    print(json.dumps(whoami(int(sys.argv[1]) if len(sys.argv) > 1 else os.getppid())))
