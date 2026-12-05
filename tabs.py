#!/usr/bin/env python3
"""tabs: which browser tab an agent needs you on, and which tabs belong to which agent (decide's and errands' sibling).

  tabs [list]                      every tab of every browser: its number, title, URL, owner, idle time, 👉 if flagged
  tabs open [--browser NAME] URL   an agent: open a tab (the first browser by default) and claim it; prints its id
  tabs claim TAB [--browser NAME]  an agent: an open tab is yours (TAB may also be part of its URL)
  tabs look TAB REASON             an agent: point the human at it (👉 here, and an errand at this machine)
  tabs front TAB                   bring it to the front of its browser
  tabs keep TAB                    still needed: idle time starts again, a sweep's question is answered
  tabs close TAB                   close it.   tabs release TAB: forget its owner; the tab stays, yours now
  tabs sweep [--dry-run] [--days N]   ask about owned tabs idle N days (default 3) or whose agent is gone; close
                                   those still untouched 24 h after. Run it hourly (cron, a systemd timer).

TAB is a number from `tabs` (this run's list) or the tab's id (its first 4+ characters). Browsers come from
~/.config/decide/browsers, one "name port" per line: Chromium-family browsers started with
--remote-debugging-port=PORT on this machine, reached on 127.0.0.1 over the DevTools HTTP endpoints. Owners are
kept in ~/.local/state/tabs/owners.json. Standard library only.
"""
import contextlib, json, os, sys, time, urllib.error, urllib.parse, urllib.request
try:
    import fcntl
except ImportError:  # Windows: no lock; two agents writing at once may lose one's change
    fcntl = None
from decide import HOST, STATE_ROOT, connect, git_repo, machines, submit, whoami
import errands

BROWSERS_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "decide", "browsers")
DIR = os.path.join(STATE_ROOT, "tabs")
FILE = os.path.join(DIR, "owners.json")
DAY = 86400
ASK = ("[tabs] Your tab '{title}' ({url}) in {browser} has been idle {days} days: `tabs keep {id}` to keep it, "
       "`tabs close {id}` to close it now; otherwise it closes in 24 h.")
HOWTO = ('tabs front N brings one to the front. An agent: tabs open URL, tabs claim N, tabs look N "why", '
         'tabs keep|close|release N.')


