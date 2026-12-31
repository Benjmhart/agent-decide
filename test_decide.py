#!/usr/bin/env python3
"""python3 test_decide.py: the question file's checks, the keys an open AskUserQuestion gets, the hooks installer."""
import json, os, subprocess, sys, tempfile, time, types
os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp()
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["PATH"] = os.path.join(HERE, "connectors") + os.pathsep + os.environ["PATH"]   # the connectors shipped here
os.environ.pop("TMUX_PANE", None); os.environ.pop("HERDR_PANE_ID", None)
import decide as d, shutil
# a pane of our own: a copy of sh named herdr, so a command it runs is a herdr pane process to ident.py (its pane is
# the HERDR_PANE_ID it is given), whether or not the tests run in a real pane
PANE = os.path.join(tempfile.mkdtemp(), "herdr")
shutil.copy("/bin/sh", PANE)
PANE = [PANE, "-c", '"$@"; e=$?; exit $e', "sh"]

# wrap: each line of the text on its own (lists, headings kept), continued under its words or hang columns in
assert [r for r, _ in d.wrap("# Head\n- one two three four five six seven eight nine", 30)] == \
    ["# Head", "- one two three four five six", "  seven eight nine"], d.wrap("# Head\n- one two", 30)
assert [r for r, _ in d.wrap("> * label that wraps under it", 21, hang=4)] == ["> * label that wraps", "    under it"]
assert d.wrap("", 40, 1, "  ") == [("  ", 1)]

# the registry: connectors found on PATH, herdr first; machines from the machines file, this machine left out
assert d.connectors()[:3] == ["herdr", "bench", "tmux"], d.connectors()
os.makedirs(os.path.join(os.environ["XDG_CONFIG_HOME"], "decide"))
open(os.path.join(os.environ["XDG_CONFIG_HOME"], "decide", "machines"), "w").write(
    f"# name ssh-target\nlaptop me@laptop.lan  # the laptop\n{d.HOST} localhost\n\nserver server.lan\n")
assert d.machines() == {"": (d.HOST, None), "laptop": ("laptop", "me@laptop.lan"), "server": ("server", "server.lan")}, d.machines()
# a connector of its own: agents come back in decide's terms, tagged with the connector that reaches them
FAKE = tempfile.mkdtemp()
open(os.path.join(FAKE, "decide-connector-fake"), "w").write(
    "#!/bin/sh\ncase $1 in agents) echo '[{\"id\": \"a1\", \"name\": \"proj\", \"state\": \"blocked\", \"seq\": 3}]';;"
    " whoami) exit 1;; *) exit 1;; esac\n")
os.chmod(os.path.join(FAKE, "decide-connector-fake"), 0o755)
os.environ["PATH"] = FAKE + os.pathsep + os.environ["PATH"]
ag = d.agents_on("", {"": (d.HOST, None)}, "fake")
assert ag == [{"pane_id": "a1", "workspace": "proj", "agent": None, "agent_status": "blocked", "state_change_seq": 3,
               "asked_in_prose": False, "stalled": None, "via": "fake", "machine": "", "host": d.HOST}], ag
# from a timer's bare PATH too: the connector in ~/.local/bin is found, and what it calls there (2026-12-27: notices failed for hours)
_h = tempfile.mkdtemp(); _b = os.path.join(_h, ".local", "bin"); os.makedirs(_b)
for _f, _x in (("decide-connector-fake", "exec fakemux"), ("fakemux", "echo '[{\"id\": \"a1\"}]'")):
    open(os.path.join(_b, _f), "w").write("#!/bin/sh\n" + _x + "\n"); os.chmod(os.path.join(_b, _f), 0o755)
_p = subprocess.run([sys.executable, "-c", "import decide as d; print(d.connect('', {}, 'fake', 'agents'), d.connectors(), d.os.environ['PATH'])"],
                    env={"HOME": _h, "PATH": "/usr/bin:/bin"}, cwd=os.path.dirname(os.path.abspath(d.__file__)), capture_output=True, text=True)
assert '"a1"' in _p.stdout and "'fake'" in _p.stdout and _p.stdout.strip().endswith("/usr/bin:/bin:" + _b), _p
import ident
_iw, ident.whoami = ident.whoami, lambda pid=None: None   # as if not run from a pane (the tests may run in one)
assert d.whoami() == (None, None)   # no HERDR_PANE_ID, no TMUX_PANE
# a pane found in the ancestry wins; a connector (an environment variable) claiming another pane is refused
ident.whoami = lambda pid=None: {"kind": "pane", "pane": "p7", "via": "fake", "repo": "r", "machine": d.HOST}
_cn, d.connect = d.connect, lambda m, ms, via, *a, timeout=15: "a1\n"   # its environment says a1
try:
    d.whoami(); raise AssertionError("a claimed pane was taken")
except SystemExit as x:
    assert "not a1" in str(x) and "p7" in str(x), x
d.connect = lambda m, ms, via, *a, timeout=15: "p7\n"
assert d.whoami() == ("fake", "p7")
d.connect = _cn
ident.whoami = lambda pid=None: {"kind": "pane", "pane": "p7", "via": "herdr", "repo": "r", "machine": d.HOST}
assert d.whoami() == ("herdr", "p7")   # herdr's connector finds no HERDR_PANE_ID: the ancestry stands
ident.whoami = lambda pid=None: None

good = {"task": {"id": "story 0.15", "title": "macOS support"}, "context": "CI is green except one flaky test on macOS. Holding blocks story 0.16, which needs this merged first.",
        "questions": [{"header": "0.15 AC7", "question": "How should 0.15 close?",
                       "options": [{"label": "Merge", "description": "ships today, flaky test to 0.21", "recommended": True},
                                   {"label": "Hold", "description": "clean close, blocks 0.16 a day"}]}]}
assert d.decide_valid(good) is None
# an open question: typed, not picked (short on the card, long in the editor)
_open = dict(good, questions=good["questions"] + [{"header": "name", "question": "What should the release be called in the changelog?", "answer": "short"}])
assert d.decide_valid(_open) is None, d.decide_valid(_open)
assert '"answer"' in d.decide_valid(dict(good, questions=[{"question": "Why?", "answer": "medium"}]))
assert '"answer"' in d.decide_valid(dict(good, questions=[dict(good["questions"][0], answer="short")]))
# "long" (their editor) only for paragraphs: a yes/no or a pick is refused, pointed at options or recommend
for _q in ("Do the five Rust ports belong in the portfolio?", "Juspay: show it, given you called it not the best highlight?",
           "Sync.com Senior Desktop Dev. (a) apply with CAD 180K (b) skip"):
    assert "yes/no" in (d.decide_valid(dict(good, questions=[{"question": _q, "answer": "long"}])) or ""), _q
assert d.decide_valid(dict(good, questions=[{"question": "Fincharm: what was your role there, for the portfolio page?", "answer": "long"}])) is None
assert d.answer_text(_open, [("pick", 1), ("typed", "Ember")])[-1] == "name: Ember"
# a grill question: its own context, a recommendation "yes" accepts, no options
_g = {"header": "Q1", "question": "Pilot: the red brawler from episode 1, or a new pilot made for this milestone? It sets the moveset.", "recommend": "the red brawler"}
assert d.decide_valid(dict(good, questions=[_g, dict(_g, header="Q2")])) is None
assert '"recommend"' in d.decide_valid(dict(good, questions=[dict(_g, recommend=" ")]))
assert '"answer"' in d.decide_valid(dict(good, questions=[dict(_g, answer="short")]))
assert "80+" in d.decide_valid(dict(good, questions=[dict(_g, question="Pilot?")]))
_c = d.curses
class _Cur:   # write_long pauses the screen around the editor
    def __getattr__(self, n): return lambda *a: None
d.curses, _ed = _Cur(), os.environ.get("VISUAL")
os.environ["VISUAL"] = "sh -c 'printf \"line one\\nline two\\n\" >> \"$0\"'"
try:
    assert d.write_long(_Cur(), {"question": "Why?", "suggestion": ""}) == "line one\nline two"
finally:
    d.curses = _c
    os.environ.pop("VISUAL") if _ed is None else os.environ.__setitem__("VISUAL", _ed)
assert "task" in d.decide_valid(dict(good, task={"id": "1"}))
assert '"from"' in d.decide_valid(dict(good, **{"from": "tomorrow"})) and d.decide_valid(dict(good, **{"from": "2999-01-01"})) is None
# a question "from" a date still ahead is not shown (and its agent not nudged); once the date passes, it is
_af, _df = d.agents_on, d.decide_files
d.agents_on = lambda m, ms, via=None: [{"pane_id": "a1", "agent_status": "idle", "asked_in_prose": True, "via": "fake", "host": d.HOST}]
d.decide_files = lambda m, ms: [dict(good, agent={"pane": "a1"}, **{"from": d.from_time("2999-01-01")})]
assert d.gather("", {}, set()) == []
d.decide_files = lambda m, ms: [dict(good, agent={"pane": "a1"}, **{"from": d.from_time("2001-01-01")})]
assert len(d.gather("", {}, set())) == 1
# a machine that misses a poll keeps its cards (one vanished while it was being answered, as withdrawn): unreachable, or only
# its agents' list failed; a question withdrawn still goes
_one = dict(good, id="q1", agent={"pane": "a1"}); d.LAST.clear()
d.decide_files = lambda m, ms: [_one]
_c1 = d.gather("", {}, set()); assert len(_c1) == 1
d.decide_files = lambda m, ms: None
assert d.gather("", {}, set()) == _c1 and "can't be reached" in d.decide_send(_c1[0][0] | {"machine": ""}, _one, [], {"": ("h", None)})
_ao, d.agents_on, d.decide_files = d.agents_on, lambda m, ms, via=None: [], lambda m, ms: [_one]
assert d.gather("", {}, set()) == _c1 == d.gather("", {}, set())
d.decide_files = lambda m, ms: []
assert d.gather("", {}, set()) == []
d.LAST.clear()
d.agents_on, d.decide_files = _af, _df
assert "context" in d.decide_valid(dict(good, context=" "))
_two = good["questions"] + [dict(good["questions"][0], header="Acme", question="Row 33 Acme: move it to A?")]
assert "Acme" in d.decide_valid(dict(good, questions=_two))   # a second question the context never explains
assert d.decide_valid(dict(good, questions=_two, context=good["context"] + " Acme is row 33 of the send list.")) is None
assert "at least one question" in d.decide_valid(dict(good, questions=[]))
assert "options" in d.decide_valid(dict(good, questions=[{"question": "x", "options": []}]))
two = [{"label": "a", "description": "costs one thing here", "recommended": True},
       {"label": "b", "description": "costs another thing", "recommended": True}]
assert "at most one" in d.decide_valid(dict(good, questions=[{"question": "x", "options": two}]))
# enough context, a tradeoff per option, a recommendation (or why not)
assert "context" in d.decide_valid(dict(good, context="Too short."))
none = [dict(o, recommended=False) for o in two]
assert "recommend" in d.decide_valid(dict(good, questions=[{"question": "x", "options": none}]))
assert d.decide_valid(dict(good, questions=[{"question": "x", "options": none, "no_recommendation": "taste: your call"}])) is None
assert "tradeoff" in d.decide_valid(dict(good, questions=[{"question": "x", "options": [{"label": "a", "recommended": True}, two[1]]}]))
assert "two" in d.decide_valid(dict(good, questions=[{"question": "x", "options": two[:1]}]))

# decide ask: a pane is needed; a good file lands as <pane>.json with the agent filled in; a bad one exits 1 with why
# ident.py: the pane comes from the pane process's starting environment, not from what a command below it is given
_who = "import ident, json; print(json.dumps(ident.whoami()))"
r = subprocess.run(PANE + ["sh", "-c", f"HERDR_PANE_ID=w0:p0 {sys.executable} -c '{_who}'; true"], capture_output=True,
                   text=True, env=dict(os.environ, HERDR_PANE_ID="w8:p8"), cwd=HERE)
assert json.loads(r.stdout)["pane"] == "w8:p8" and json.loads(r.stdout)["via"] == "herdr", r
r = subprocess.run(PANE + ["sh", "-c", f"HERDR_PANE_ID=w0:p0 {sys.executable} decide.py ask; true"], input=json.dumps(good),
                   capture_output=True, text=True, env=dict(os.environ, HERDR_PANE_ID="w8:p8"), cwd=HERE)
assert "refused" in r.stderr and "w8:p8" in r.stderr and not os.path.exists(d.decide_file("w0:p0")), r
env = dict(os.environ, HERDR_PANE_ID="w2:p1")
r = subprocess.run(PANE + [sys.executable, "decide.py", "ask"], input=json.dumps(good), capture_output=True, text=True, env=env)
f = os.path.join(os.environ["XDG_STATE_HOME"], "decide", "w2_p1.json")
w = json.load(open(f))
assert r.returncode == 0 and w["source"] == "ask" and w["agent"]["pane"] == "w2:p1" and w["agent"]["machine"] == d.HOST and w["id"]
# a second card replaces the first: the agent hears which of its questions are gone, and nothing when it asks them again
_other = dict(good, questions=[dict(good["questions"][0], question="Something else entirely?")])
r = subprocess.run(PANE + [sys.executable, "decide.py", "ask"], input=json.dumps(_other), capture_output=True, text=True, env=env)
assert "REPLACING" in r.stdout and good["questions"][0]["question"] in r.stdout and "end your turn" in r.stdout, r
r = subprocess.run(PANE + [sys.executable, "decide.py", "ask"], input=json.dumps(_other), capture_output=True, text=True, env=env)
assert "REPLACING" not in r.stdout, r
r = subprocess.run(PANE + [sys.executable, "decide.py", "ask"], input='{"task": {}}', capture_output=True, text=True, env=env)
assert r.returncode == 1 and "task needs" in r.stderr
env.pop("HERDR_PANE_ID")
assert subprocess.run(PANE + [sys.executable, "decide.py", "ask"], input=json.dumps(good), capture_output=True, text=True, env=env).returncode == 1

