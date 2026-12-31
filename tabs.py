#!/usr/bin/env python3
"""tabs: which browser tab an agent needs you on, and which tabs belong to which agent (decide's and errands' sibling).

  tabs [list]                      every tab of every browser: its number, title, URL, owner, task, idle time, 👉
  tabs mine                        only this agent's tabs
  tabs check [NAME]                the browser answers and its sentinel tab is open (exit 1 and why, otherwise)
  tabs use [--browser NAME] --task ID [--for TEXT] URL
                                   an agent: its tab for this work task and purpose (else the task's tab at URL),
                                   untouched; or a new one at URL. Prints the tab id. The way to get a tab.
  tabs open [--browser NAME] [--task ID] [--for TEXT] URL   open a tab and claim it; prints its id
  tabs claim TAB [--browser NAME] [--task ID] [--for TEXT]  an agent: an open tab is yours (TAB may be part of its URL)
  tabs look TAB REASON [--why TEXT]
                                   an agent: point the human at it (👉 here, and an errand at this machine).
                                   REASON: the smallest thing only they can do there (sign in, solve the CAPTCHA,
                                   Submit); --why: why the task exists, else the tab's --task and --for
  tabs wait TAB [--until JS] [--minutes N]
                                   an agent, after `tabs look`: block until the human is through (run it in the
                                   background): the page leaves the one it was on for one that is no sign-in, 2FA or
                                   challenge page, or JS (run in the tab) is truthy. Then the look's errand closes by
                                   itself, the 👉 goes, and it prints where the tab is. Exit 1 after N minutes (30) with
                                   the errand still open, 2 when the tab is closed; 0 also when the human closes the
                                   errand by hand.
  tabs front TAB                   bring it to the front of its browser
  tabs keep TAB                    still needed: idle time starts again, a sweep's question is answered
  tabs close TAB                   close it.   tabs release TAB: forget its owner; the tab stays, yours now
  tabs close --task ID             close all of this agent's tabs for that task (the task is done)
  tabs hook                        Claude Code PreToolUse hook on browser tools (the plugin's): once per session, an
                                   agent that owns no tab is told to claim one with `tabs use`. Never blocks.
  tabs open-link JSON              {"link", "owner", "task"}: open an errand's or decision's link here (another
                                   machine's decide or errands sends it: the human's keyboard was used here last;
                                   $TABS_OPEN_ON=MACHINE picks the machine instead)
  tabs sweep [--dry-run] [--days N]   ask about owned tabs idle N days (default 3) or whose agent is gone; close
                                   those still untouched 24 h after. Run it hourly (cron, a systemd timer).

TAB is a number from `tabs` (this run's list) or the tab's id (its first 4+ characters). Browsers come from
~/.config/decide/browsers, one "name port [sentinel title]" per line: Chromium-family browsers started with
--remote-debugging-port=PORT on this machine, reached on 127.0.0.1 over the DevTools HTTP endpoints. The sentinel is
the title (or its start) of a tab the browser's own start script opens to mark which profile it is: without that tab
the browser was started some other way, and nothing opens, claims, closes or activates a tab in it. Owners are kept
in ~/.local/state/tabs/owners.json. Standard library only.
"""
import base64, contextlib, glob, html, json, os, re, shlex, socket, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
import at_desk
try:
    import fcntl
except ImportError:  # Windows: no lock; two agents writing at once may lose one's change
    fcntl = None
from decide import HOST, SSH, STATE_ROOT, connect, git_repo, machines, submit, whoami
import errands

BROWSERS_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "decide", "browsers")
DIR = os.path.join(STATE_ROOT, "tabs")
FILE = os.path.join(DIR, "owners.json")
DAY = 86400
ASK = ("[tabs] Your tab '{title}' ({url}) in {browser} has been idle {days} days: `tabs keep {id}` to keep it, "
       "`tabs close {id}` to close it now; otherwise it closes in 24 h.")
HOWTO = ('tabs front N brings one to the front. An agent: tabs check, tabs use --task ID [--for TEXT] URL, '
         'tabs look N "why", tabs keep|close|release N, tabs close --task ID.')


def browsers():
    """[(name, port, sentinel or None)] from the browsers file, in its order."""
    try:
        out = [(f[0], int(f[1]), " ".join(f[2:]) or None) for ln in open(BROWSERS_FILE, encoding="utf-8")
               if len(f := ln.split("#")[0].split()) >= 2 and f[1].isdigit()]
    except OSError:
        out = []
    if not out:
        sys.exit(f"tabs: no browsers. Write {BROWSERS_FILE}: one \"name port\" per line, e.g. \"work 9222\", for a "
                 "Chromium started with --remote-debugging-port=9222 on this machine.")
    return out