def browsers():
    """[(name, port)] from the browsers file, in its order."""
    try:
        out = [(f[0], int(f[1])) for ln in open(BROWSERS_FILE, encoding="utf-8")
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
        return [t for t in json.loads(cdp(port, "/json/list")) if t.get("type") == "page"]
    except (OSError, ValueError):
        return None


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
        bs = browsers()
        live = {b: pages(p) for b, p in bs}
        sync(st, live, time.time())
        yield dict(bs), live, st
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


def claim(st, b, p):
    """Make the tab this agent's (again)."""
    via, pane = whoami()
    e = entry(st, b, p)
    if not e:
        e = {"browser": b, "id": p["id"], "opened": time.time(), "look": None}
        st.append(e)
    e.update(url=p["url"], title=p["title"], touched=time.time(), asked_at=None,
             owner={"via": via, "pane": pane, "repo": git_repo(os.getcwd()), "machine": HOST})
    return e


def who(e):
    return f"the {e['owner'].get('repo')} agent on {e['owner'].get('machine')}" if e else "yours"


def ago(t):
    s = time.time() - t
    return f"{int(s // DAY)}d" if s >= DAY else f"{int(s // 3600)}h" if s >= 3600 else f"{int(s // 60)}m"


def short(s, n=90):
    return s if len(s) <= n else s[:n - 1] + "…"


def show():
    with state() as (bs, live, st):
        n = 0
        for b, ps in live.items():
            print(f"\n== {b} (port {bs[b]})" + ("  unreachable" if ps is None else "" if ps else "  no tabs"))
            for p in ps or []:
                n += 1
                e = entry(st, b, p)
                print(f"{n:>3}. {'👉 ' if e and e['look'] else ''}{short(p['title'] or '(no title)', 80)}")
                print(f"       {short(p['url'])}")
                print(f"       {who(e)}" + (f", touched {ago(e['touched'])} ago" if e else "") + f"  [{p['id'][:8]}]")
                if e and e["look"]:
                    print(f"       👉 {e['look']['reason']}")
        print("\n" + HOWTO)


def front_tab(browser, tid, url=None):
    """Bring a tab to the front; by URL when its id changed (a restart). What happened, as text (errands shows it)."""
    with state() as (bs, live, st):
        ps = live.get(browser)
        if ps is None:
            return f"{browser} can't be reached" if browser in bs else f"no browser {browser} in {BROWSERS_FILE}"
        p = next((p for p in ps if p["id"] == tid), None) or next((p for p in ps if url and p["url"] == url), None)
        if not p:
            return "the tab is closed"
        cdp(bs[browser], "/json/activate/" + p["id"])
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
            if live.get(e["browser"]) is None:
                continue
            if e.get("asked_at") and e["touched"] > e["asked_at"]:
                e["asked_at"] = None   # used since we asked: the question is answered
            name = f"'{short(e['title'], 60)}' in {e['browser']}"
            if e.get("asked_at"):
                if now - e["asked_at"] >= DAY:
                    print(f"{'would close' if dry else 'closed'} {name} ({who(e)}): untouched 24 h after the question")
                    if not dry:
                        with contextlib.suppress(OSError):
                            cdp(bs[e["browser"]], "/json/close/" + e["id"])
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
                e["asked_at"] = now


def main(a):
    def opt(name, default=None):
        if name in a:
            i = a.index(name)
            v = a[i + 1] if i + 1 < len(a) else sys.exit(f"tabs: {name} needs a value")
            del a[i:i + 2]
            return v
        return default
    browser, days, dry = opt("--browser"), opt("--days", "3"), "--dry-run" in a
    a = [x for x in a if x != "--dry-run"]
    cmd = a[0] if a else "list"
    if cmd == "list" and len(a) <= 1:
        return show()
    if cmd == "sweep" and len(a) == 1 and days.isdigit():
        return sweep(dry, int(days))
    if cmd == "open" and len(a) == 2:
        bs = browsers()
        b = browser or bs[0][0]
        port = dict(bs).get(b) or sys.exit(f"tabs: no browser {b} in {BROWSERS_FILE}")
        q = "/json/new?" + urllib.parse.quote(a[1], safe="")
        try:
            p = json.loads(cdp(port, q, "PUT"))
        except urllib.error.HTTPError:   # older Chrome: GET only
            p = json.loads(cdp(port, q))
        with state() as (bs, live, st):
            claim(st, b, dict(p, title=p.get("title", ""), url=p.get("url") or a[1]))
        return print(p["id"])
    if cmd == "front" and len(a) == 2:
        with state(save=False) as (bs, live, st):
            b, p = find(a[1], live)
        return print(front_tab(b, p["id"], p["url"]))
    if cmd not in ("claim", "look", "keep", "close", "release") or len(a) != (3 if cmd == "look" else 2):
        sys.exit(__doc__)
    with state() as (bs, live, st):
        b, p = find(a[1], live, browser, url_ok=cmd == "claim")
        if cmd == "claim":
            claim(st, b, p)
            return print(f"claimed '{p['title']}' in {b} [{p['id'][:8]}]")
        e = owned(st, b, p)
        if cmd == "look":
            what = f"Look at the tab '{p['title'] or p['url']}' in {b}: {a[2]}"
            fe = errands.file_errand(HOST, what, a[2], tab={"browser": b, "id": p["id"], "url": p["url"],
                                                             "title": p["title"]})
            e["look"] = {"reason": a[2], "at": time.time(), "errand": fe["id"]}
            return print(f"👉 flagged '{p['title']}' in {b}; errand {fe['id']} at {HOST}")
        if cmd == "keep":
            e.update(touched=time.time(), asked_at=None)
            return print(f"kept '{p['title']}' in {b}")
        if cmd == "close":
            cdp(bs[b], "/json/close/" + p["id"])
        forget(st, e)
        print(f"{'closed' if cmd == 'close' else 'released'} '{p['title']}' in {b}")


if __name__ == "__main__":
    main(sys.argv[1:])