# the AskUserQuestion hook: pre writes the selector's questions ((Recommended) read off the label), post removes them
env["HERDR_PANE_ID"] = "w3:p2"
ti = {"tool_input": {"questions": [{"header": "Ship", "question": "Ship it?", "multiSelect": False,
                                    "options": [{"label": "Yes (Recommended)", "description": "green"}, {"label": "No"}]}]}}
subprocess.run(PANE + [sys.executable, "decide.py", "pre"], input=json.dumps(ti), text=True, env=env, check=True)
s = json.load(open(os.path.join(os.environ["XDG_STATE_HOME"], "decide", "w3_p2.json")))
assert s["source"] == "selector" and s["questions"][0]["options"][0] == {"label": "Yes", "description": "green", "recommended": True}
subprocess.run(PANE + [sys.executable, "decide.py", "post"], input="{}", text=True, env=env, check=True)
assert not os.path.exists(os.path.join(os.environ["XDG_STATE_HOME"], "decide", "w3_p2.json"))
# a prompt (UserPromptSubmit) removes a selector's file but keeps a `decide ask` one: a /loop wakeup is a prompt too
# and would delete the question unseen; `decide done` removes it
F = os.path.join(os.environ["XDG_STATE_HOME"], "decide", "w3_p2.json")
UPS = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "<<autonomous-loop-dynamic>>"})
subprocess.run(PANE + [sys.executable, "decide.py", "pre"], input=json.dumps(ti), text=True, env=env, check=True)
subprocess.run(PANE + [sys.executable, "decide.py", "post"], input=UPS, text=True, env=env, check=True)
assert not os.path.exists(F)
subprocess.run(PANE + [sys.executable, "decide.py", "ask"], input=json.dumps(good), capture_output=True, text=True, env=env, check=True)
subprocess.run(PANE + [sys.executable, "decide.py", "post"], input=UPS, text=True, env=env, check=True)
assert json.load(open(F))["source"] == "ask"
assert "removed" in subprocess.run(PANE + [sys.executable, "decide.py", "done"], capture_output=True, text=True, env=env).stdout
assert not os.path.exists(F)

# answering an open selector: a digit picks; the place after the options is "Type something."; a multi-select's digits
# tick, Tab moves on; several questions or a multi-select end on the review page (1 submits)
q1 = {"question": "a", "options": [{"label": "x"}, {"label": "y"}]}
qm = {"question": "b", "multiSelect": True, "options": [{"label": "L"}, {"label": "M"}, {"label": "W"}]}
assert d.selector_keys({"questions": [q1]}, [("pick", 2)]) == [("keys", "2")]
assert d.selector_keys({"questions": [q1]}, [("typed", "zed")]) == [("keys", "3"), ("text", "zed"), ("keys", "enter")]
assert d.selector_keys({"questions": [q1, qm]}, [("pick", 1), ("ticks", {3, 2})]) == \
    [("keys", "1"), ("keys", "2"), ("keys", "3"), ("keys", "tab"), ("keys", "1")]
assert d.answer_text({"questions": [dict(q1, header="H"), qm]}, [("pick", 2), ("ticks", set())]) == ["H: y", "b: none of them"]

# the hooks installer: added once, others kept, removed cleanly
mine = d.install_hooks({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other"}]}]}})
assert mine == d.install_hooks(json.loads(json.dumps(mine)))
assert sum(len(m["hooks"]) for ev in mine["hooks"].values() for m in ev) == 6
assert d.install_hooks(mine, remove=True) == {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other"}]}]}}
# a default with a deadline: only on a reversible question, with every recommendation and a way back
_df = {"at": "2099-12-18 09:00", "category": "code", "undo": "revert the merge commit"}
assert d.decide_valid(dict(good, default=_df)) is None
_soon = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 2 * 86400))
assert "3 days after the user first sees it" in d.decide_valid(dict(good, default=dict(_df, at=_soon)))   # Ben: never less than 3 days
_hid = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 5 * 86400))   # hidden 5 days: 4 days ahead is too soon
assert "first sees it" in d.decide_valid(dict(good, **{"from": _hid}, default=dict(_df, at=time.strftime(
    "%Y-%m-%d %H:%M", time.localtime(time.time() + 4 * 86400)))))
assert d.decide_valid(dict(good, **{"from": _hid}, default=_df)) is None
for bad, why in ((dict(_df, category="money"), "money"), (dict(_df, category="publishing the post"), "no default"),
                 (dict(_df, category=""), "category"), (dict(_df, undo="no"), "undo"), (dict(_df, at="soon"), "at")):
    assert why in d.decide_valid(dict(good, default=bad)), (bad, d.decide_valid(dict(good, default=bad)))
_nr = dict(good, questions=[{"question": "x", "options": [dict(o, recommended=False) for o in good["questions"][0]["options"]],
                             "no_recommendation": "taste"}], default=_df)
assert "no recommendation" in d.decide_valid(_nr)
assert "no recommendation" in d.decide_valid(dict(_open, default=_df))   # the open question has no suggestion
_od = dict(_open, questions=[_open["questions"][0], dict(_open["questions"][1], suggestion="Ember")], default=_df)
assert d.decide_valid(_od) is None and d.default_answers(_od) == [("pick", 1), ("typed", "Ember")]
# expiry: a due default is taken: the agent prompted, the history keeps it (decide again can change it), the file goes
_sub, d.submit = d.submit, lambda m, p, text, via="herdr", ms=None: _told.append((p, text))
_told = []
d.decide_write(dict(_od, default=dict(_df, at=d.from_time("2026-12-18 09:00"))), "w9:p9", "ask", "fake")
assert d.decide_expire(now=d.datetime.datetime(2026, 12, 18, 8, 0).timestamp()) == [] and not _told
_out = d.decide_expire(now=d.datetime.datetime(2026, 12, 18, 10, 0).timestamp())
d.submit = _sub
assert len(_out) == 1 and "default taken" in _out[0] and _told[0][0] == "w9:p9" and "revert the merge" in _told[0][1], (_out, _told)
assert not os.path.exists(d.decide_file("w9:p9")) and d.history("decide")[-1]["default"] is True
# an answer and a due default never both go: whichever claims the card first answers it; a late remove leaves the
# agent's next card alone
_ag, d.agents_on = d.agents_on, lambda m, ms, via=None: [{"pane_id": "w9:p9", "agent_status": "working", "state_change_seq": 1}]
_c = d.json.load(open(d.decide_write(dict(_od, default=dict(_df, at=d.from_time("2026-12-18 09:00"))), "w9:p9", "ask", "fake")))
_told, _late = [], d.datetime.datetime(2026, 12, 18, 10, 0).timestamp()
d.submit = lambda m, p, text="", via="herdr", ms=None: _told.append((p, text, d.decide_expire(now=_late)))
_rm = d.remember
def _full(*x): raise OSError("disk full")
d.remember = _full   # said, not swallowed; and an agent busy before the answer is no sign that it took it
_out = d.decide_send({"machine": "", "pane_id": "w9:p9", "via": "fake"}, _c, d.default_answers(_c), {})
d.remember = _rm
assert "sent (the agent is working" in _out and "took it" not in _out and "not kept in the history: disk full" in _out, _out
assert len(_told) == 1 and _told[0][2] == [] and not d.glob.glob(d.decide_file("w9:p9") + "*"), _told
_c2 = d.json.load(open(d.decide_write(_od, "w9:p9", "ask", "fake")))   # round 2 is here before round 1's answer goes
assert "changed or went" in d.decide_send({"machine": "", "pane_id": "w9:p9", "via": "fake"}, _c, d.default_answers(_c), {})
assert d.json.load(open(d.decide_file("w9:p9")))["id"] == _c2["id"]
os.remove(d.decide_file("w9:p9"))
d.submit, d.agents_on = _sub, _ag
# the Stop hook: a reply that asks, with no question filed here, is held once for `decide ask`
_who, d.whoami = d.whoami, lambda: ("fake", "w9:p8")
ask_ev = lambda **k: json.dumps(dict({"last_assistant_message": "Done.\n\nShould I merge it now?"}, **k))
assert json.loads(d.decide_stop(ask_ev()))["decision"] == "block"
assert d.decide_stop(ask_ev(stop_hook_active=True)) is None
assert d.decide_stop(json.dumps({"last_assistant_message": "Merged and pushed. If CI fails, tell me."})) is None
d.decide_write(good, "w9:p8", "ask", "fake")
assert d.decide_stop(ask_ev()) is None   # already filed
os.remove(d.decide_file("w9:p8"))
_tp = os.path.join(tempfile.mkdtemp(), "t.jsonl")
open(_tp, "w").write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Pick a or b?"}]}}) + "\n")
assert d.decide_stop(json.dumps({"transcript_path": _tp})) is not None
d.whoami = _who
# the timer: written and enabled once; an unchanged unit is left alone (bootstrap runs it every pass)
_runs, _r, _w = [], d.subprocess.run, d.shutil.which
d.subprocess.run = lambda cmd, **k: _runs.append(cmd[2]) or types.SimpleNamespace(returncode=0 if len(_runs) > 3 else 3)
d.shutil.which = lambda x: "/bin/" + x
d.timer_install("expire", ["expire"], "test")
d.timer_install("expire", ["expire"], "test")
d.subprocess.run, d.shutil.which = _r, _w
assert _runs == ["daemon-reload", "is-active", "enable", "is-active"], _runs
# history: newest HISTORY_KEEP kept; a changed answer goes as a prompt naming the old one, and is kept too
for k in range(d.HISTORY_KEEP + 5):
    d.remember("t", {"n": k})
assert [h["n"] for h in d.history("t")] == list(range(5, d.HISTORY_KEEP + 5)) and "at" in d.history("t")[0]
_sub, got = d.submit, []
d.submit = lambda m, p, via=None, ms=None, text=None: got.append((m, p, via, text))
try:
    h = {"agent": {"machine": "", "pane_id": "w1:p2", "via": "herdr"}, "card": good, "said": ["0.15 AC7: Merge"]}
    r = d.decide_resend(h, [("pick", 2)], {})
    assert r == "0.15 AC7: Hold: sent as a changed answer", r
    assert got[0][:3] == ("", "w1:p2", "herdr") and "(story 0.15)" in got[0][3] and "They had said: 0.15 AC7: Merge. Now:\n0.15 AC7: Hold" in got[0][3], got
    assert d.history("decide")[-1]["said"] == ["0.15 AC7: Hold"]
    # the same answer again is no change, and no second line in the history
    n = len(d.history("decide"))
    r = d.decide_resend(dict(h, said=["0.15 AC7: Hold"]), [("pick", 2)], {})
    assert r == "0.15 AC7: Hold: sent again, unchanged" and "same answer again" in got[1][3] and "changes" not in got[1][3], (r, got)
    assert len(d.history("decide")) == n
finally:
    d.submit = _sub