def cdp(port, path, method="GET"):
    """One DevTools HTTP request on 127.0.0.1:port; the body as text."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.read().decode("utf-8", "replace")


def pages(port):
    """The browser's tabs (pages, not workers or extensions), or None when it can't be reached."""
    try:
        ts = [t for t in json.loads(cdp(port, "/json/list")) if t.get("type") == "page"]
    except (OSError, ValueError):
        return None
    for t in ts:  # some sites escape their <title> twice: the tab shows "&amp;"
        t["title"] = html.unescape(t.get("title", ""))
    return ts


def is_sentinel(p, sent):
    return bool(sent) and " ".join(p["title"].split()).startswith(sent)


def problem(b, port, sent, ps):
    """Why an agent must not use this browser now, or None: it doesn't answer, or its sentinel tab is missing."""
    if ps is None:
        return f"{b} (port {port}) does not answer"
    if sent and not any(is_sentinel(p, sent) for p in ps):
        return (f"{b} (port {port}) has no tab titled '{sent}': it was started some other way. Check it, don't "
                "guess, and don't open the sentinel yourself.")
    return None


def guard(b, bs, live):
    """Exit when the browser may not be used (see problem)."""
    if b not in bs:
        sys.exit(f"tabs: no browser {b} in {BROWSERS_FILE}")
    if why := problem(b, bs[b][0], bs[b][1], live[b]):
        sys.exit("tabs: " + why)


def sync(st, live, now):
    """Line the owner store up with the tabs open now. A browser restart gives its tabs new ids: an owned tab whose id
    is gone takes an unowned tab with the same URL, else it was closed and is forgotten. A new URL or title counts as
    use (touched). Browsers that can't be reached are left alone."""
    for b, ps in live.items():
        if ps is None:
            continue
        ids = {p["id"]: p for p in ps}
        mine = [e for e in st if e["browser"] == b]
        taken = {e["id"] for e in mine if e["id"] in ids}
        for e in mine:
            p = ids.get(e["id"]) or next((p for p in ps if p["url"] == e["url"] and p["id"] not in taken), None)
            if not p:
                st.remove(e)
                continue
            e["id"] = p["id"]
            taken.add(p["id"])
            if (p["url"], p["title"]) != (e["url"], e["title"]):
                e.update(url=p["url"], title=p["title"], touched=now)


