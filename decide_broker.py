#!/usr/bin/env python3
"""decide-broker: sandboxed agents (benches) ask the user through decide and file errands, and can do nothing else.

  decide-broker          serve every bench in ~/.config/decide/benches (one name per line, [a-z0-9-], # comments):
                         one unix socket each, $XDG_RUNTIME_DIR/bench/NAME/decide.sock (folder 0700, socket 0600).
                         Run it as a user service; it reads the list at start (restart it after a change).

Who is asking is the socket the connection came in on, set here: the request never names its sender, so a bench
given only its own socket can't speak as another bench or as an agent. The broker writes question and errand files
and reads answers; it never runs anything, opens a page, or reads a path a bench names.

The protocol: one JSON object per line, one JSON reply per line ({"ok": true, ...} or {"ok": false, "error": WHY}).
  {"op": "ask", "head": Q, "body": CONTEXT, "items": [OPTION, ...], "multi": false}
        a question for the user (items: 0 or 2-8 options; none: they type the answer) -> {"id": "q-..."}
  {"op": "errand_add", "title": T, "why": W, "steps": [STEP, ...], "run": SCRIPT, "done_if": D}
        something only the user can do (run, done_if optional). SCRIPT is a name in the bench's own repo: the card
        shows it as `bench NAME run SCRIPT` -> {"id": "e-..."}
  {"op": "done", "id": ID}         withdraw your own question or errand
  {"op": "list"}                   your own open questions and errands, and the ids with answers waiting
  {"op": "wait", "id": ID, "timeout": S}   up to S (<= 3600) seconds for the answers to ID -> {"answers": [TEXT, ...]}
        ([] when none came). A question gets one answer; an errand gets the user's notes and its outcome.
Refused: a request over 16 KiB, an unknown op or key, a wrong type, text with a URL or a path (/x, ~/x, ./x), more
than 10 requests a minute or 5 open questions and errands per bench, more than 8 connections at once per bench.
Control and format characters are removed from text. The user sees bench text as plain text, marked "bench:NAME
(sandboxed, untrusted)". Answers reach the bench only through `wait`, never typed into its terminal (the bench
connector, decide-connector-bench, queues them). Standard library only.
"""
import collections, contextlib, glob, json, os, re, select, socket, socketserver, sys, threading, time, unicodedata

HOST = socket.gethostname().split(".")[0]
STATE = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "decide", "benches")
RUN = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "bench")
DECIDE_DIR, ERRANDS_DIR, ANSWERS = (os.path.join(STATE, x) for x in ("decide", "errands", "bench"))
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}$")
SCRIPT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*(/[A-Za-z0-9_][A-Za-z0-9._-]*)*$")   # no "..", no leading / or -
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://|\b(javascript|data|file|mailto):|\bwww\.|\b(\d{1,3}\.){3}\d{1,3}\b"
                 r"|\b[\w-]+(\.[\w-]+)*\.(com|org|net|io|dev|app|ai|co|xyz|me|info|gg|ly)\b", re.I)
PATH = re.compile(r"(^|[\s\"'`(\[{=,:;])(~[\w-]*|\.{1,2})?/(?=[\w.~-])")
CAP, PER_MINUTE, OPEN, CONNS, WAIT_MAX = 16384, 10, 5, 8, 3600
OPS = {"ask": ({"head"}, {"body", "items", "multi"}), "errand_add": ({"title", "why", "steps"}, {"run", "done_if"}),
       "done": ({"id"}, set()), "list": (set(), set()), "wait": ({"id"}, {"timeout"})}


class Refused(Exception):
    pass


def label(name):
    return f"bench:{name} (sandboxed, untrusted)"