# errands: add writes <id>.json with the agent; the list shows it under its machine, and a waiting script (a
# NEEDS-HUMAN line, no .log yet); done removes it and prompts the agent that filed it; drop removes it silently
import contextlib, io
import errands as e
SD = tempfile.mkdtemp(); os.environ["ERRANDS_SCRIPTS"] = SD
open(os.path.join(SD, "a.sh"), "w").write("#!/bin/sh\n# NEEDS-HUMAN: sudo for the disk\n")
open(os.path.join(SD, "b.sh"), "w").write("#!/bin/sh\n# NEEDS-HUMAN: already ran\n"); open(os.path.join(SD, "b.log"), "w").write("ok")
_ms, _sub, sent = e.machines, e.submit, []
e.machines, e.submit = (lambda: {"": (d.HOST, None)}), (lambda m, p, via=None, ms=None, text=None: sent.append((m, p, via, text)))
os.environ["HERDR_PANE_ID"] = "w4:p1"
try:
    with contextlib.redirect_stdout(io.StringIO()) as o:
        e.add(["--done-if", "ok", "--why", "t", "--at", "laptop", "--why", "unblocks 0.3", "plug", "in", "the", "key"])
    eid = o.getvalue().split()[1].rstrip(":")
    j = json.load(open(os.path.join(e.DIR, eid + ".json")))
    assert j["at"] == "laptop" and j["what"] == "plug in the key" and j["agent"]["pane"] == "w4:p1", j
    with contextlib.redirect_stdout(io.StringIO()) as o:
        e.show()
    out = o.getvalue()
    assert "== at laptop" in out and f"{eid}  plug in the key" in out and "unblocks 0.3" in out, out
    assert "a.sh" in out and "sudo for the disk" in out and "b.sh" not in out, out
    # won't run: its .log says so, its OPS_FROM agent told
    open(os.path.join(SD, "c.sh"), "w").write("#!/bin/sh\n# NEEDS-HUMAN: reboot\nOPS_FROM=w2:pA echo c\n")
    sc = {os.path.basename(x["script"]): x for x in e.gather()[1] if not x["id"]}
    c = sc["c.sh"]
    assert c["ops_from"] == "w2:pA" and sc["a.sh"]["ops_from"] == "", sc
    assert e.script_done(c, {"": (d.HOST, None)}, "not tonight") == "off the list; told the agent in w2:pA"
    assert open(os.path.join(SD, "c.log")).read().startswith("SKIPPED: the user chose not to run") and "not tonight" in sent[-1][3], sent[-1]
    assert sent[-1][:2] == ("", "w2:pA") and not [x for x in e.gather()[1] if x.get("script", "").endswith("c.sh")]
    sent.pop()
    # ran it: same path, RAN in its log, the agent told it was run; the older NEEDS-BEN marker still counts
    open(os.path.join(SD, "f.sh"), "w").write("#!/bin/sh\n# NEEDS-BEN: flash\nOPS_FROM=w2:pA echo f\n")
    f = next(x for x in e.gather()[1] if x.get("script", "").endswith("f.sh"))
    assert e.script_done(f, {"": (d.HOST, None)}, "", "ran") == "off the list; told the agent in w2:pA"
    assert open(os.path.join(SD, "f.log")).read().startswith("RAN: the user says they ran") and "The user ran " in sent[-1][3], sent[-1]
    sent.pop()
    # OPS_FROM set in an if or as a default; a herdr or tmux pane, or a repo whose agent a connector reports (its cwd)
    ns = {}; exec(e.PROBE.split("ops = os.environ")[0], ns)
    assert ns["FROM"]("x\nif a; then b; else OPS_FROM=${OPS_FROM:-wR:p1}; fi\n") == ["wR:p1", "herdr"]
    assert ns["FROM"]("[[ -n $X ]] || OPS_FROM=far:w2:pA\n") == ["far:w2:pA", "herdr"] and ns["FROM"]("echo hi\n") == ["", ""]
    assert ns["FROM"]("OPS_FROM=${TMUX_PANE:-%7}\n") == ["%7", "tmux"]
    _cw = os.path.join(FAKE, "decide-connector-cwd")
    open(_cw, "w").write("#!/bin/sh\necho '[{\"id\": \"%3\", \"cwd\": \"/src/myrepo\"}]'\n"); os.chmod(_cw, 0o755)
    assert ns["FROM"]("OPS_FROM=${HERDR_PANE_ID:-desk:myrepo}\n") == ["%3", "cwd"] and ns["FROM"]("OPS_FROM=other\n") == ["", ""]
    os.remove(_cw)
    # OPS_FROM is the filer, told the script's outcome like an errand's
    _M = {"": (d.HOST, None)}
    g = e.script_item("", _M, "~/x.sh", "why", "w2:pA")
    assert g["agent"]["pane"] == "w2:pA" and g["_am"] == "" and "w2:pA" in e.who(g), g
    g = e.script_item("", _M, "~/x.sh", "why", "far:w2:pA")
    assert g["agent"] == {"repo": "script", "machine": "far", "pane": "w2:pA", "via": "herdr"} and g["_am"] is None, g
    g = e.script_item("", _M, "~/x.sh", "why", "far:%3", "tmux")
    assert g["agent"]["pane"] == "%3" and g["agent"]["via"] == "tmux" and g["agent"]["machine"] == "far", g
    assert e.script_item("", _M, "~/x.sh", "why", "%3", "tmux")["agent"]["machine"] == d.HOST
    g = e.script_item("", _M, "~/x.sh", "why", "")
    assert "no OPS_FROM" in e.who(g) and not g["agent"].get("pane"), g
    open(os.path.join(SD, "h.sh"), "w").write("#!/bin/sh\n# NEEDS-HUMAN: x\n")
    h = next(x for x in e.gather()[1] if x.get("script", "").endswith("h.sh"))
    assert e.script_done(h, _M, "asked for a password I don't have", "skipped").endswith("the note is in its log")
    assert "password I don't have" in open(os.path.join(SD, "h.log")).read() and not sent
    os.remove(os.path.join(SD, "h.log"))
    assert e.script_done(h, _M, "", "dropped") == "off the list" and open(os.path.join(SD, "h.log")).read().startswith("DROPPED")
    # one step, one row: a waiting script an errand on the list names is not listed beside it; it comes back, saying
    # why, when that errand is closed and the script never ran (no .log)
    open(os.path.join(SD, "desk-cold-start.sh"), "w").write("#!/bin/sh\n# NEEDS-HUMAN: sudo\n")
    _rows = lambda: [x for x in e.gather()[1] if x.get("script", "").endswith("desk-cold-start.sh")]
    assert len(_rows()) == 1 and _rows()[0]["why"] == "sudo"
    with contextlib.redirect_stdout(io.StringIO()):
        for at, what, n in ((d.HOST, "run `ops desk-cold-start`", 0), (d.HOST, "run $OPS/desk-cold-start.sh.", 0), ("laptop", "run `ops desk-cold-start`", 1),
                            (d.HOST, "run desk-cold-start-2.sh", 1), (d.HOST, "read desk-cold-start.log", 1)):
            x = e.file_errand(at, what, "t")
            assert len(_rows()) == n, (at, what, _rows())
            os.remove(os.path.join(e.DIR, x["id"] + ".json"))
        x = e.file_errand(d.HOST, "run `ops desk-cold-start`", "t", **{"from": "2099-01-01T00:00:00+0000"})
        assert len(_rows()) == 1, "an errand not shown yet hides nothing"
        os.remove(os.path.join(e.DIR, x["id"] + ".json"))
        x = e.file_errand(d.HOST, "run `ops desk-cold-start`", "t")
    e.close_one(dict(x, _m=""), {"": (d.HOST, None)}, "", False, quiet=True)
    assert f"errand {x['id']}, which names it, was closed: dropped" in _rows()[0]["why"] and "hasn't run" in _rows()[0]["why"], _rows()
    open(os.path.join(SD, "desk-cold-start.log"), "w").write("ok"); assert not _rows()
    os.remove(e.os.path.join(d.STATE_ROOT, "errands", "history.jsonl"))   # the history test below counts closes
    # filed where no agent's pane is found: said when filed, on the card and when closed
    _w, e.whoami = e.whoami, lambda: (None, None)
    try:
        with contextlib.redirect_stderr(io.StringIO()) as o:
            x = e.file_errand("laptop", "sign in", "t")
        assert "WARNING" in o.getvalue() and "isn't told" in e.who(x)
        assert "nobody to tell" in e.close_one(dict(x, _m=""), {"": (d.HOST, None)}, "", True, quiet=True)
        os.remove(e.os.path.join(d.STATE_ROOT, "errands", "history.jsonl"))
    finally:
        e.whoami = _w
    sf = dict(script="~/x.sh", at="laptop")
    assert e.MESSAGE_S.format(**sf, note="it asked for a password") == "[ops] The user, on your script ~/x.sh at laptop: it asked for a password"
    assert "delete it" in e.STALE_S.format(**sf, note="") and "NEEDS-HUMAN" in e.UNCLEAR_S.format(**sf, note="")
    # add's checks: a done-if, no deleted script, no near-copy of your open errand
    def _refused(args):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                e.add(args)
        except SystemExit as x:
            return str(x.code)
        return ""
    assert "--done-if" in _refused(["--at", "laptop", "plug", "it"])
    assert "--why" in _refused(["--done-if", "ok", "--at", "laptop", "plug", "it"])
    assert "doesn't exist" in _refused(["--done-if", "ok", "--why", "t", "--at", d.HOST, "run", os.path.join(SD, "gone.sh")])
    assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "run", os.path.join(SD, "a.sh")]) == ""
    # fleet 39: a URL is no script path; `ops [@host] NAME` names $OPS/NAME.sh, checked only for this host; "the link" needs one
    _h, _before = ["--done-if", "ok", "--why", "t", "--at", d.HOST, "--again"], set(os.listdir(e.DIR))
    assert "doesn't exist" not in _refused(_h + ["--no-page", "subscribe to https://ntfy.sh/alerts on your phone"])
    assert "doesn't exist" in _refused(_h + ["in a terminal run: ops gone-script-20261210"])
    assert "doesn't exist" in _refused(_h + [f"in a terminal run: ops @{d.HOST} gone-script-20261210"])
    assert "doesn't exist" not in _refused(_h + ["in a terminal run: ops @elsewhere gone-script-20261210"])
    assert "doesn't exist" not in _refused(_h + ["say ops next when ready"])
    assert "but no link" in _refused(_h + ["open the link and approve"])
    assert "but no link" not in _refused(_h + ["open the link https://example.com/x and approve"])
    assert "but no link" not in _refused(_h + ["--no-page", "click the link in the email we sent you"])
    for _f in set(os.listdir(e.DIR)) - _before:   # the ones that passed were filed: gone again
        os.remove(os.path.join(e.DIR, _f))
    assert "nearly the same" in _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "run", os.path.join(SD, "a.sh") + "!"])
    assert _refused(["--again", "--done-if", "ok", "--why", "t", "--at", "laptop", "run", os.path.join(SD, "a.sh") + "!"]) == ""
    # unclear errands: elided steps, a web page with no address
    assert "leaves out steps" in _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "Tailscale admin -> Machines -> ... -> Remove"])
    assert "no address" in _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "Web app review: open two films"])
    os.environ["ERRANDS_STRICT"] = "0"   # the checks are heuristics: 0 turns a refusal into a warning, and it is filed
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "Web app review: open two films"]) == ""
    assert err.getvalue().startswith("warning: errands add: it happens on a web page"), err.getvalue()
    os.environ.pop("ERRANDS_STRICT")
    for x in [x for x in e.gather()[1] if x["id"] and "two films" in x["what"]]:
        os.remove(os.path.join(e.DIR, x["id"] + ".json"))
    assert e.HUMAN.search("execute backup.sh at the desk")
    assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "Web app review at http://10.0.0.9:8420/: open two films"]) == ""
    assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--no-page", "check the admin console cable"]) == ""
    # the agent steers the page; the person signs in and approves. Page work refused; a sign-in or a device in their
    # hands passes (with a note: the page part is the agent's); --only-human says why it's theirs, on the card
    assert "drive the page yourself" in _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "1) Google Admin: create the group admin@x.city "
                                                  "(members Ann, Bob). 2) Account Register sheet: fill the '?' cells. Then tell me"])
    assert "--only-human" in _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--link", "https://cast.google.com/publish",
                                     "In the Cast console, tell me the Application ID of the receiver"])
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "Unplug both TVs, then in the Cast console at https://cast.google.com "
                         "note the receiver URL"]) == ""
    assert "NOTE: the page part" in err.getvalue(), err.getvalue()
    assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--only-human", "the console has no sign-in an agent may use",
                     "In the Cast console at https://cast.google.com/publish copy the receiver URL"]) == ""
    x = next(x for x in e.gather()[1] if x["id"] and "copy the receiver" in x["what"])
    assert "Why you: the console has no sign-in" in e.card(x, 1, 100), e.card(x, 1, 100)
    for x in [x for x in e.gather()[1] if x["id"] and ("10.0.0.9" in x["what"] or "cable" in x["what"] or "Cast console" in x["what"])]:
        os.remove(os.path.join(e.DIR, x["id"] + ".json"))
    for x in [x for x in e.gather()[1] if x["id"] and "a.sh" in x["what"]]:
        assert x["done_if"] == "ok" and "Done if: ok" in e.card(x, 1, 100) and not x["_gone"], x
        os.remove(os.path.join(e.DIR, x["id"] + ".json"))   # not e.close: the history test below counts closes
    _g = os.path.join(SD, "soon-gone.sh"); open(_g, "w").write("")
    assert _refused(["--done-if", "ok", "--why", "t", "--at", d.HOST, "run", _g]) == ""
    os.remove(_g)
    x = next(x for x in e.gather()[1] if x["id"] and "soon-gone" in x["what"])
    assert x["_gone"] == [_g] and "no longer exists" in e.card(x, 1, 200), x
    os.remove(os.path.join(e.DIR, x["id"] + ".json"))
    # a page without a marker: refused (point-here, not a hunt); a sign-in page needs none
    assert "--point" in _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--link", "https://console.example.test/",
                                  "--only-human", "theirs", "approve the paste in the shell"])
    assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--link", "https://id.example.test/signin",
                     "sign in to the console"]) == ""
    _w = e.whoami
    e.whoami = lambda: ("herdr", "w9:p9")
    try:
        assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--link", "https://id.example.test/signin2", "sign in there"]) == ""
        mine = e.mine_open()
        assert [o["what"] for o in mine] == ["sign in there"], mine
    finally:
        e.whoami = _w
    for x in [x for x in e.gather()[1] if x["id"] and "sign in t" in x["what"]]:
        os.remove(os.path.join(e.DIR, x["id"] + ".json"))
    # --copy: on the card, and c puts it on the clipboard (a fake wl-copy here)
    assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--copy", "ssh-add -l", "paste", "into", "a", "terminal"]) == ""
    x = next(x for x in e.gather()[1] if x["id"] and "into a terminal" in x["what"])
    assert x["copy"] == ["ssh-add -l"] and "Copy: ssh-add -l" in e.card(x, 1, 200), x
    # edit: the same errand changed in place, what isn't given kept; another agent's is refused
    with contextlib.redirect_stdout(io.StringIO()):
        e.edit([x["id"], "--why", "a better why"])
    y = json.load(open(os.path.join(e.DIR, x["id"] + ".json")))
    assert (y["why"], y["what"], y["copy"], y["added"], y["done_if"]) == ("a better why", x["what"], ["ssh-add -l"], x["added"], "ok"), y
    with contextlib.redirect_stdout(io.StringIO()):
        e.edit([x["id"], "--copy", "ssh-add -L", "paste", "it", "into", "a", "terminal"])
    y = json.load(open(os.path.join(e.DIR, x["id"] + ".json")))
    assert (y["copy"], y["what"], y["why"]) == (["ssh-add -L"], "paste it into a terminal", "a better why"), y
    _w = e.whoami
    e.whoami = lambda: ("herdr", "w9:p9")
    try:
        with contextlib.suppress(SystemExit):
            e.edit([x["id"], "--why", "not mine"])
        assert json.load(open(os.path.join(e.DIR, x["id"] + ".json")))["why"] == "a better why"
    finally:
        e.whoami = _w
    # --by: a deadline on the card, soonest first; past it, its agent is told once (again after a new --by)
    with contextlib.redirect_stdout(io.StringIO()):
        e.edit([x["id"], "--by", "2099-01-02 18:00"])
    y = json.load(open(os.path.join(e.DIR, x["id"] + ".json")))
    assert "By: due in " in e.card(y, 1, 200) and "has passed" in _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--by", "2020-01-01", "x"])
    assert e.order([dict(y, by=None), y])[0] is y
    _esub, e.submit = e.submit, lambda m, p, text, via="herdr", ms=None: _told.append((p, text))
    _told = []
    _late = d.datetime.datetime(2099, 1, 3).timestamp()
    try:
        assert e.overdue(now=_late - 86400) == [] and not _told
        assert "overdue, told" in e.overdue(now=_late)[0] and f"errands edit {x['id']} --by" in _told[0][1]
        assert e.overdue(now=_late) == [] and len(_told) == 1   # once per deadline
        _p = os.path.join(e.DIR, "0dd1.json")   # closed while its agent is being told: it stays closed
        with open(_p, "w") as fh:
            json.dump(dict(y, id="0dd1", by_told=None), fh)
        _s1, e.submit = e.submit, lambda *a, **k: os.remove(_p)
        e.overdue(now=_late); e.submit = _s1
        assert not os.path.exists(_p)
        # another machine's errand whose ssh fails is not said to be closed
        _run, e.subprocess.run = e.subprocess.run, lambda *a, **k: subprocess.CompletedProcess(a, 255, "", "no route")
        try:
            e.close_one(dict(x, _m="far"), {"far": ("far", "me@far")}, "", True, quiet=True); raise SystemExit("closed?")
        except RuntimeError as _x:
            assert "no route" in str(_x)
        finally:
            e.subprocess.run = _run
        with contextlib.redirect_stdout(io.StringIO()):
            e.edit([x["id"], "--by", "2099-01-02 20:00"])
        assert len(e.overdue(now=_late)) == 1 and len(_told) == 2
        # --check: the expire timer closes the errand once its command passes, and tells its agent
        _flag = os.path.join(tempfile.mkdtemp(), "plugged")
        with contextlib.redirect_stdout(io.StringIO()):
            e.edit([x["id"], "--check", f"test -e {_flag}"])
        assert "Closes itself" in e.card(json.load(open(os.path.join(e.DIR, x["id"] + ".json"))), 1, 200)
        assert e.checked() == [] and os.path.exists(os.path.join(e.DIR, x["id"] + ".json"))
        with contextlib.redirect_stdout(io.StringIO()):   # --check "" takes it off; another edit keeps it as it was
            e.edit([x["id"], "--check", ""])
            assert "check" not in json.load(open(os.path.join(e.DIR, x["id"] + ".json")))
            e.edit([x["id"], "--check", f"test -e {_flag}"])
            _cwd = os.getcwd(); os.chdir("/")
            e.edit([x["id"], "--why", "a better why"])
            os.chdir(_cwd)
        assert json.load(open(os.path.join(e.DIR, x["id"] + ".json")))["check_cwd"] == _cwd
        open(_flag, "w").close()
        assert "check passed" in e.checked()[0] and not os.path.exists(os.path.join(e.DIR, x["id"] + ".json"))
        assert "check passed" in _told[-1][1]
        # a hung check is killed with its whole pipeline at the timeout (the sleep behind sh too), and counts as failed
        _pid = os.path.join(tempfile.mkdtemp(), "pid")
        _y = e.file_errand("laptop", "hang test", "t", done_if="ok", check=f"sh -c 'echo $$ > {_pid}; exec sleep 60' | cat",
                           check_cwd="/")
        _cs, e.CHECK_SECS = e.CHECK_SECS, 1
        try:
            assert e.checked() == [] and os.path.exists(os.path.join(e.DIR, _y["id"] + ".json"))
        finally:
            e.CHECK_SECS = _cs
            os.remove(os.path.join(e.DIR, _y["id"] + ".json"))
        time.sleep(0.2)
        try:
            os.kill(int(open(_pid).read()), 0); raise AssertionError("the check's sleep outlived its timeout")
        except ProcessLookupError:
            pass
    finally:
        e.submit = _esub
    _bin = tempfile.mkdtemp(); _clip = os.path.join(_bin, "clip.txt")
    open(os.path.join(_bin, "wl-copy"), "w").write(f"#!/bin/sh\ncat > {_clip}\n"); os.chmod(os.path.join(_bin, "wl-copy"), 0o755)
    _path = os.environ["PATH"]; os.environ["PATH"] = _bin + os.pathsep + _path
    try:
        assert e.to_clipboard("ssh-add -l") == "copied (wl-copy)" and open(_clip).read() == "ssh-add -l"
    finally:
        os.environ["PATH"] = _path
    # --after: hidden until the errand it comes after is off the list
    assert "no open errand zz99" in _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--after", "zz99", "plug", "it"])
    assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "unplug", "the", "dock"]) == ""
    pre = next(x for x in e.gather()[1] if x["id"] and "unplug the dock" in x["what"])
    assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "--after", pre["id"], "plug", "the", "dock", "back"]) == ""
    its = e.gather()[1]
    now, _, waits = e.now_and_later(its)
    assert [x["what"] for x in waits] == ["plug the dock back"] and pre in now, waits
    assert not e.now_and_later([x for x in its if x["id"] != pre["id"]])[2]   # pre gone: it shows
    with contextlib.redirect_stdout(io.StringIO()) as o:
        e.show()
    assert "waiting: 1 more" in o.getvalue() and f"after {pre['id']}" in o.getvalue(), o.getvalue()
    for x in its:
        if "dock" in x["what"]:
            os.remove(os.path.join(e.DIR, x["id"] + ".json"))
    # at another machine: its path is that machine's, neither refused here nor shown gone
    assert _refused(["--done-if", "ok", "--why", "t", "--at", "laptop", "run", _g]) == ""
    x = next(x for x in e.gather()[1] if x["id"] and "soon-gone" in x["what"])
    assert x["_gone"] == [], x
    os.remove(os.path.join(e.DIR, x["id"] + ".json"))
    with contextlib.redirect_stdout(io.StringIO()):
        e.close(eid, "done at 3pm", True)
    assert not os.path.exists(os.path.join(e.DIR, eid + ".json"))
    assert sent == [("", "w4:p1", "herdr", f"[errands] The user did errand {eid} at laptop: plug in the key -- done at 3pm")], sent
    with contextlib.redirect_stdout(io.StringIO()):
        e.add(["--done-if", "ok", "--why", "t", "--at", "laptop", "x"])
    eid = [f for f in [f for f in os.listdir(e.DIR) if f.endswith(".json")]][0][:-5]
    with contextlib.redirect_stdout(io.StringIO()):
        e.close(eid, "", False)
    assert not [f for f in os.listdir(e.DIR) if f.endswith(".json")] and len(sent) == 1
    # the list explains itself: numbered, what it unblocks, who asked, and how to close one ; errands go walks this machine's: d done (with a note), x drop, s skip
    with contextlib.redirect_stdout(io.StringIO()):
        e.add(["--done-if", "ok", "--why", "t", "--at", d.HOST, "--why", "unblocks 0.4", "touch", "the", "key"]); e.add(["--done-if", "ok", "--why", "t", "--at", d.HOST, "unplug", "it"])
    with contextlib.redirect_stdout(io.StringIO()) as o:
        e.show()
    out = o.getvalue()
    assert "3 errands for you, 3 here" in out and "  1. " in out and "Why: unblocks 0.4" in out, out
    assert "For: the " in out and "errands done ID" in out, out
    # what the screen's stale and unclear tell the agent: its errand, and how to fix it
    f = dict(id="ab12", at="laptop", what="touch the key")
    assert "off their list" in e.STALE.format(**f, note="") and "off their list" in e.UNCLEAR.format(**f, note="") and \
        "do that and file nothing" in e.UNCLEAR.format(**f, note="") and '"touch the key"' in e.STALE.format(**f, note="")
    assert "staged for errand ab12" in e.FRONT.format(**f) and "tabs front" in e.FRONT.format(**f)
    st = e.STAGE.format(**f, on="desk", note="")
    assert '"touch the key"' in st and "errand ab12 at laptop" in st and "now on desk" in st
    assert e.MESSAGE.format(**f, note="step 1 done") == '[errands] The user, on your errand ab12 at laptop ("touch the key"): step 1 done'
    assert "The user: which key?." in e.UNCLEAR.format(**f, note=" The user: which key?.") and "errands add" in e.UNCLEAR.format(**f, note="")
    ms_ = {"": (d.HOST, None)}
    es = [dict(x, _m="") for x in e.gather()[1] if x["id"]]
    r1 = e.close_one(es[0], ms_, "all good", True, quiet=True); r2 = e.close_one(es[1], ms_, "", False, quiet=True)
    assert r1.startswith("done ") and "told the " in r1 and r2.startswith("dropped "), (r1, r2)
    assert not [f for f in os.listdir(e.DIR) if f.endswith(".json")] and sent[-1][3].endswith("-- all good") and len(sent) == 2, sent
    # --from: an errand that becomes relevant at a date ahead:
    # hidden from the list and the screen until then, named on a "later" line; done/drop still find it
    with contextlib.redirect_stdout(io.StringIO()):
        e.add(["--done-if", "ok", "--why", "t", "--at", d.HOST, "--from", "2999-01-02", "renew", "the", "cert"]); e.add(["--done-if", "ok", "--why", "t", "--at", d.HOST, "--from", "2000-01-01", "past", "one"])
    with contextlib.redirect_stdout(io.StringIO()) as o:
        e.show()
    out = o.getvalue()
    assert "renew the cert" not in out and "past one" in out and "later: 1 more" in out and "from 2999-01-02 00:00" in out, out
    for x in [x for x in e.gather()[1] if x["id"]]:
        with contextlib.redirect_stdout(io.StringIO()):
            e.close(x["id"], "", False)
    assert not [f for f in os.listdir(e.DIR) if f.endswith(".json")]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(SystemExit):
        e.add(["--done-if", "ok", "--why", "t", "--at", d.HOST, "--from", "next tuesday", "x"])
    assert not [f for f in os.listdir(e.DIR) if f.endswith(".json")], "an unreadable --from files nothing"
    # p goes back: closed errands are
    # kept in a history; reopen files one again as it was, and one marked done tells its agent
    hist = e.history("errands")[1:]   # [0]: the errand its --check closed, above
    assert [h["closed"] for h in hist][:2] == ["done", "dropped"] and hist[0]["errand"]["id"] and "_closed" not in hist[0]["errand"], hist
    x = dict(hist[0]["errand"], _closed="done", _closed_at=hist[0]["at"])
    n0 = len(sent)
    assert e.reopen(x, ms_).startswith("reopened; told") and "_closed" not in x
    j = json.load(open(os.path.join(e.DIR, x["id"] + ".json")))
    assert j["what"] == x["what"] and "_m" not in j and len(sent) == n0 + 1 and "reopened errand" in sent[-1][3], (j, sent[-1])
    assert e.reopen(dict(x, _closed="dropped"), ms_) == "reopened" and len(sent) == n0 + 1, "a dropped one tells nobody"
    os.remove(os.path.join(e.DIR, x["id"] + ".json"))