@contextlib.contextmanager
def state(save=True):
    """Lock the owner store, read it, sync it with the browsers, hand it over, write it back (atomically)."""
    os.makedirs(DIR, exist_ok=True)
    with open(os.path.join(DIR, ".lock"), "w") as lk:
        if fcntl:
            fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            st = json.load(open(FILE, encoding="utf-8"))
        except (OSError, ValueError):
            st = []
        bs = {b: (p, s) for b, p, s in browsers()}
        live = {b: pages(p) for b, (p, s) in bs.items()}
        # a browser without its sentinel shows some other profile's tabs (or none yet): ours are not closed, only unseen
        sync(st, {b: ps for b, ps in live.items() if not problem(b, *bs[b], ps)}, time.time())
        yield bs, live, st
        if save:
            with open(FILE + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(st, fh, ensure_ascii=False, indent=1)
            os.replace(FILE + ".tmp", FILE)


def rows(live):
    """(browser, page) in list order: the browsers file's order, then the browser's own; numbered from 1."""
    return [(b, p) for b, ps in live.items() for p in ps or []]


def find(arg, live, browser=None, url_ok=False):
    """The (browser, page) TAB names: a list number, an id prefix, or (url_ok) part of its URL. Exits when none or
    several match."""
    rs = rows(live)
    if arg.isdigit() and len(arg) < 4:
        if not 1 <= int(arg) <= len(rs):
            sys.exit(f"tabs: no tab {arg} (`tabs` numbers them)")
        return rs[int(arg) - 1]
    rs = [r for r in rs if not browser or r[0] == browser]
    hit = [r for r in rs if r[1]["id"].lower().startswith(arg.lower())] if len(arg) >= 4 else []
    if not hit and url_ok:
        hit = [r for r in rs if arg in r[1]["url"]]
    if len(hit) != 1:
        sys.exit(f"tabs: {'no tab matches' if not hit else 'several tabs match'} {arg!r}" +
                 "".join(f"\n  {b} {p['id'][:8]} {p['url']}" for b, p in hit))
    return hit[0]


def entry(st, b, p):
    return next((e for e in st if e["browser"] == b and e["id"] == p["id"]), None)


def owned(st, b, p):
    e = entry(st, b, p)
    if not e:
        sys.exit(f"tabs: '{p['title']}' has no agent owner; `tabs claim {p['id'][:8]}` it first")
    return e


def me():
    """This agent as an owner."""
    via, pane = whoami()
    return {"via": via, "pane": pane, "repo": git_repo(os.getcwd()), "machine": HOST}


def mine(e, i):
    """Whether entry e belongs to owner i (pane, machine and repo: a session without a pane is its repo)."""
    return all(e["owner"].get(k) == i[k] for k in ("pane", "machine", "repo"))


def claim(st, b, p, owner, task=None, purpose=None):
    """Make the tab this agent's (again), for a work task when given. One task may own several tabs."""
    e = entry(st, b, p)
    if not e:
        e = {"browser": b, "id": p["id"], "opened": time.time(), "look": None}
        st.append(e)
    e.update(url=p["url"], title=p["title"], touched=time.time(), asked_at=None, owner=owner)
    if task:
        e.update(task=task, purpose=purpose)
    return e


def new_tab(b, bs, live, st, url, owner, task=None, purpose=None):
    """Open url in browser b (its sentinel checked) and claim it; its id."""
    guard(b, bs, live)
    q = "/json/new?" + urllib.parse.quote(url, safe="")
    try:
        p = json.loads(cdp(bs[b][0], q, "PUT"))
    except urllib.error.HTTPError:   # older Chrome: GET only
        p = json.loads(cdp(bs[b][0], q))
    claim(st, b, dict(p, title=p.get("title", ""), url=p.get("url") or url), owner, task, purpose)
    return p["id"]


def shut(port, tid):
    """Close a tab; False when the browser didn't answer (the tab may still be open). An HTTP error: gone already."""
    try:
        cdp(port, "/json/close/" + tid)
    except urllib.error.HTTPError:
        pass
    except OSError:
        return False
    return True


def point_js():
    """point-here's point.js: $POINT_HERE_JS, else the newest installed Claude Code plugin's copy; None when absent."""
    if os.environ.get("POINT_HERE_JS"):
        return os.environ["POINT_HERE_JS"] if os.path.exists(os.environ["POINT_HERE_JS"]) else None
    base = os.path.expanduser("~/.claude/plugins")
    vers = lambda f: [int(x) for x in re.findall(r"\d+", f.split(os.sep)[-4])]
    hits = sorted(glob.glob(os.path.join(base, "cache", "point-here", "point-here", "*", "skills", "point-here",
                                         "point.js")), key=vers)
    if not hits:
        hits = glob.glob(os.path.join(base, "marketplaces", "point-here", "skills", "point-here", "point.js"))
    return hits[-1] if hits else None


def ws_eval(port, tid, expr, timeout=10):
    """Runtime.evaluate in one tab over its DevTools websocket; the value. A minimal client (standard library only):
    one masked text frame out, unfragmented text frames in, which is what Chromium sends."""
    s = socket.create_connection(("127.0.0.1", port), timeout)
    try:
        s.sendall((f"GET /devtools/page/{tid} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
                   f"Connection: Upgrade\r\nSec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\n"
                   "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        f = s.makefile("rb")
        if b" 101 " not in f.readline():
            raise OSError("the tab refused a DevTools connection")
        while f.readline() not in (b"\r\n", b""):
            pass
        msg = json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {
            "expression": expr, "returnByValue": True, "awaitPromise": True}}).encode()
        n = len(msg)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0xfe]) + n.to_bytes(2, "big") if n < 65536
                                else bytes([0xff]) + n.to_bytes(8, "big"))
        mask = os.urandom(4)
        s.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(msg)))
        while True:
            h = f.read(2)
            if len(h) < 2:
                raise OSError("the tab closed the connection")
            n = h[1] & 0x7f
            n = int.from_bytes(f.read(2 if n == 126 else 8), "big") if n >= 126 else n
            data = f.read(n)
            if h[0] & 0x0f == 1 and (m := json.loads(data)).get("id") == 1:
                r = m.get("result") or {}
                if r.get("exceptionDetails") or m.get("error"):
                    raise ValueError(str(r.get("exceptionDetails") or m.get("error"))[:200])
                return (r.get("result") or {}).get("value")
    finally:
        s.close()


def link_from(url, browser=None, points=(), js=None):
    """A link from the command line: --point "TEXT|LABEL", "css:SELECTOR|LABEL" (the label is optional); --js CODE."""
    pts = []
    for x in points:
        what, _, label = x.partition("|")
        pts.append(dict({"sel": what[4:]} if what.startswith("css:") else {"text": what}, **({"label": label} if label else {})))
    return dict({"url": url}, **({"browser": browser} if browser else {}), **({"point": pts} if pts else {}),
                **({"js": js} if js else {}))