def text(req, key, cap, need=True):
    """req[key] as plain text: control and format characters (escapes, bidi overrides) removed; no URL, no path."""
    v = req.get(key, "")
    if not isinstance(v, str):
        raise Refused(f"{key}: a string")
    v = "".join(c for c in v if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs")).strip()
    if need and not v:
        raise Refused(f"{key}: empty")
    if len(v) > cap:
        raise Refused(f"{key}: at most {cap} characters")
    if URL.search(v):
        raise Refused(f"{key}: no URLs or addresses (the user opens nothing a bench names)")
    if PATH.search(v):
        raise Refused(f"{key}: no paths (/x, ~/x, ./x): say what it is in words")
    return v


def strings(req, key, most, cap):
    v = req.get(key, [])
    if not isinstance(v, list) or len(v) > most:
        raise Refused(f"{key}: a list of at most {most}")
    return [text({key: x}, key, cap) for x in v]


def write(path, d):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def load(path):
    with contextlib.suppress(OSError, ValueError):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return None


class Bench:
    """One bench's requests: everything it can do, as itself."""

    def __init__(self, name):
        self.name, self.lock, self.times, self.conns = name, threading.Lock(), collections.deque(), 0

    def pane(self, oid):
        return f"bench:{self.name}:{oid}"

    def questions(self):
        return {f"q-{d['id']}": d for f in glob.glob(os.path.join(DECIDE_DIR, f"bench_{self.name}_q-*.json"))
                if (d := load(f)) and d.get("agent", {}).get("bench") == self.name}

    def errands(self):
        return {f"e-{e['id']}": e for f in glob.glob(os.path.join(ERRANDS_DIR, "*.json"))
                if (e := load(f)) and e.get("agent", {}).get("bench") == self.name}

    def answers_file(self, oid):
        return os.path.join(ANSWERS, self.name, oid + ".json")

    def handle(self, line, gone=lambda: False):
        """One request line -> the reply (a dict). gone(): whether the asker has hung up (wait asks)."""
        try:
            if len(line) > CAP:
                raise Refused(f"a request is at most {CAP} bytes")
            try:
                req = json.loads(line)
            except (ValueError, RecursionError):
                raise Refused("not JSON") from None
            if not isinstance(req, dict) or not isinstance(req.get("op"), str) or req["op"] not in OPS:
                raise Refused(f"op: one of {', '.join(OPS)}")
            need, may = OPS[req["op"]]
            keys = set(req) - {"op"}
            if need - keys or keys - need - may:
                raise Refused(f"{req['op']} takes {', '.join(sorted(need)) or 'nothing'}"
                              + (f" (and optionally {', '.join(sorted(may))})" if may else "")
                              + f"; got {', '.join(sorted(keys)) or 'nothing'}")
            with self.lock:
                now = time.time()
                while self.times and now - self.times[0] > 60:
                    self.times.popleft()
                if len(self.times) >= PER_MINUTE:
                    raise Refused(f"at most {PER_MINUTE} requests a minute")
                self.times.append(now)
            return dict(self.op_wait(req, gone) if req["op"] == "wait" else getattr(self, "op_" + req["op"])(req), ok=True)
        except Refused as e:
            return {"ok": False, "error": str(e)}
        except OSError as e:   # a full disk, a file gone meanwhile: say so, or the bench waits for an answer never asked
            return {"ok": False, "error": f"the broker could not do it ({e.strerror or type(e).__name__})"}

    def room(self):
        if len(self.questions()) + len(self.errands()) >= OPEN:
            raise Refused(f"at most {OPEN} open questions and errands: withdraw one (done) or wait for answers")

    def op_ask(self, req):
        head, body = text(req, "head", 300), text(req, "body", 4000, need=False)
        items = strings(req, "items", 8, 200)
        if len(items) == 1:
            raise Refused("items: none (they type the answer) or 2-8")
        if not isinstance(req.get("multi", False), bool):
            raise Refused("multi: true or false")
        with self.lock:
            self.room()
            qid = os.urandom(4).hex()
            q = {"header": f"bench {self.name}", "question": head,
                 "no_recommendation": "a sandboxed bench asks: its text is untrusted, weigh it as such"}
            if items:
                q.update(options=[{"label": x, "description": ""} for x in items], multiSelect=req.get("multi", False))
            else:
                q["answer"] = "short"
            write(os.path.join(DECIDE_DIR, f"bench_{self.name}_q-{qid}.json"), {
                "task": {"id": f"bench:{self.name}", "title": head}, "context": body, "questions": [q],
                "source": "bench", "id": qid, "asked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "agent": {"repo": label(self.name), "machine": HOST, "pane": self.pane(f"q-{qid}"), "via": "bench",
                          "bench": self.name}})
        return {"id": f"q-{qid}"}

    def op_errand_add(self, req):
        title, why = text(req, "title", 300), text(req, "why", 1000)
        steps, done_if = strings(req, "steps", 20, 500), text(req, "done_if", 500, need=False)
        run = req.get("run")
        if run is not None and not (isinstance(run, str) and len(run) <= 100 and SCRIPT.fullmatch(run) and ".." not in run):
            raise Refused("run: a script's name in the bench's repo (letters, digits, . _ - and /; no .., no leading /)")
        if run:
            steps.append(f"Run `bench {self.name} run {run}`")
        with self.lock:
            self.room()
            while os.path.exists(os.path.join(ERRANDS_DIR, (eid := os.urandom(2).hex()) + ".json")):
                pass
            e = {"id": eid, "at": HOST, "what": title + (": " if steps else "") + " ".join(
                     f"{i}. {s}" for i, s in enumerate(steps, 1)), "why": why,
                 "added": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                 "agent": {"repo": label(self.name), "machine": HOST, "pane": self.pane(f"e-{eid}"), "via": "bench",
                           "bench": self.name}}
            if done_if:
                e["done_if"] = done_if
            if run:
                e["copy"] = [f"bench {self.name} run {run}"]
            write(os.path.join(ERRANDS_DIR, eid + ".json"), e)
        return {"id": f"e-{eid}"}

    def own(self, req):
        oid = req["id"]
        if not isinstance(oid, str) or not re.fullmatch(r"[qe]-[0-9a-f]{4,8}", oid):
            raise Refused("id: one this broker gave you (q-... or e-...)")
        return oid

    def op_done(self, req):
        oid = self.own(req)
        with self.lock:
            mine = (self.questions() if oid[0] == "q" else self.errands()).get(oid)
            if not mine:
                raise Refused(f"no open {oid} of yours")
            os.remove(os.path.join(DECIDE_DIR, f"bench_{self.name}_{oid}.json") if oid[0] == "q"
                      else os.path.join(ERRANDS_DIR, oid[2:] + ".json"))
        return {}

    def op_list(self, req):
        return {"open": [{"id": k, "kind": "question", "head": d["task"]["title"]} for k, d in self.questions().items()]
                + [{"id": k, "kind": "errand", "head": e["what"]} for k, e in self.errands().items()],
                "answered": sorted(os.path.basename(f)[:-5] for f in glob.glob(os.path.join(ANSWERS, self.name, "*.json")))}

    def op_wait(self, req, gone):
        oid, t = self.own(req), req.get("timeout", 600)
        if not isinstance(t, (int, float)) or isinstance(t, bool) or not 0 <= t <= WAIT_MAX:
            raise Refused(f"timeout: 0 to {WAIT_MAX} seconds")
        end, f = time.time() + t, self.answers_file(oid)
        while True:
            if gone():   # the bench gave up on this wait: the answer stays for its next one
                raise Refused("hung up")
            with self.lock:   # claimed by a rename first: the connector (another process) may be adding an answer
                with contextlib.suppress(FileNotFoundError):
                    os.replace(f, f + ".got")
                got = load(f + ".got")
                if got is not None:
                    os.remove(f + ".got")
                    return {"answers": got}
            if time.time() >= end:
                return {"answers": []}
            time.sleep(0.5)