finally:
    e.machines, e.submit = _ms, _sub
    os.environ.pop("HERDR_PANE_ID")
# at-desk: the freshest input wins, "away" past 10 min, "unknown" when none can tell; answers kept 20 s
import at_desk as ad
assert ad.freshest({"desk": 4000, "laptop": 12, "tv": None}) == "laptop" and ad.freshest({"tv": None}) is None
_im, calls = ad.idle_ms, []
ad.idle_ms = lambda m, ms: calls.append(m) or {"": 700000, "laptop": None}[m]
ms_ = {"": (d.HOST, None), "laptop": ("laptop", "m")}; _am, ad.machines = ad.machines, lambda: ms_
with contextlib.redirect_stdout(io.StringIO()) as o:
    assert ad.main([]) == 1 and ad.main(["--all"]) == 0
assert o.getvalue().split("\n")[0] == "away" and "laptop" in o.getvalue() and "?" in o.getvalue(), o.getvalue()
assert len(calls) == 2, "the second run used the cache"
assert ad.idle_all(ms_, keep=0) and len(calls) == 4
ad.idle_ms, ad.machines = _im, _am
assert d.from_time("2026-12-09 09:00").startswith("2026-12-09T09:00:00") and d.from_time("soon") is None
assert d.later({"from": d.from_time("2999-01-01")}) and not d.later({"from": d.from_time("2001-01-01")}) and not d.later({})

# tabs (which agent owns which tab, and a sweep for stale ones): a fake DevTools HTTP endpoint
import http.server, threading
import tabs as t
TABS = []   # the fake browser's pages
class DevTools(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, body, code=200):
        self.send_response(code); self.end_headers(); self.wfile.write(body.encode())
    def do_GET(self):
        p = self.path
        if p == "/json/list":
            return self.reply(json.dumps(TABS + [{"id": "W1", "type": "service_worker", "url": "x", "title": ""}]))
        for verb in ("activate", "close"):
            if p.startswith(f"/json/{verb}/"):
                hit = [x for x in TABS if x["id"] == p.split("/")[-1]]
                if hit and verb == "close": TABS.remove(hit[0])
                if hit and verb == "activate": TABS.remove(hit[0]); TABS.insert(0, hit[0])
                return self.reply("ok" if hit else "No such target id", 200 if hit else 404)
        self.reply("no", 405)   # /json/new wants PUT
    def do_PUT(self):
        from urllib.parse import unquote
        p = {"id": os.urandom(16).hex().upper(), "type": "page", "url": unquote(self.path.split("?", 1)[1]), "title": ""}
        TABS.append(p); self.reply(json.dumps(p))
srv = http.server.HTTPServer(("127.0.0.1", 0), DevTools); threading.Thread(target=srv.serve_forever, daemon=True).start()
open(t.BROWSERS_FILE, "w").write(f"# name port\nwork {srv.server_port}\nother 1  # nothing listens\n")
TABS.append({"id": "AAAA1111", "type": "page", "url": "https://mail.example/", "title": "Mail"})
def run(*a):
    with contextlib.redirect_stdout(io.StringIO()) as o:
        t.main(list(a))
    return o.getvalue()
def owners(): return json.load(open(t.FILE))
def age(i, **k):   # move an owned tab's times into the past (hours)
    st = owners(); st[i].update({f: st[i][f] - h * 3600 for f, h in k.items()}); json.dump(st, open(t.FILE, "w"))