def link_valid(link):
    """Why a link (an errand's or a decision's) is not usable, or None."""
    if not isinstance(link, dict) or not re.match(r"https?://", str(link.get("url") or "")):
        return 'link needs "url", an http(s) address'
    if "browser" in link and not (isinstance(link["browser"], str) and link["browser"].strip()):
        return 'link "browser" is a name from the browsers file'
    pts = link.get("point", [])
    if not (isinstance(pts, list) and all(isinstance(t, dict) and bool(t.get("text")) != bool(t.get("sel")) and
                                          isinstance(t.get("label", ""), str) for t in pts)):
        return 'link "point" is a list of {"text": ...} or {"sel": ...}, each with an optional "label"'
    if "js" in link and not (isinstance(link["js"], str) and link["js"].strip()):
        return 'link "js" is JavaScript run in the page when it opens'
    return None


# A link's "js" runs with this in scope, so the form is filled when the person opens the link. fill(FIELD, VALUE): FIELD is "css:SELECTOR", or a label's text, a placeholder, aria-label or name; waited for
# up to 10 s; VALUE set as typing would (input and change fire, so React and friends see it), a checkbox or radio
# ticked to match a boolean. The code's return value is reported.
FILL = r"""
const fill = async (field, value, wait = 10000) => {
  const q = v => CSS.escape(v), t = field.toLowerCase();
  const find = () => {
    if (field.startsWith("css:")) return document.querySelector(field.slice(4));
    for (const l of document.querySelectorAll("label"))
      if (l.textContent.trim().toLowerCase().includes(t)) { const c = l.control || l.querySelector("input,select,textarea"); if (c) return c; }
    return document.querySelector(`[placeholder="${q(field)}"],[aria-label="${q(field)}"],[name="${q(field)}"]`);
  };
  let el; const end = Date.now() + wait;
  while (!(el = find())) {
    if (Date.now() > end) throw new Error("fill: no field " + field);
    await new Promise(r => setTimeout(r, 250));
  }
  if (el.type === "checkbox" || el.type === "radio") { if (el.checked !== !!value) el.click(); return el; }
  const set = (el) => {
    const proto = el instanceof HTMLSelectElement ? HTMLSelectElement : el instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(proto.prototype, "value").set.call(el, value);
    for (const e of ["input", "change"]) el.dispatchEvent(new Event(e, {bubbles: true}));
  };
  set(el);
  // a page that redraws its form after load (GitHub's comment box) loses the
  // value: for 6 s, put it back, until the human types or pastes anything
  let human = false; const mark = (e) => { if (e.isTrusted) human = true; };
  for (const ev of ["keydown", "paste"]) document.addEventListener(ev, mark, true);
  const until = Date.now() + 6000, again = () => {
    if (human || Date.now() > until) return ["keydown", "paste"].forEach((ev) => document.removeEventListener(ev, mark, true));
    const e2 = find(); if (e2 && e2.value !== String(value)) set(e2);
    setTimeout(again, 300);
  };
  setTimeout(again, 300);
  return el;
};
"""


def run_js(port, tid, code):
    """A link's code in its tab, fill() in scope; what it said, for the log."""
    try:
        r = ws_eval(port, tid, "(async () => {" + FILL + "const r = await (async () => {\n" + code + "\n})();"
                    " return r === undefined ? 'ran' : String(r); })()", timeout=30)
        return f"js: {r}"
    except (OSError, ValueError) as x:
        return f"js failed: {x}"


def where():
    """The machine the human is at: $TABS_OPEN_ON (a machine name), else the one whose keyboard or mouse was used last
    (they just pressed a key there, maybe in a terminal ssh'd into this one; at-desk); "" (here) when none can tell."""
    ms = machines()
    if os.environ.get("TABS_OPEN_ON"):
        return label(os.environ["TABS_OPEN_ON"], lambda: ms) or ""
    h = at_desk.freshest(at_desk.idle_all(ms, keep=3))   # a key was just pressed: a fresh answer
    return (label(h, lambda: ms) or "") if h else ""