class Handler(socketserver.StreamRequestHandler):
    timeout = WAIT_MAX + 120   # an idle connection is closed

    def handle(self):
        b = self.server.bench
        with b.lock:
            b.conns += 1
            full = b.conns > CONNS
        try:
            if full:
                return self.reply({"ok": False, "error": f"at most {CONNS} connections at once"})
            while line := self.rfile.readline(CAP + 1):
                if len(line) > CAP:   # the rest of it is never read: the connection closes
                    return self.reply({"ok": False, "error": f"a request is at most {CAP} bytes"})
                if line.strip():
                    self.reply(b.handle(line, self.gone))
        except (OSError, socket.timeout):
            pass
        finally:
            with b.lock:
                b.conns -= 1

    def gone(self):
        """The other end is closed (one that only stopped sending still reads)."""
        p = select.poll()
        p.register(self.connection, 0)   # POLLHUP and POLLERR come unasked
        return bool(p.poll(0))

    def reply(self, d):
        self.wfile.write(json.dumps(d, ensure_ascii=False).encode() + b"\n")


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def serve(name):
    """A bench's socket, listening (the server; serve_forever it)."""
    d = os.path.join(RUN, name)
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(RUN, 0o700)
    os.chmod(d, 0o700)
    sock = os.path.join(d, "decide.sock")
    with contextlib.suppress(FileNotFoundError):
        os.remove(sock)
    s = Server(sock, Handler)
    os.chmod(sock, 0o600)
    s.bench = Bench(name)
    return s


def benches():
    out = []
    with contextlib.suppress(OSError):
        for ln in open(CONFIG, encoding="utf-8"):
            n = ln.split("#")[0].strip()
            if n and NAME.match(n):
                out.append(n)
            elif n:
                print(f"decide-broker: {n!r} is no bench name ([a-z0-9-], 32 at most): skipped", file=sys.stderr)
    return out


def main():
    names = benches()
    if not names:
        sys.exit(f"decide-broker: no benches in {CONFIG} (one name per line)")
    for n in names:
        threading.Thread(target=serve(n).serve_forever, daemon=True).start()
        print(f"decide-broker: bench {n} on {os.path.join(RUN, n, 'decide.sock')}", flush=True)
    with contextlib.suppress(KeyboardInterrupt):
        threading.Event().wait()


if __name__ == "__main__":
    main()