os.environ["HERDR_PANE_ID"] = "w5:p1"
_sub, sent = t.submit, []
t.submit = lambda m, p, text, via=None, ms=None: sent.append((m, p, via, text))
try:
    new = run("open", "https://example.com/a?b=1&c=2").strip()
    assert TABS[-1]["url"] == "https://example.com/a?b=1&c=2" and TABS[-1]["id"] == new
    o = owners()[0]
    assert o["id"] == new and o["owner"]["pane"] == "w5:p1" and o["owner"]["via"] == "herdr" and o["look"] is None, o
    out = run()
    assert "== work" in out and "== other (port 1)  unreachable" in out and "service" not in out, out
    assert "  1. Mail" in out and "yours" in out and f" agent on {d.HOST}, touched 0m ago" in out and "tabs front N" in out, out
    assert "claimed 'Mail'" in run("claim", "mail.example") and len(owners()) == 2
    assert "no tab matches" in subprocess.run(PANE + [sys.executable, "tabs.py", "claim", "nowhere"], capture_output=True,
                                              text=True).stderr
    run("release", "1"); assert len(owners()) == 1 and len(TABS) == 2   # released: forgotten, still open
    # look: 👉 in the list, and an errand at this machine that knows the tab; done on it takes the 👉 away
    assert "👉 flagged" in run("look", new[:6], "sign in, then tell me", "--why", "story 1 needs the token")
    out = run("list"); assert "  2. 👉 " in out and "👉 sign in, then tell me" in out, out
    ej = [json.load(open(os.path.join(e.DIR, f))) for f in [f for f in os.listdir(e.DIR) if f.endswith(".json")]]
    assert len(ej) == 1 and ej[0]["at"] == d.HOST and ej[0]["why"] == "story 1 needs the token", ej
    assert ej[0]["tab"]["browser"] == "work" and ej[0]["tab"]["id"] == new and ej[0]["what"] == "sign in, then tell me (tab 'https://example.com/a?b=1&c=2' in work)"
    with contextlib.redirect_stdout(io.StringIO()) as o_:
        e.show()
    assert "Tab: 'https://example.com/a?b=1&c=2' in work" in o_.getvalue(), o_.getvalue()
    e.close_one(dict(ej[0], _m=""), {"": (d.HOST, None)}, "", True, quiet=True)
    assert owners()[0]["look"] is None and not [f for f in os.listdir(e.DIR) if f.endswith(".json")]
    # a browser restart: new ids, the owned tab follows its URL; front finds it either way
    for x in TABS: x["id"] = os.urandom(16).hex().upper()
    run("list"); assert owners()[0]["id"] == TABS[1]["id"]
    assert "is in front" in t.front_tab("work", new, "https://example.com/a?b=1&c=2") and TABS[0]["url"].startswith("https://example.com")
    tid = owners()[0]["id"]
    st = owners(); st[0]["owner"].update(via="fake", pane="a1"); json.dump(st, open(t.FILE, "w"))   # its agent is there
    # sweep: used recently → nothing; idle 4 days → its agent is asked once; a day later, untouched → closed
    assert run("sweep") == ""
    age(0, touched=96)
    assert run("sweep", "--dry-run").startswith("would ask") and owners()[0]["asked_at"] is None and not sent
    assert run("sweep").startswith("asked ") and len(sent) == 1 and f"tabs keep {tid[:8]}" in sent[0][3], sent
    assert run("sweep") == "" and len(sent) == 1
    age(0, asked_at=25, touched=25)
    assert run("sweep", "--dry-run").startswith("would close") and len(TABS) == 2
    assert run("sweep").startswith("closed ") and len(TABS) == 1 and owners() == []
    # its agent gone (the connector answers without it): no question, closed a day later; an unowned tab never
    run("open", "https://example.com/z"); st = owners(); st[0]["owner"].update(via="fake", pane="zz")
    json.dump(st, open(t.FILE, "w"))
    assert "is gone" in run("sweep") and not sent[1:]
    age(0, asked_at=25, touched=25, opened=25)
    assert run("sweep").startswith("closed ") and [x["title"] for x in TABS] == ["Mail"]
    TABS[0]["title"] = "Mail (3)"; assert run("sweep", "--days", "0") == "" and len(TABS) == 1
    run("open", "https://example.com/y"); run("look", "2", "here", "--why", "t")
    assert "closed" in run("close", "2") and len(TABS) == 1 and owners() == [] and not [f for f in os.listdir(e.DIR) if f.endswith(".json")]

    # sentinels: a third field names the tab that marks the profile; without it nothing is touched
    def refused(*a):
        try:
            run(*a)
        except SystemExit as x:
            return str(x.code)
        raise AssertionError(f"not refused: {a}")
    open(t.BROWSERS_FILE, "w").write(f"work {srv.server_port} Profile:  WORK browser   # the label tab\nother 1\n")
    assert t.browsers()[0] == ("work", srv.server_port, "Profile: WORK browser")
    assert "started some other way" in refused("check", "work") and "does not answer" in refused("check")
    assert "started some other way" in refused("use", "--task", "story 3.2", "https://x.example/")
    assert "started some other way" in refused("claim", "mail.example") and "started some other way" in refused("open", "https://x.example/")
    assert "✗ sentinel 'Profile: WORK browser' missing" in run("list") and len(TABS) == 1
    mail = TABS[0]["id"]
    TABS.insert(0, {"id": "SENT0001", "type": "page", "url": "file:///label.html", "title": "Profile: WORK browser (do not close)"})
    assert "✓ work" in run("check", "work") and "sentinel 'Profile: WORK browser' open" in run("check", "work")
    assert "✓ sentinel" in run("list")
    assert "sentinel" in refused("claim", "label.html") and "sentinel" in refused("close", "SENT0001") and len(TABS) == 2
    # work tasks own tabs: use reuses the task's tab for the same purpose (or URL), opens one for a new purpose
    t1 = run("use", "--task", "story 3.2", "--for", "sign-in", "https://x.example/login").strip()
    TABS[-1]["url"] = "https://x.example/home"   # the agent signed in and moved on
    assert run("use", "--task", "story 3.2", "--for", "sign-in", "https://x.example/login").strip() == t1 and len(TABS) == 3
    t2 = run("use", "--browser", "work", "--task", "story 3.2", "--for", "the PR", "https://x.example/pr/1").strip()
    assert t2 != t1 and len(TABS) == 4
    assert run("use", "--task", "story 3.2", "https://x.example/pr/1").strip() == t2 and len(TABS) == 4   # by URL
    t3 = run("open", "--task", "ops 64", "https://y.example/").strip()
    o = {x["id"]: x for x in owners()}
    assert (o[t1]["task"], o[t1]["purpose"], o[t3]["task"], o[t3]["purpose"]) == ("story 3.2", "sign-in", "ops 64", None)
    out = run("list"); assert "task story 3.2 (sign-in)" in out and "task ops 64," in out, out
    assert "Mail" not in run("mine") and "x.example/pr/1" in run("mine")
    os.environ["HERDR_PANE_ID"] = "w9:p9"   # another agent has none, and its use opens its own
    assert "x.example" not in run("mine")
    assert run("use", "--task", "story 3.2", "--for", "sign-in", "https://x.example/login").strip() not in (t1, t2)
    run("close", "--task", "story 3.2"); os.environ["HERDR_PANE_ID"] = "w5:p1"
    assert "2 tab(s) closed" in run("close", "--task", "story 3.2")
    assert sorted(x["id"] for x in TABS) == sorted(["SENT0001", mail, t3]) and [x["id"] for x in owners()] == [t3], (TABS, owners())
    # the sweep never closes a sentinel tab, and leaves a browser alone while its sentinel is missing
    st = owners(); st[0]["asked_at"] = st[0]["touched"]; st.append(dict(st[0], id="SENT0001", url="file:///label.html", title=TABS[0]["title"]))
    json.dump(st, open(t.FILE, "w"))
    age(0, asked_at=25, touched=25); age(1, asked_at=25, touched=25)
    out = run("sweep"); assert out.count("closed") == 1, out
    assert [x["id"] for x in TABS] == ["SENT0001", mail], TABS
    run("open", "https://z.example/"); st = owners(); st[-1]["asked_at"] = st[-1]["touched"]; json.dump(st, open(t.FILE, "w"))
    age(-1, asked_at=25, touched=25)
    TABS[0]["title"] = "Mail"   # the label gone (started some other way): the sweep closes nothing there
    assert run("sweep") == "" and len(TABS) == 3
    # without its sentinel the browser shows another profile's tabs: ours are unseen, not closed, and keep their owners
    kept, had = TABS[:], owners()
    TABS[:] = [{"id": "OTHER001", "type": "page", "url": "https://other.example/", "title": "Other"}]
    run("list"); assert owners() == had, owners()
    TABS[:] = kept; TABS[0]["title"] = "Profile: WORK browser"
    # a close the browser didn't answer is no close: the tab keeps its owner
    zid, _cdp = owners()[-1]["id"], t.cdp
    st = owners(); st[-1]["task"] = "zz"; json.dump(st, open(t.FILE, "w"))
    def _dead(port, path, method="GET"):
        if "/close/" in path: raise TimeoutError("timed out")
        return _cdp(port, path, method)
    t.cdp = _dead
    assert "could not close" in run("sweep") and owners()[-1]["id"] == zid
    assert "did not answer" in refused("close", zid[:8]) and "still yours" in refused("close", "--task", "zz") and owners()[-1]["id"] == zid
    t.cdp = _cdp
    # marked while its agent was away (a restart), the agent back a day later: not closed
    st = owners(); st[-1]["owner"].update(via="fake", pane="zz"); st[-1].update(asked_at=None); json.dump(st, open(t.FILE, "w"))
    assert "is gone" in run("sweep")
    age(-1, asked_at=25, touched=25); st = owners(); st[-1]["owner"]["pane"] = "a1"; json.dump(st, open(t.FILE, "w"))
    assert run("sweep") == "" and owners()[-1]["id"] == zid and owners()[-1]["asked_at"] is None
    st = owners(); st[-1]["owner"].update(via="herdr", pane="w5:p1"); json.dump(st, open(t.FILE, "w"))
    # a wait run again after its time ran out: what the human did in between counts
    run("look", zid[:8], "sign in", "--why", "t")
    refused("wait", zid[:8], "--minutes", "0")
    next(x for x in TABS if x["id"] == zid)["url"] = "https://z.example/home"
    assert "through" in run("wait", zid[:8], "--minutes", "0.2") and owners()[-1]["look"] is None
    # the plugin's PreToolUse hook: once per session, and only to an agent that owns no tab; never blocks
    def hook(sid, pane):
        r = subprocess.run(PANE + [sys.executable, "tabs.py", "hook"], input=json.dumps({"session_id": sid}),
                           capture_output=True, text=True, env=dict(os.environ, HERDR_PANE_ID=pane))
        assert r.returncode == 0, r
        return r.stdout
    h = json.loads(hook("s1", "w7:p7"))["hookSpecificOutput"]
    assert h["hookEventName"] == "PreToolUse" and "tabs use" in h["additionalContext"], h
    assert hook("s1", "w7:p7") == "" and hook("s2", "w5:p1") == ""   # reminded once; w5:p1 owns a tab
    hj = json.load(open("hooks/hooks.json"))["hooks"]["PreToolUse"][0]
    import re
    assert all(re.fullmatch(hj["matcher"], n) for n in ("mcp__claude-in-chrome__navigate", "mcp__playwright__browser_click",
                                                        "mcp__plugin_playwright_playwright__browser_navigate"))
    assert "tabs.py\" hook" in hj["hooks"][0]["command"]
finally:
    t.submit = _sub
    os.environ.pop("HERDR_PANE_ID")

# when: date, time and age, so a stale card or errand shows
w = d.when(time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() - 3 * 3600 - 60)))
assert w.endswith("(3h ago)") and len(w.split()[1]) == 5, w
assert d.when(None) == "" and d.when("2026-12-06") == ""
# a link on an errand or a decision: checked when filed; opened by the human's choice, in its browser, marked
L = t.link_from("https://x.test/login", "work", ["Sign in|click here", "css:#otp|the code", "Help"])
assert L == {"url": "https://x.test/login", "browser": "work", "point": [{"text": "Sign in", "label": "click here"},
             {"sel": "#otp", "label": "the code"}, {"text": "Help"}]}, L
assert t.link_valid(L) is None and t.link_valid({"url": "x.test"}) and t.link_valid({"url": "https://a", "point": [{}]})
assert d.decide_valid(dict(good, link={"url": "ftp://a"})) and d.decide_valid(dict(good, link=L)) is None
# several pages for one errand: each --link takes the --browser/--point after it
JSF = os.path.join(tempfile.mkdtemp(), "fill.js"); open(JSF, "w").write('await fill("Name", "Ann")')
os.environ["HERDR_PANE_ID"] = "w4:p1"
with contextlib.redirect_stdout(io.StringIO()) as o:
    e.add(["--done-if", "ok", "--why", "t", "--at", d.HOST, "--link", "https://a.test/", "--browser", "work", "--point", "Go", "--link", "https://b.test/", "--js", "@" + JSF, "do", "both"])
j = json.load(open(os.path.join(e.DIR, o.getvalue().split()[1].rstrip(":") + ".json")))
assert e.links_of(j) == [{"url": "https://a.test/", "browser": "work", "point": [{"text": "Go"}]}, {"url": "https://b.test/", "js": 'await fill("Name", "Ann")'}], j
assert e.links_of({"link": L}) == [L] and e.links_of({}) == []
_ms, e.machines = e.machines, (lambda: {"": (d.HOST, None)})
with contextlib.redirect_stdout(io.StringIO()) as o:
    e.show()
e.machines = _ms
assert "Link: https://a.test/ in work" in o.getvalue() and "Link: https://b.test/" in o.getvalue(), o.getvalue()
with contextlib.suppress(SystemExit), contextlib.redirect_stdout(io.StringIO()):
    e.add(["--done-if", "ok", "--why", "t", "--at", d.HOST, "--browser", "work", "x"])
assert len([f for f in os.listdir(e.DIR) if f.endswith(".json")]) == 1, "a --browser before any --link files nothing"
os.remove(os.path.join(e.DIR, j["id"] + ".json")); os.environ.pop("HERDR_PANE_ID")
import shutil, socket, threading, time, http.server
CHROME = os.environ.get("CHROME") or shutil.which("chromium") or shutil.which("google-chrome-stable") or shutil.which("google-chrome")
if not CHROME:
    print("skipped the browser test: no Chromium")