def open_link(link, owner, task, on=None):
    """The human chose to open an errand's or a decision's link: open its page in its browser (sentinel checked), as a
    tab of the agent that left it (task, purpose "link"; its `tabs use --task T --for link URL` finds it), bring it to
    the front, and mark its points with point-here once the page has loaded. A second open reuses the tab. It opens
    on the machine the human is at (where(); on="" forces here), through that machine's own `tabs`. Returns what
    happened, as text."""
    on = where() if on is None else on
    if on:
        ms = machines()
        arg = json.dumps({"link": link, "owner": owner, "task": task})
        try:
            r = subprocess.run(SSH + [ms[on][1], 'PATH="$HOME/.local/bin:$PATH" tabs open-link ' + shlex.quote(arg)],
                               capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:   # there: up to 15 s to load, 30 s of js, 15 s of marks
            return f"on {on}: no answer in 90 s"
        return f"on {on}: " + (r.stdout.strip() or r.stderr.strip() or f"tabs open-link failed ({r.returncode})")
    with state() as (bs, live, st):
        b = link.get("browser") or next(iter(bs))
        if b not in bs:
            return f"no browser {b} on {HOST} ({BROWSERS_FILE})"
        if why := problem(b, *bs[b], live[b]):
            return why
        e = next((e for e in st if e["browser"] == b and e.get("task") == task and e.get("purpose") == "link" and
                  e.get("link") == link["url"] and mine(e, owner)), None)
        tid = e["id"] if e else new_tab(b, bs, live, st, link["url"], owner, task, "link")
        if not e:
            entry(st, b, {"id": tid})["link"] = link["url"]
        else:
            e["touched"] = time.time()
        port, said = bs[b][0], f"{'brought back' if e else 'opened'} {link['url']} in {b}"
        try:   # a failure here must not lose the new tab's owner
            cdp(port, "/json/activate/" + tid)
        except OSError as x:
            said += f"; not brought to the front ({x})"
    if link.get("js"):   # the agent's code first (a form filled), so the marks point at the page as filled
        end = time.time() + 15
        while time.time() < end:
            with contextlib.suppress(OSError, ValueError):
                if ws_eval(port, tid, "document.readyState") == "complete":
                    break
            time.sleep(0.5)
        said += "; " + run_js(port, tid, link["js"])
    if not link.get("point"):
        return said
    js = point_js()
    if not js:
        return said + "; no marks: point-here's point.js not found (install the plugin, or set POINT_HERE_JS)"
    code = open(js, encoding="utf-8").read() + f"\npointHere({json.dumps(link['point'])})"
    rep, end = "page did not load", time.time() + 15
    while time.time() < end:   # a page still loading, or one that draws its buttons late: try again for 15 s
        with contextlib.suppress(OSError, ValueError):
            if ws_eval(port, tid, "document.readyState") == "complete":
                rep = ws_eval(port, tid, code)
                if "not found" not in str(rep):
                    break
        time.sleep(1)
    return said + "; " + " · ".join(str(rep).splitlines())


def who(e):
    if not e:
        return "yours"
    task = f", task {e['task']}" + (f" ({e['purpose']})" if e.get("purpose") else "") if e.get("task") else ""
    return f"the {e['owner'].get('repo')} agent on {e['owner'].get('machine')}{task}"


def ago(t):
    s = time.time() - t
    return f"{int(s // DAY)}d" if s >= DAY else f"{int(s // 3600)}h" if s >= 3600 else f"{int(s // 60)}m"


def short(s, n=90):
    return s if len(s) <= n else s[:n - 1] + "…"


def show(only=None):
    """The list; only=an owner: just that agent's tabs (numbers stay those of the full list)."""
    with state() as (bs, live, st):
        n = 0
        for b, ps in live.items():
            port, sent = bs[b]
            mark = "" if not sent or ps is None else "  ✓ sentinel" if not problem(b, port, sent, ps) else \
                f"  ✗ sentinel '{sent}' missing: started some other way, check it"
            print(f"\n== {b} (port {port})" + ("  unreachable" if ps is None else "" if ps else "  no tabs") + mark)
            for p in ps or []:
                n += 1
                e = entry(st, b, p)
                if only and not (e and mine(e, only)):
                    continue
                print(f"{n:>3}. {'👉 ' if e and e['look'] else ''}{short(p['title'] or '(no title)', 80)}")
                print(f"       {short(p['url'])}")
                print(f"       {who(e)}" + (f", touched {ago(e['touched'])} ago" if e else "") + f"  [{p['id'][:8]}]")
                if e and e["look"]:
                    print(f"       👉 {e['look']['reason']}")
        print("\n" + HOWTO)


def check(name=None):
    """Read-only: each browser (or one) answers and shows its sentinel. Exit 1 when one doesn't."""
    bs = [x for x in browsers() if not name or x[0] == name] or sys.exit(f"tabs: no browser {name} in {BROWSERS_FILE}")
    out = [(why := problem(b, port, sent, pages(port))) and "✗ " + why or
           f"✓ {b} (port {port}): " + (f"sentinel '{sent}' open" if sent else "answers (no sentinel set)")
           for b, port, sent in bs]
    if any(x.startswith("✗") for x in out):
        sys.exit("\n".join(out))   # exit 1, the reasons on stderr
    print("\n".join(out))


def front_tab(browser, tid, url=None):
    """Bring a tab to the front; by URL when its id changed (a restart). What happened, as text (errands shows it)."""
    with state() as (bs, live, st):
        ps = live.get(browser)
        if browser not in bs:
            return f"no browser {browser} in {BROWSERS_FILE}"
        if why := problem(browser, *bs[browser], ps):
            return why
        p = next((p for p in ps if p["id"] == tid), None) or next((p for p in ps if url and p["url"] == url), None)
        if not p:
            return "the tab is closed"
        cdp(bs[browser][0], "/json/activate/" + p["id"])
        return f"'{p['title']}' is in front in {browser}"


def unflag(browser, tid, url=None):
    """The human has looked (its errand is done): the 👉 goes."""
    with state() as (bs, live, st):
        for e in st:
            if e["browser"] == browser and (e["id"] == tid or url and e["url"] == url):
                e["look"] = None


def forget(st, e):
    """Drop the tab's entry, and the errand its look filed (the tab is gone or no longer the agent's)."""
    st.remove(e)
    if e.get("look") and e["look"].get("errand"):
        with contextlib.suppress(OSError):
            os.remove(os.path.join(errands.DIR, e["look"]["errand"] + ".json"))


SIGNIN = re.compile(r"log-?in|sign-?in|sign_?on|/auth\b|/oauth|/sso\b|/saml|2fa|mfa|/verify|/challenge|/identifier|"
                    r"accounts\.google\.|login\.microsoftonline|/session\b|captcha", re.I)


def wait(arg, browser, until, minutes):
    """tabs wait: poll the tab (no lock held) until the human is through; see the docstring."""
    with state() as (bs, live, st):
        b, p = find(arg, live, browser)
        look = owned(st, b, p).get("look") or {}
        port, tid = bs[b][0], p["id"]
        # the page the first wait began on: a wait run again after its time ran out sees what the human did in between
        base = look.setdefault("base", p["url"].split("#")[0])
        eid = look.get("errand")
    path = eid and os.path.join(errands.DIR, eid + ".json")
    end, held = time.time() + 60 * minutes, []
    while time.time() < end:
        ps = pages(port)
        t = next((x for x in ps or [] if x["id"] == tid), None)
        if ps is not None and not t:
            print(f"tabs wait: the tab was closed (was at {base})")
            sys.exit(2)
        if path and not os.path.exists(path):
            return print(f"the human closed errand {eid} by hand; the tab is at {t['url'] if t else base}")
        url = (t or {}).get("url", base).split("#")[0]
        try:   # no URL (a reload or a navigation not yet committed) is not a new page
            ok = url not in ("", "about:blank") and not url.startswith("chrome-error:") and (
                bool(ws_eval(port, tid, until)) if until else url != base and not SIGNIN.search(url))
        except (OSError, ValueError):
            ok = False   # mid-navigation, or the condition throws until the page is there
        held = held + [url] if ok and (not held or held[-1] == url) else [url] if ok else []
        if len(held) >= 3:   # the same page for 3 polls (~4 s): through, not a flicker
            if path:
                with contextlib.suppress(OSError, ValueError):
                    e_ = json.load(open(path, encoding="utf-8"))
                    os.remove(path)
                    errands.remember("errands", {"errand": e_, "closed": "done", "by": "tabs wait"})
            with contextlib.suppress(Exception, SystemExit):
                unflag(b, tid, base)
            return print(f"through: the tab is at {url}" + (f" (errand {eid} closed)" if eid else ""))
        time.sleep(2)
    sys.exit(f"tabs wait: still waiting after {minutes} min; errand {eid or '(none)'} stays open")


def label(machine, ms):
    """decide's key for a machine name: "" here, None when the machines list doesn't know it."""
    return "" if machine == HOST else next((k for k, v in ms().items() if v[0] == machine), None)


def alive(owner, ms):
    """False only when the owner's machine answers and its agent is not there; unknown counts as alive."""
    if not owner.get("via") or not owner.get("pane"):
        return True
    m = label(owner.get("machine"), ms)
    if m is None:
        return True
    try:
        ags = json.loads(connect(m, ms(), owner["via"], "agents"))
    except Exception:   # no connector, ssh down, bad output: can't tell, so not gone
        return True
    return any(isinstance(a, dict) and a.get("id") == owner["pane"] for a in ags)


def sweep(dry, days):
    """One pass over the owned tabs: ask about stale ones once, close those still untouched 24 h after asking."""
    cache = {}
    ms = lambda: cache.setdefault("ms", machines())
    now = time.time()
    with state(save=not dry) as (bs, live, st):
        for e in list(st):
            b = e["browser"]
            if b not in bs or problem(b, *bs[b], live[b]) or \
                    any(p["id"] == e["id"] and is_sentinel(p, bs[b][1]) for p in live[b]):
                continue   # unreachable, not the browser it should be, or its label tab: leave it alone
            if e.get("asked_at") and e["touched"] > e["asked_at"]:
                e["asked_at"] = None   # used since we asked: the question is answered
            if e.get("asked_at") and e.get("gone") and alive(e["owner"], ms):
                e["asked_at"] = None   # its agent is back (a restart), and was never asked
            name = f"'{short(e['title'], 60)}' in {e['browser']}"
            if e.get("asked_at"):
                if now - e["asked_at"] >= DAY:
                    if not dry and not shut(bs[b][0], e["id"]):
                        print(f"could not close {name} ({who(e)}): the browser did not answer; next sweep")
                        continue
                    print(f"{'would close' if dry else 'closed'} {name} ({who(e)}): untouched 24 h after the question")
                    if not dry:
                        forget(st, e)
                continue
            idle = int((now - e["touched"]) // DAY)
            gone = not alive(e["owner"], ms)
            if not gone and idle < days:
                continue
            m = label(e["owner"].get("machine"), ms)
            if gone or not e["owner"].get("pane") or m is None:   # nobody to ask
                why = "is gone" if gone else "can't be asked"
                print(f"{'would mark' if dry else 'marked'} {name}: {who(e)} {why}; it closes in 24 h unless kept")
            else:
                text = ASK.format(title=e["title"], url=e["url"], browser=e["browser"], days=idle, id=e["id"][:8])
                if not dry:
                    try:
                        submit(m, e["owner"]["pane"], text, via=e["owner"]["via"],
                               ms=ms())
                    except Exception as x:   # can't reach it now: ask again next sweep
                        print(f"could not ask {who(e)} about {name} ({x})")
                        continue
                print(f"{'would ask' if dry else 'asked'} {who(e)} about {name} (idle {idle} days)")
            if not dry:
                e.update(asked_at=now, gone=gone)


REMIND = ("[tabs] You own no browser tab yet. Before you drive a browser: `tabs check` (is it the right profile?), "
          "then `tabs use --browser NAME --task <your work task> --for <what this tab is for> URL` and work in the tab "
          "it prints; `tabs close --task <task>` when the task is done. Never close a tab you don't own. The "
          "agent-decide skill working-with-your-human has the whole workflow.")


def hook():
    """PreToolUse on browser tools: the reminder above, once per session, only to an agent that owns no tab. Any
    failure stays silent: a hook must never stand between the agent and its browser."""
    with contextlib.suppress(Exception):
        sid = str(json.load(sys.stdin).get("session_id") or "none").replace(os.sep, "_")
        d = os.path.join(DIR, "reminded")
        os.makedirs(d, exist_ok=True)
        for f in os.listdir(d):   # one empty file per session; a week is plenty
            if time.time() - os.path.getmtime(os.path.join(d, f)) > 7 * DAY:
                os.remove(os.path.join(d, f))
        if os.path.exists(os.path.join(d, sid)):
            return
        open(os.path.join(d, sid), "w").close()
        try:
            st = json.load(open(FILE, encoding="utf-8"))
        except (OSError, ValueError):
            st = []
        i = me()
        if not any(mine(e, i) for e in st):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": REMIND}}))


def main(a):
    def opt(name, default=None):
        if name in a:
            i = a.index(name)
            v = a[i + 1] if i + 1 < len(a) else sys.exit(f"tabs: {name} needs a value")
            del a[i:i + 2]
            return v
        return default
    browser, days, task, purpose = opt("--browser"), opt("--days", "3"), opt("--task"), opt("--for")
    until, mins, why = opt("--until"), opt("--minutes", "30"), opt("--why")
    dry = "--dry-run" in a
    a = [x for x in a if x != "--dry-run"]
    cmd = a[0] if a else "list"
    if cmd == "hook":
        return hook()
    if cmd == "list" and len(a) <= 1:
        return show()
    if cmd == "mine" and len(a) == 1:
        return show(me())
    if cmd == "check" and len(a) <= 2:
        return check(a[1] if len(a) > 1 else None)
    if cmd == "open-link" and len(a) == 2:   # another machine's decide or errands, the human being here
        x = json.loads(a[1])
        if not (isinstance(x.get("owner"), dict) and {"pane", "machine", "repo"} <= x["owner"].keys()):
            sys.exit('tabs open-link: "owner" must be {"pane", "machine", "repo", ...} (as `tabs` records an agent)')
        return print(open_link(x["link"], x["owner"], x["task"], on=""))
    if cmd == "sweep" and len(a) == 1 and days.isdigit():
        return sweep(dry, int(days))
    if cmd in ("open", "use") and len(a) == 2 and (task or cmd == "open"):
        with state() as (bs, live, st):
            b, i = browser or next(iter(bs)), me()
            if cmd == "use":
                ts = [e for e in st if e["browser"] == b and e.get("task") == task and mine(e, i)]
                e = next((e for e in ts if e.get("purpose") == purpose), None) or \
                    next((e for e in ts if e["url"] == a[1]), None)
                if e:
                    guard(b, bs, live)
                    e["touched"] = time.time()
                    return print(e["id"])
            return print(new_tab(b, bs, live, st, a[1], i, task, purpose))
    if cmd == "close" and len(a) == 1 and task:
        with state() as (bs, live, st):
            i = me()
            ts, left = [e for e in st if e.get("task") == task and mine(e, i)], 0
            for b in {e["browser"] for e in ts}:
                guard(b, bs, live)
            for e in ts:
                if not shut(bs[e["browser"]][0], e["id"]):
                    left += 1
                    print(f"not closed: '{e['title']}' in {e['browser']} (the browser did not answer)")
                    continue
                forget(st, e)
                print(f"closed '{e['title']}' in {e['browser']}")
        print(f"task {task}: {len(ts) - left} tab(s) closed")
        return sys.exit(f"tabs: {left} still yours; run it again") if left else None
    if cmd == "wait" and len(a) == 2:
        return wait(a[1], browser, until, float(mins))
    if cmd == "front" and len(a) == 2:
        with state(save=False) as (bs, live, st):
            b, p = find(a[1], live, browser)
        return print(front_tab(b, p["id"], p["url"]))
    if cmd not in ("claim", "look", "keep", "close", "release") or len(a) != (3 if cmd == "look" else 2):
        sys.exit(__doc__)
    with state() as (bs, live, st):
        b, p = find(a[1], live, browser, url_ok=cmd == "claim")
        if cmd in ("claim", "close"):
            guard(b, bs, live)
            if is_sentinel(p, bs[b][1]):
                sys.exit(f"tabs: '{p['title']}' is {b}'s sentinel, the label that says which browser it is: leave it")
        if cmd == "claim":
            claim(st, b, p, me(), task, purpose)
            return print(f"claimed '{p['title']}' in {b} [{p['id'][:8]}]")
        e = owned(st, b, p)
        if cmd == "look":
            what = f"{a[2]} (tab '{p['title'] or p['url']}' in {b})"   # the ask first: titles look alike
            why = why or " ".join(x for x in (e.get("task"), e.get("purpose") and f"({e['purpose']})") if x)
            if not why:
                errands.refuse('tabs look: --why TEXT is required (the tab has no --task): why the task exists, '
                               'shown on the errand')
            for o in errands.mine_open():   # one step, one errand: not a second for a page the person already has
                if (o.get("tab") or {}).get("id") == p["id"] or any(
                        ln.get("url", "").split("#")[0] == p["url"].split("#")[0] for ln in errands.links_of(o)):
                    sys.exit(f"tabs look: your errand {o['id']} (\"{o['what'][:80]}\") is already open for this page. "
                             f"Wait on it (`tabs wait {p['id'][:8]}`), or `errands drop {o['id']}` and look again")
            fe = errands.file_errand(HOST, what, why or a[2], tab={"browser": b, "id": p["id"], "url": p["url"],
                                                             "title": p["title"]})
            e["look"] = {"reason": a[2], "at": time.time(), "errand": fe["id"]}
            return print(f"👉 flagged '{p['title']}' in {b}; errand {fe['id']} at {HOST}")
        if cmd == "keep":
            e.update(touched=time.time(), asked_at=None)
            return print(f"kept '{p['title']}' in {b}")
        if cmd == "close" and not shut(bs[b][0], p["id"]):
            sys.exit(f"tabs: not closed, {b} did not answer; the tab is still yours")
        forget(st, e)
        print(f"{'closed' if cmd == 'close' else 'released'} '{p['title']}' in {b}")


if __name__ == "__main__":
    main(sys.argv[1:])