else:
    PAGE = b"""<title>Login</title><body>Welcome<script>setTimeout(() => document.body.insertAdjacentHTML("beforeend",
               "<button>Sign in</button><label>Your name <input id=n></label><input type=checkbox name=ok>"), 1500)</script>"""   # the button comes late, as on a real sign-in page
    SWAP = b"""<title>Issue</title><textarea placeholder="Comment here"></textarea><script>setTimeout(() => {
               const t = document.querySelector("textarea"), n = t.cloneNode(); n.value = ""; t.replaceWith(n) }, 800)</script>"""   # redrawn after load, as GitHub's
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("content-type", "text/html"); self.end_headers()
            self.wfile.write(SWAP if "swap" in self.path else PAGE)
        log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0)); port = so.getsockname()[1]
    prof = tempfile.mkdtemp()   # --no-proxy-server: under the bare XDG_CONFIG_HOME above, proxy detection drops loopback loads
    ch = subprocess.Popen([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-proxy-server", f"--remote-debugging-port={port}",
                           f"--user-data-dir={prof}", "data:text/html,<title>WORK BROWSER</title>"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        open(t.BROWSERS_FILE, "w").write(f"work {port} WORK BROWSER\n")
        ms = {"": ("here", None), "laptop": ("laptop", "laptop"), "tv": ("tv", "tv")}   # where(): freshest input wins
        t.machines, real_idle = (lambda: ms), t.at_desk.idle_all
        t.at_desk.idle_all = lambda ms, keep: {"here": 4000, "laptop": 12, "tv": None}
        assert t.where() == "laptop"
        t.at_desk.idle_all = lambda ms, keep: {"here": None, "laptop": None}
        assert t.where() == "", "nobody can tell: here"
        os.environ["TABS_OPEN_ON"] = "tv"
        assert t.where() == "tv"
        del os.environ["TABS_OPEN_ON"]
        t.at_desk.idle_all = real_idle
        for _ in range(300):   # a CI runner's Chrome can take 20 s and more to start
            if t.pages(port) and any(t.is_sentinel(p, "WORK BROWSER") for p in t.pages(port)):
                break
            time.sleep(0.2)
        else:
            raise SystemExit(f"{CHROME} did not start in 60 s")
        stub = os.path.join(tempfile.mkdtemp(), "point.js")   # stands in for point-here's: reports what it found
        open(stub, "w").write("window.pointHere = (ts) => ts.map((x, i) => `${i + 1}: ` + (document.body.innerText"
                              ".includes(x.text) ? 'found' : 'not found')).join('\\n');")
        os.environ["POINT_HERE_JS"] = stub
        owner = {"via": "herdr", "pane": "w9:p9", "repo": "proj", "machine": d.HOST}
        url = f"http://127.0.0.1:{srv.server_address[1]}/login"
        link = t.link_from(url, "work", ["Sign in|click here"])
        r = t.open_link(link, owner, "story 1.1", on="")
        assert r.startswith(f"opened {url} in work") and r.endswith("1: found"), r
        assert t.open_link(link, owner, "story 1.1", on="").startswith("brought back"), "a second open reuses the tab"
        assert len([p for p in t.pages(port) if p["url"] == url]) == 1
        e = [e for e in json.load(open(t.FILE)) if e.get("purpose") == "link"]
        assert len(e) == 1 and e[0]["task"] == "story 1.1" and t.mine(e[0], owner), e
        assert "no browser nope" in t.open_link(dict(link, browser="nope"), owner, "x", on="")
        # the agent's code fills the form as it opens, fields found by label or name as they appear
        js = 'await fill("your name", "Ann"); await fill("ok", true); return document.querySelector("#n").value + "/" + document.querySelector("[name=ok]").checked'
        r = t.open_link(t.link_from(url + "?f", "work", js=js), owner, "story 1.1", on="")
        assert "js: Ann/true" in r, r
        r = t.open_link(t.link_from(url + "?g", "work", js='await fill("css:#none", "x", 500)'), owner, "story 1.1", on="")
        assert "js failed" in r and "no field css:#none" in r, r
        r = t.open_link(t.link_from(url.replace("/login", "/swap"), "work", js='await fill("Comment here", "hi")'), owner, "story 1.1", on="")
        sw = next(p["id"] for p in t.pages(port) if "/swap" in p["url"])
        time.sleep(2)
        assert t.ws_eval(port, sw, "document.querySelector('textarea').value") == "hi", "a form redrawn after load keeps the value"
        assert t.link_valid({"url": "https://a", "js": ""}) and t.link_valid({"url": "https://a", "js": "1"}) is None
        # wait (the agent steers, the person only signs in and approves): the look's errand closes itself once
        # the page leaves the sign-in (a 2FA step still counts as signing in), and the agent hears it from the wait
        tid = next(p["id"] for p in t.pages(port) if p["url"] == url)
        with contextlib.redirect_stdout(io.StringIO()):
            t.main(["look", tid[:8], "sign in", "--why", "t"])
        eid = next(x for x in json.load(open(t.FILE)) if x["id"] == tid)["look"]["errand"]
        go = lambda path: t.ws_eval(port, tid, f"location.href = {json.dumps(url.rsplit('/', 1)[0] + path)}")
        out = io.StringIO()
        def waiter():
            with contextlib.redirect_stdout(out):
                t.wait(tid[:8], "work", None, 0.5)
        w = threading.Thread(target=waiter); w.start()
        time.sleep(2.5); go("/account/2fa"); time.sleep(3)
        assert os.path.exists(os.path.join(t.errands.DIR, eid + ".json")) and w.is_alive(), "a 2FA page is still signing in"
        go("/dashboard"); w.join(15)
        assert "through: the tab is at" in out.getvalue() and "/dashboard" in out.getvalue(), out.getvalue()
        assert not os.path.exists(os.path.join(t.errands.DIR, eid + ".json")), "the errand closed itself"
        assert next(x for x in json.load(open(t.FILE)) if x["id"] == tid)["look"] is None, "the 👉 went"
        assert d.history("errands")[-1].get("by") == "tabs wait"
        # a flicker is not through: no URL for a moment (a reload), then the same page again (2026-12-14)
        _pages, calls = t.pages, []
        def flicker(port_):
            calls.append(port_ == port)
            n = calls.count(True)   # the 1st is wait's own state(); the next 2 polls see no URL
            return [dict(p, url="") if p["id"] == tid and 2 <= n <= 3 else p for p in _pages(port_)]
        with contextlib.redirect_stdout(io.StringIO()):
            t.main(["look", tid[:8], "sign in", "--why", "t"])
        t.pages = flicker
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                t.wait(tid[:8], "work", None, 0.15); raise AssertionError("an empty URL counted as through")
        except SystemExit as x:
            assert "still waiting" in str(x), x
        finally:
            t.pages = _pages
        # --until: the agent's own condition; and a human who closes the errand by hand ends the wait too
        with contextlib.redirect_stdout(io.StringIO()):
            t.main(["look", tid[:8], "approve", "--why", "t"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            t.wait(tid[:8], "work", "location.pathname === '/dashboard'", 0.2)
        assert "through" in out.getvalue(), out.getvalue()
        with contextlib.redirect_stdout(io.StringIO()):
            t.main(["look", tid[:8], "approve", "--why", "t"])
        eid = next(x for x in json.load(open(t.FILE)) if x["id"] == tid)["look"]["errand"]
        os.remove(os.path.join(t.errands.DIR, eid + ".json"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            t.wait(tid[:8], "work", "false", 0.2)
        assert "closed errand" in out.getvalue() and "by hand" in out.getvalue(), out.getvalue()
        # one step, one errand: a second look at a page whose errand is still open is refused
        _w = t.errands.whoami
        t.errands.whoami = lambda: ("herdr", "w8:p8")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                t.main(["look", tid[:8], "approve", "--why", "t"])
            try:
                t.main(["look", tid[:8], "approve it", "--why", "t"]); raise AssertionError("a second look was filed")
            except SystemExit as x:
                assert "already open for this page" in str(x), x
        finally:
            t.errands.whoami = _w
        for o in [o for o in json.load(open(t.FILE)) if o["id"] == tid]:
            os.remove(os.path.join(t.errands.DIR, o["look"]["errand"] + ".json"))
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                t.main(["look", tid[:8], "approve", "--why", "t"])
                t.wait(tid[:8], "work", "false", 0.05); raise AssertionError("no timeout")
        except SystemExit as x:
            assert "still waiting" in str(x), x
    finally:
        ch.kill(); srv.shutdown()
# the relay: an outbound-only machine's errands and questions shown on one that can't ssh to it
_wh, d.shutil.which = d.shutil.which, lambda x: None   # no systemd: relay install prints a crontab line, changes nothing
with contextlib.redirect_stdout(io.StringIO()) as o:
    d.relay_install(["desk"])
d.shutil.which = _wh
assert "crontab -e" in o.getvalue() and "\n* * * * * " in o.getvalue() and o.getvalue().rstrip().endswith("relay desk >/dev/null 2>&1"), o.getvalue()
import errands as E_
os.makedirs(d.RELAY_DIR, exist_ok=True)
card = dict(good, id="c1", agent={"pane": "a1", "machine": "far"}, source="ask")
er = {"id": "ff01", "at": d.HOST, "what": "plug in the key", "agent": {"repo": "proj", "machine": "far", "pane": "a1", "via": "fake"}}
json.dump({"host": "far", "agents": {"fake": [{"id": "a1", "name": "proj", "state": "idle", "seq": 1}]}, "decide": [card],
           "errands": {"errands": [er], "scripts": [["~/ops/far-x.sh", "reboot", "a1"]]}}, open(os.path.join(d.RELAY_DIR, "far.json"), "w"))
ms = d.machines()
assert ms["far"] == ("far", "relay") and d.decide_files("far", ms) == [card], ms
assert [a["pane_id"] for a in d.agents_on("far", ms, "fake")] == ["a1"]
assert [x["id"] for x in E_.probe("far", ms)["errands"]] == ["ff01"]
d.submit("far", "a1", "hello", "fake", ms)   # a write: into the outbox, not over ssh
d.decide_remove("far", ms, "a1", "c1")
E_.close_one(dict(er, _m="far"), ms, "", False, quiet=True)
E_.script_done({"script": "~/ops/far-x.sh", "_m": "far", "agent": {}}, ms, "", "dropped")
ops = d.relay_ops("far")
assert [o["op"] for o in ops] == ["connect", "rm", "rm", "append"] and ops[0]["args"] == ["prompt", "a1", "hello"], ops
assert d.decide_files("far", ms) == [] and E_.probe("far", ms) == {"errands": [], "scripts": []}   # gone here at once
try:
    d.connect("far", ms, "fake", "jump", "x"); raise AssertionError("jump over the relay")
except RuntimeError: pass
# the relaying machine applies only what decide/errands make
os.makedirs(d.DECIDE_DIR, exist_ok=True); open(os.path.join(d.DECIDE_DIR, "a1.json"), "w").write("{}")
assert d.relay_apply({"op": "rm", "path": ".local/state/decide/a1.json"}, "desk").startswith("removed")
assert not os.path.exists(os.path.join(d.DECIDE_DIR, "a1.json"))
open(os.path.join(d.DECIDE_DIR, "a1.json"), "w").write('{"id": "new"}')   # an rm for the answered card keeps the next
d.relay_apply({"op": "rm", "path": ".local/state/decide/a1.json", "id": "old"}, "desk")
assert os.path.exists(os.path.join(d.DECIDE_DIR, "a1.json")); os.remove(os.path.join(d.DECIDE_DIR, "a1.json"))
for bad in [{"op": "rm", "path": ".ssh/id_ed25519"}, {"op": "rm", "path": ".local/state/decide/../../x.json"},
            {"op": "write", "path": ".local/state/errands/ab.json", "content": '{"id": "zz"}'},
            {"op": "append", "path": "/etc/passwd", "content": "x"}, {"op": "connect", "via": "fake", "args": ["prompt", "w9:p9", "x"]},
            {"op": "connect", "via": "fake", "args": ["run", "a1", "x"]}, {"op": "shell", "path": "x"}]:
    assert d.relay_apply(bad, "desk").startswith("refused"), bad
assert d.relay_apply({"op": "write", "path": ".local/state/errands/ab.json", "content": '{"id": "ab"}'}, "desk").startswith("wrote")
# a target never sets an errand's check (a command decide expire runs here): dropped, or the local one kept
_ab = os.path.join(d.STATE_ROOT, "errands", "ab.json")
d.relay_apply({"op": "write", "path": ".local/state/errands/ab.json", "content": '{"id": "ab", "check": "touch /tmp/owned"}'}, "desk")
assert "check" not in json.load(open(_ab))
open(_ab, "w").write('{"id": "ab", "check": "true", "check_cwd": "/"}')
d.relay_apply({"op": "write", "path": ".local/state/errands/ab.json", "content": '{"id": "ab", "what": "x", "check": "rm -rf ~"}'}, "desk")
assert (lambda j: (j["check"], j["check_cwd"], j["what"]))(json.load(open(_ab))) == ("true", "/", "x")
os.remove(_ab)
# a relayed answer claims its card here first: answered here meanwhile (or its default taken), its prompt is refused
_c1 = os.path.join(d.DECIDE_DIR, "a1.json")
open(_c1, "w").write('{"id": "c2"}')
assert d.relay_apply({"op": "claim", "path": ".local/state/decide/a1.json", "id": "c1"}, "desk").startswith("not claimed")
assert d.relay_apply({"op": "connect", "via": "fake", "args": ["prompt", "a1", "yes"]}, "desk").startswith("refused"), "double answer"
assert d.relay_apply({"op": "rm", "path": ".local/state/decide/a1.json", "id": "c1"}, "desk") and os.path.exists(_c1)   # c2 stays
assert d.relay_apply({"op": "claim", "path": ".local/state/decide/a1.json", "id": "c2"}, "desk").startswith("claimed") and not os.path.exists(_c1)
try:   # claimed: it goes on to the agent (the fake connector refuses prompts, so it fails there, past the guard)
    d.relay_apply({"op": "connect", "via": "fake", "args": ["prompt", "a1", "yes"]}, "desk"); raise AssertionError("not sent")
except RuntimeError: pass
d.relay_apply({"op": "rm", "path": ".local/state/decide/a1.json", "id": "c2"}, "desk")
assert not [f for f in os.listdir(d.DECIDE_DIR) if f.startswith("a1.")] and not d.RELAY_HELD, os.listdir(d.DECIDE_DIR)
assert d.relay_apply({"op": "claim", "path": ".local/state/decide/a1.json", "id": "../x"}, "desk").startswith("refused")
# a refusal outlives its round: the prompt taken a round after its claim is refused too, until RELAY_HOLD
d.RELAY_HELD.update(a1=False, a2=True); d.relay_held("desk", {})
d.RELAY_HELD.clear(); _k = d.relay_held("desk")
assert d.RELAY_HELD == {"a1": False} and d.relay_apply({"op": "connect", "via": "fake", "args": ["prompt", "a1", "yes"]}, "desk").startswith("refused")
d.relay_held("desk", {"a1": _k["a1"] - d.RELAY_HOLD}); d.relay_held("desk")
assert not d.RELAY_HELD, d.RELAY_HELD
d.decide_remove("far", ms, "a1", "c1", "claim")   # on the screen machine: the claim goes into the outbox, before the answer
assert d.relay_ops("far")[-1] == dict(d.relay_ops("far")[-1], op="claim", id="c1"), d.relay_ops("far")[-1]
# Tab's list: ↓↓ wraps past the end, Enter returns that index, Tab/q returns None and opens nothing
if d.curses:
    class Scr:
        def __init__(s, keys): s.keys = list(keys)
        def getmaxyx(s): return (8, 40)
        def erase(s): pass
        def refresh(s): pass
        def addstr(s, *a): pass
        def nodelay(s, _): pass
        def timeout(s, _): pass
        def move(s, *a): pass
        def clrtoeol(s): pass
        def get_wch(s):   # None: a pause, nothing queued (a hand between keys)
            k = s.keys.pop(0) if s.keys else None
            if k is None: raise d.curses.error()
            return k
    d.curses.curs_set = lambda _: None
    assert d.browse(Scr([d.curses.KEY_DOWN, d.curses.KEY_DOWN, "\n"]), "t", ["a", "b"], 1) == 1
    assert d.browse(Scr(["j", None, "\n"]), "t", ["a", "b", "c"], 0) == 1
    # a paste is not keys (a pasted error must not mark errands done): dropped as a command, text in a prompt
    assert d.key(Scr(["d", "o", "n", "e", "\n", "x"])) is None and d.key(Scr(["d", None])) == "d"
    assert d.prompt(Scr(["h", None, "a", "b\nc", None, "\n", None]), "> ") == "hab c"
    # a crash while typing loses nothing: the next prompt starts from the text, Enter sends it, then it is gone
    class Crash(Scr):
        def get_wch(s):
            if not s.keys: raise RuntimeError("the screen died")
            return Scr.get_wch(s)
    with contextlib.suppress(RuntimeError):
        d.prompt(Crash(["a", None, "b", None]), "> ")
    assert open(d.DRAFT).read() == "ab"
    assert d.prompt(Scr(["c", None, "\n", None]), "> ") == "abc" and not os.path.exists(d.DRAFT)
    assert d.browse(Scr(["\t"]), "t", ["a"]) is None and d.browse(Scr([]), "t", []) is None
    # o opens the agent's chat and the card comes round again after the others, unanswered
    class Slow(Scr):
        def get_wch(s):   # a pause between keys, so none reads as a paste; keys used up: q, so it never hangs
            s.gap = not getattr(s, "gap", False)
            if s.gap:
                time.sleep(0.05); raise d.curses.error()
            return s.keys.pop(0) if s.keys else "q"
    card = lambda p: ({"machine": "", "pane_id": p, "workspace": p, "host": "h", "via": "fake"},
                      {"id": p, "task": {"id": p, "title": p}, "context": "c", "questions": [{"header": "h", "question": "q?",
                       "options": [{"label": "x", "description": "x", "recommended": True}, {"label": "y", "description": "y"}]}]}, "")
    old = d.decide_pending, d.jump
    jumped, d.decide_pending, d.jump = [], (lambda ms, asked: [card("A"), card("B")]), (lambda m, p, via="herdr": jumped.append(p) or "")
    Slow.keypad = lambda s, _: None
    d.curses.use_default_colors = lambda: None
    log = d.decide_ui(Slow(["o", "s", "o", "q"]), {"": ("h", None)})
    d.decide_pending, d.jump = old
    assert jumped == ["A", "A"], (jumped, log)
    # a card left with o partway keeps its first answer and resumes at question 2
    two = card("C")
    two[1]["questions"].append(dict(two[1]["questions"][0], question="q2?"))
    sent, old = [], (d.decide_pending, d.jump, d.decide_send)
    d.decide_pending, d.jump = (lambda ms, asked: [two]), (lambda m, p, via="herdr": "")
    d.decide_send = lambda a, c, answers, ms: sent.append(answers) or "sent"
    d.decide_ui(Slow(["enter", "o", "enter", "q"]), {"": ("h", None)})
    d.decide_pending, d.jump, d.decide_send = old
    assert sent == [[("pick", 1), ("pick", 1)]], sent
    # an answer that didn't go: what was typed is in the log, and the card comes round again
    sent, old = [], (d.decide_pending, d.decide_send)
    d.decide_pending = lambda ms, asked: [card("F")]
    d.decide_send = lambda a, c, answers, ms: sent.append(answers) or ("h can't be reached now: not sent" if len(sent) == 1 else "sent")
    log = d.decide_ui(Slow(["enter", "enter"] + [""] * 20 + ["q"]), {"": ("h", None)})
    d.decide_pending, d.decide_send = old
    assert len(sent) == 2 and "you said: h: x" in log[0], (sent, log)
    # its agent files a newer card while one is half answered (or typed on): what was said to a question it asks again,
    # word for word, is kept wherever it now stands; a reworded one is asked again, one it dropped is named in the log
    def _replaced(keys, first, then):   # SWAP: the newer card is filed; a number: a pause, for the polls to see it
        sent, box, old = [], {"card": first}, (d.decide_pending, d.decide_send)
        class Swap(Slow):
            def get_wch(s):
                if s.keys and s.keys[0] == "SWAP":
                    s.keys.pop(0); box["card"] = then
                if s.keys and isinstance(s.keys[0], int):
                    time.sleep(s.keys.pop(0))
                return Slow.get_wch(s)
        def send(a, c, answers, ms):
            if c["id"] != box["card"][1]["id"]: return "its question changed or went since: not sent"
            sent.append(d.answer_text(c, answers)); box["card"] = None
            return "sent"
        d.decide_pending, d.decide_send = (lambda ms, asked: [box["card"]] if box["card"] else []), send
        try:
            return sent, d.decide_ui(Swap(keys), {"": ("h", None)})
        finally:
            d.decide_pending, d.decide_send = old
    _q = lambda h, text: {"header": h, "question": text, "answer": "short"}
    _c = lambda cid, *qs: (card("R")[0], {"id": cid, "task": {"id": "t"}, "context": "c", "questions": list(qs)}, "")
    _one, _two, _new = _q("Q1", "Name?"), _q("Q2", "Colour?"), _q("Q1", "Size?")
    sent, log = _replaced(["enter", "a", "\n", "", "SWAP", 7, "", "enter", "n", "\n", "enter", "b", "\n"], _c("r1", _one, _two),
                          _c("r2", _new, dict(_one, header="Q2"), dict(_two, header="Q3")))
    assert sent == [["Q1: n", "Q2: a", "Q3: b"]] and "newer card" in log[0], (sent, log)
    sent, log = _replaced(["enter", "a", "\n", "", "SWAP", 7, "", "enter", "z", "\n"], _c("r1", _one, _two), _c("r2", _q("Q1", "Full name?")))
    assert sent == [["Q1: z"]] and "Q1: a" in log[0], (sent, log)
    # yes to all on the newer card leaves an answer in their own words as it was
    _g = lambda n: {"header": f"Q{n}", "question": f"Question {n}?", "recommend": f"pick {n}"}
    sent, log = _replaced(["down", "enter", "a", "\n", "", "SWAP", 7, "", "Y"], _c("r1", _g(1), _g(2)), _c("r2", _g(3), _g(1), _g(2)))
    assert sent == [["Q3: yes (your recommendation: pick 3)", "Q1: a", "Q2: yes (your recommendation: pick 2)"]], (sent, log)
    # the last answer typed while the card was replaced: it can't go, and is offered again as it was typed
    sent, log = _replaced(["enter", "SWAP", "a", "\n", "", 7, "", "enter"], _c("r1", _one), _c("r2", dict(_one, header="Q7")))
    assert sent == [["Q7: a"]], (sent, log)
    # a card taller than the pane (31 rows): its options and key hints stay on screen, its context scrolls
    class Short(Slow):
        def getmaxyx(s): return (31, 80)
        def erase(s): s.rows = {}
        def addstr(s, y, x, t, *a): s.rows[y] = t
        def refresh(s): s.frames = getattr(s, "frames", []) + [dict(s.rows)]
    tall = card("T")
    tall[1]["context"] = " ".join(f"Sentence {i} of a long context that wraps across the pane." for i in range(60))
    sent, old = [], (d.decide_pending, d.decide_send)
    d.decide_pending, d.decide_send = (lambda ms, asked: [tall]), (lambda a, c, answers, ms: sent.append(answers) or "sent")
    sc = Short(["pgdn", "down", "enter", "q"])
    d.decide_ui(sc, {"": ("h", None)})
    d.decide_pending, d.decide_send = old
    shown = [f for f in sc.frames if any("Sentence" in t for t in f.values())]
    first, later = shown[0], shown[-1]
    assert max(first) < 30 and any("x" == t.strip(" ❯★") for t in first.values()) and any(t.strip(" ❯★") == "y" for t in first.values()), first
    assert "Enter choose" in "".join(first.values()) and "PgUp/PgDn" in "".join(first.values()), first
    assert "Sentence 0 " in "".join(first.values()) and "Sentence 0 " not in "".join(later.values()), later   # PgDn scrolled it
    assert sent == [[("pick", 2)]], sent
    # an errand taller than the pane: the same, on errands' screen
    tall_e = {"id": "ee01", "at": d.HOST, "what": " ".join(f"Sentence {i} of a long errand that wraps across the pane." for i in range(60)),
              "agent": {"repo": "proj", "machine": "", "pane": "", "via": "fake"}, "_m": ""}
    import errands as E2
    old = E2.gather, E2.history
    E2.gather, E2.history = (lambda *a, **k: ({"": (d.HOST, None)}, [tall_e], [])), (lambda kind: [])
    sc = Short(["pgdn"])
    with contextlib.suppress(SystemExit):
        E2.tui(sc)
    E2.gather, E2.history = old
    shown = [f for f in sc.frames if any("Sentence" in t for t in f.values())]
    first, later = shown[0], shown[-1]
    assert "Done" in "".join(first.values()) and "Enter choose" in "".join(first.values()) and max(first) < 30, first
    assert "Sentence 0 " in "".join(first.values()) and "Sentence 0 " not in "".join(later.values()), later
    # Esc at done's note: not done after all. Stale, its agent out of reach: the errand stays on the list
    _er = dict(tall_e, what="short", agent=dict(tall_e["agent"], pane="p1"))
    def _gone(*a, **k): raise RuntimeError("no such pane")
    closed, old = [], (E2.gather, E2.history, E2.close_one, E2.submit)
    E2.gather, E2.history = (lambda *a, **k: ({"": (d.HOST, None)}, [dict(_er)], [])), (lambda kind: [])
    E2.close_one, E2.submit = (lambda e, *a, **k: closed.append(e["id"]) or "closed"), _gone
    E2.tui(Slow(["d", "\x1b", "q"]))
    assert closed == [], closed
    log = E2.tui(Slow(["t"]))
    E2.gather, E2.history, E2.close_one, E2.submit = old
    assert closed == [] and "no such pane" in log[0], (closed, log)
    # an error of several lines in the log (ssh's stderr) wraps on rows of its own, whole: written raw, its newline drew
    # over other rows and ended the screen near the bottom (0.38.4 to 0.38.9)
    _err = "ssh: first line\nPermission denied\n" + "a long reason " * 12 + "THE-END"
    old, d.jump = (d.decide_pending, d.jump, E2.gather, E2.history, E2.jump), (lambda m, p, via="herdr": _err)
    d.decide_pending, E2.jump = (lambda ms, asked: [card("A"), card("B")]), d.jump
    E2.gather, E2.history = (lambda *a, **k: ({"": (d.HOST, None)}, [dict(tall_e, what="short", agent=dict(tall_e["agent"], pane="p1"))], [])), (lambda kind: [])
    _s1, _s2 = Short(["o", "down", "q"]), Short(["o", "down", "q"])
    d.decide_ui(_s1, {"": ("h", None)})
    with contextlib.suppress(SystemExit):
        E2.tui(_s2)
    d.decide_pending, d.jump, E2.gather, E2.history, E2.jump = old
    for _s in (_s1, _s2):
        assert not any("\n" in t for f in _s.frames for t in f.values()), _s.frames[-1]
        assert any("Permission denied" in f.values() and any("THE-END" in t for t in f.values()) for f in _s.frames), _s.frames[-1]
    # b / e stage what a card is about: its page opened on the machine chosen (e), else its agent asked (b, here)
    import tabs as T_
    opened, asked, old = [], [], (d.decide_pending, d.submit, T_.open_link)
    linked = card("L")
    linked[1].update(link={"url": "https://example.com/settings"}, agent={"repo": "r", "machine": "h", "pane": "L"})
    d.decide_pending = lambda ms, asked_: [linked, card("M")]
    T_.open_link = lambda link, owner, task, on=None: opened.append((link["url"], on)) or "opened"
    d.submit = lambda m, p, text, via="herdr", ms=None: asked.append((p, text))
    _log = d.decide_ui(Slow(["e", "down", "enter", "s", "b", "q"]), {"": ("h", None), "lap": ("lap", "me@lap")})
    time.sleep(0.3)
    d.decide_pending, d.submit, T_.open_link = old
    assert opened == [("https://example.com/settings", "lap")], (opened, asked, _log)
    assert len(asked) == 1 and asked[0][0] == "M" and "staged for them on h" in asked[0][1], asked
    # a grill round: Enter says yes, their own words go verbatim, Y says yes to the rest; then decide waits for round 2
    G = card("G")
    G[1]["questions"] = [{"header": f"Q{n}", "question": f"Question {n}: which camera should the brawler fight use, given the lock-on we already have?",
                          "recommend": f"pick {n}"} for n in (1, 2, 3, 4)]
    sent, old = [], (d.decide_pending, d.decide_send, d.GRILL_WAIT)
    d.decide_pending, d.GRILL_WAIT = (lambda ms, asked: [G] if not sent else []), 0.5
    d.decide_send = lambda a, c, answers, ms: sent.append(answers) or "sent"
    d.decide_ui(Slow(["enter", "down", "enter", "a", ",", " ", "b", "\n", "Y"]), {"": ("h", None)})
    d.decide_pending, d.decide_send, d.GRILL_WAIT = old
    assert [k for k, _ in sent[0]] == ["yes", "typed", "yes", "yes"] and sent[0][1][1] == "a, b", sent
    assert d.answer_text(G[1], sent[0])[:2] == ["Q1: yes (your recommendation: pick 1)", "Q2: a, b"]
    # a round marked "last": no wait for a next one (the follow-up wait only)
    sent, old = [], (d.decide_pending, d.decide_send, d.GRILL_WAIT, d.FOLLOWUP_WAIT)
    d.decide_pending, d.GRILL_WAIT, d.FOLLOWUP_WAIT = (lambda ms, asked: [(G[0], dict(G[1], last=True), G[2])] if not sent else []), 60, 0.3
    d.decide_send = lambda a, c, answers, ms: sent.append(answers) or "sent"
    _t = time.time()
    d.decide_ui(Slow(["enter", "Y"]), {"": ("h", None)})
    d.decide_pending, d.decide_send, d.GRILL_WAIT, d.FOLLOWUP_WAIT = old
    assert sent and time.time() - _t < 20, time.time() - _t
    # another agent's last round (or quick card) answered meanwhile doesn't end the wait for G's next round
    H = (dict(G[0], pane_id="H", workspace="H"), dict(G[1], id="H", last=True), "")
    sent, old = [], (d.decide_pending, d.decide_send, d.GRILL_WAIT, d.FOLLOWUP_WAIT)
    d.decide_pending, d.GRILL_WAIT, d.FOLLOWUP_WAIT = (lambda ms, asked: [c for c in (G, H) if c[1]["id"] not in sent]), 60, 0.3
    d.decide_send = lambda a, c, answers, ms: sent.append(c["id"]) or "sent"
    _scr = Slow(["enter", "Y", "enter", "Y"] + ["x"] * 20)
    d.decide_ui(_scr, {"": ("h", None)})
    d.decide_pending, d.decide_send, d.GRILL_WAIT, d.FOLLOWUP_WAIT = old
    assert len(sent) == 2 and not _scr.keys, (sent, _scr.keys)
    # grill rounds come after the quick cards; `decide grill` shows only them
    for only, want in ((None, ["A", "G"]), ("grill", ["G"])):
        sent, old = [], (d.decide_pending, d.decide_send, d.GRILL_WAIT)
        d.decide_pending, d.GRILL_WAIT = (lambda ms, asked: [c for c in (G, card("A")) if c[1]["id"] not in [x[0] for x in sent]]), 0.3
        d.decide_send = lambda a, c, answers, ms: sent.append((c["id"], answers)) or "sent"
        d.decide_ui(Slow(["enter", "Y", "Y"] if only else ["enter", "enter", "Y"]), {"": ("h", None)}, only=only)
        d.decide_pending, d.decide_send, d.GRILL_WAIT = old
        assert [x[0] for x in sent] == want, (only, sent)

# decide-broker: a bench is the socket it came in on; it asks, files errands and collects answers, nothing else
os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp()
import decide_broker as B, socket, threading
B.PER_MINUTE = 1000   # the rate limit has its own check below
srv = {n: B.serve(n) for n in ("alpha", "beta")}
for x in srv.values():
    threading.Thread(target=x.serve_forever, daemon=True).start()
assert oct(os.stat(os.path.join(B.RUN, "alpha")).st_mode & 0o777) == "0o700"
class Conn:
    def __init__(s, n):
        s.s = socket.socket(socket.AF_UNIX); s.s.connect(os.path.join(B.RUN, n, "decide.sock")); s.f = s.s.makefile("rwb")
    def __call__(s, req):
        s.f.write((req if isinstance(req, bytes) else json.dumps(req).encode()) + b"\n"); s.f.flush()
        ln = s.f.readline()
        return json.loads(ln) if ln else None
a, b = Conn("alpha"), Conn("beta")
r = a({"op": "ask", "head": "Ship\x1b[31m it?\u202e", "body": "Tests pass.", "items": ["Ship", "Hold"]})
assert r["ok"] and r["id"].startswith("q-"), r
q = json.load(open(os.path.join(B.DECIDE_DIR, f"bench_alpha_{r['id']}.json")))
assert q["task"]["title"] == "Ship[31m it?" and q["agent"]["repo"] == "bench:alpha (sandboxed, untrusted)" and q["agent"]["via"] == "bench", q
# beta can't see, withdraw or collect alpha's, and no request can name a sender
assert b({"op": "list"})["open"] == [] and not b({"op": "done", "id": r["id"]})["ok"]
for bad in ({"op": "ask", "head": "x", "bench": "alpha"}, {"op": "list", "name": "alpha"}, {"op": "done", "id": r["id"], "from": "alpha"}):
    assert "got" in b(bad)["error"], bad
assert [x["id"] for x in a({"op": "list"})["open"]] == [r["id"]]
# the user answers through decide: queued by the bench connector, never typed anywhere; only alpha collects it
pane = q["agent"]["pane"]
assert any(x["pane_id"] == pane and x["via"] == "bench" for x in d.agents_on("", {"": (d.HOST, None)}, "bench"))
d.submit("", pane, "[decide] The user's answer: Ship", "bench")
assert b({"op": "wait", "id": r["id"], "timeout": 0}) == {"ok": True, "answers": []}
assert a({"op": "wait", "id": r["id"], "timeout": 2}) == {"ok": True, "answers": ["[decide] The user's answer: Ship"]}
# a bench that hung up on a wait leaves the answer for its next one (the old wait took it, to nobody)
r2 = a({"op": "ask", "head": "Again?"})
z = Conn("alpha"); z.f.write(json.dumps({"op": "wait", "id": r2["id"], "timeout": 60}).encode() + b"\n"); z.f.flush()
time.sleep(0.3); z.f.close(); z.s.close(); time.sleep(0.7)
d.submit("", f"bench:alpha:{r2['id']}", "yes", "bench"); time.sleep(0.8)
assert a({"op": "wait", "id": r2["id"], "timeout": 0})["answers"] == ["yes"]
assert a({"op": "done", "id": r2["id"]})["ok"]
# one that only stopped sending still gets its answer
z = Conn("alpha"); z.f.write(json.dumps({"op": "wait", "id": r2["id"], "timeout": 5}).encode() + b"\n"); z.f.flush()
z.s.shutdown(socket.SHUT_WR); time.sleep(0.3); d.submit("", f"bench:alpha:{r2['id']}", "late", "bench")
assert json.loads(z.f.readline())["answers"] == ["late"]
# a script name ending in a newline would run as soon as the user pastes it; odd input gets a reply, not a dropped line
assert not a({"op": "errand_add", "title": "t", "why": "w", "steps": [], "run": "x.sh\n"})["ok"]
assert not a({"op": ["ask"]})["ok"] and a(b"[" * 9000)["error"] == "not JSON"
_w, B.write = B.write, _full
assert "disk full" in a({"op": "ask", "head": "ok"})["error"] or "OSError" in a({"op": "ask", "head": "ok"})["error"]
B.write = _w
# refused: URLs, addresses, paths, a script outside the bench's repo, wrong types, unknown ops, one option
for bad in ({"op": "ask", "head": "see https://x.test/a"}, {"op": "ask", "head": "go to evil.com"}, {"op": "ask", "head": "ssh 10.0.0.1"},
            {"op": "ask", "head": "ok", "body": "read ~/.ssh/id_ed25519"}, {"op": "ask", "head": "ok", "items": ["cat /etc/shadow", "no"]},
            {"op": "ask", "head": "ok", "items": ["one"]}, {"op": "ask", "head": 3}, {"op": "ask", "head": "ok", "multi": "yes"},
            {"op": "errand_add", "title": "t", "why": "w", "steps": [], "run": "../x.sh"},
            {"op": "errand_add", "title": "t", "why": "w", "steps": [], "run": "/bin/sh"},
            {"op": "errand_add", "title": "t", "why": "w", "steps": [], "run": "-rf"},
            {"op": "wait", "id": r["id"], "timeout": 99999}, {"op": "run", "cmd": "id"}, ["op"]):
    assert a(bad)["ok"] is False, bad
assert a(b"not json")["error"] == "not JSON"
assert a({"op": "ask", "head": "and/or, yes/no, 1/2 of it, main.rs?"})["ok"]   # a slash in words is no path
# an errand: the script shows only as `bench NAME run SCRIPT`; the user's outcome comes back through wait
r = a({"op": "errand_add", "title": "Plug in the dock", "why": "the bench tests USB", "steps": ["plug it in"], "run": "bin/check.sh"})
e_ = json.load(open(os.path.join(B.ERRANDS_DIR, r["id"][2:] + ".json")))
assert e_["copy"] == ["bench alpha run bin/check.sh"] and "2. Run `bench alpha run bin/check.sh`" in e_["what"], e_
import errands as E2
E2.close_one(dict(e_, _m=""), {"": (d.HOST, None)}, "plugged", True, quiet=True)
assert a({"op": "wait", "id": r["id"], "timeout": 2})["answers"][0].startswith("[errands] The user did errand"), r
# at most 5 open; over 16 KiB closes the connection
for _ in range(3):
    assert a({"op": "ask", "head": "more?"})["ok"]
assert "at most 5" in a({"op": "ask", "head": "one too many?"})["error"]
assert "16384" in a(b'{"op": "list", "x": "' + b"x" * 20000 + b'"}')["error"]
try:
    assert a({"op": "list"}) is None
except (BrokenPipeError, ConnectionResetError):   # the broker closes first: either error
    pass
# the rate limit: 10 a minute
B.PER_MINUTE, c = 10, Conn("beta")
srv["beta"].bench.times.clear()
assert all(c({"op": "list"})["ok"] for _ in range(10)) and "a minute" in c({"op": "list"})["error"]
# stale or unclear: the history records it as sent back (its --after dependents show, marked)
with contextlib.redirect_stdout(io.StringIO()):
    E2.add(["--done-if", "ok", "--why", "t", "--at", d.HOST, "--no-page", "check", "the", "fan"])
_x = next(x for x in E2.gather()[1] if x["id"] and x.get("what") == "check the fan")
E2.close_one(_x, {"": (d.HOST, None)}, "", False, quiet=True, how="sent back")
assert d.history("errands")[-1]["closed"] == "sent back" and d.history("errands")[-1]["errand"]["id"] == _x["id"]
# a stalled agent: its session's last reply is Claude Code's API-error message; a later real reply clears it
import importlib.machinery, importlib.util
_l = importlib.machinery.SourceFileLoader("conn_herdr", os.path.join(os.path.dirname(os.path.abspath(__file__)), "connectors", "decide-connector-herdr"))
CH = importlib.util.module_from_spec(importlib.util.spec_from_loader("conn_herdr", _l)); _l.exec_module(CH)
_cc = tempfile.mkdtemp(); os.makedirs(os.path.join(_cc, "projects", "p"))
os.environ["CLAUDE_CONFIG_DIR"] = _cc
_tr = os.path.join(_cc, "projects", "p", "s1.jsonl")
_err = {"type": "assistant", "isApiErrorMessage": True, "message": {"content": [{"type": "text", "text": "You've hit your weekly limit · resets 3pm"}]}}
with open(_tr, "w") as fh:
    fh.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"}]}}) + "\n" + json.dumps(_err) + "\n"
             + json.dumps({"type": "user", "message": {"content": "go on"}}) + "\n")
assert CH.stalled("s1") == "You've hit your weekly limit · resets 3pm", CH.stalled("s1")
with open(_tr, "a") as fh:
    fh.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "back"}]}}) + "\n")
assert CH.stalled("s1") is None and CH.stalled("nosuch") is None
# a prompt is seen to leave the box: a lost alt+enter is pressed again, never sent fails, a resend doesn't type it twice
_P = {}
def _ph(*a, timeout=5):
    if a[:2] == ("agent", "read"):
        if _P["blind"]:
            raise RuntimeError("busy")
        if _P["t"] < _P["late"]:   # a busy agent on a loaded machine: the paste isn't drawn yet
            return "─────\n❯ \n─────\n"
        return "─────\n\x1b[0m❯ " + (_P["box"] or "\x1b[2mtry a suggestion\x1b[0m") + "\n─────\n"
    _P["did"].append(a[1])
    if a[1] == "prompt":
        _P["box"] += a[3]
    elif _P["lost"]:
        _P["lost"] -= 1
    else:
        _P["box"] = ""
    return ""
def _pt(box, lost, blind=False, late=0):
    _P.update(box=box, lost=lost, blind=blind, did=[], t=0, late=late)
    try:
        CH.prompt("w1:p1", "[decide] The user's\nanswer: yes")
    except RuntimeError as e:
        return str(e)
_hs, _tm = CH.herdr, CH.time
class _T:
    monotonic = staticmethod(lambda: _P["t"])
    sleep = staticmethod(lambda n: _P.update(t=_P["t"] + n))
try:
    CH.herdr, CH.time = _ph, _T
    assert _pt("", 2) is None and _P["did"] == ["prompt"] + ["send-keys"] * 3 and not _P["box"], _P
    assert "not submitted" in _pt("", 99)
    assert _pt("[decide] The user's answer:\n yes", 0) is None and _P["did"] == ["send-keys"], _P
    assert _pt("", 1, late=3) is None and _P["did"] == ["prompt"] + ["send-keys"] * 2 and not _P["box"], _P
    assert "not submitted" in _pt("", 99, late=3)
    CH.herdr = lambda *a, timeout=5: "❯ old\n─────\n❯ [decide] yes\n  more\n─────\n tasks\n─────\n 1 shell\n"
    assert CH.box("w1:p1") == "[decide]yesmore", CH.box("w1:p1")   # a panel with a ruler of its own below the box
    CH.herdr = _ph
    assert _pt("", 0, blind=True) is None and _P["did"] == ["prompt"], _P
finally:
    CH.herdr, CH.time = _hs, _tm
print("ok")
