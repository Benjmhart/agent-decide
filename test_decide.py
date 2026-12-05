#!/usr/bin/env python3
"""python3 test_decide.py: the question file's checks, the keys an open AskUserQuestion gets, the hooks installer."""
import json, os, subprocess, sys, tempfile
os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp()
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["PATH"] = os.path.join(HERE, "connectors") + os.pathsep + os.environ["PATH"]   # the connectors shipped here
os.environ.pop("TMUX_PANE", None); os.environ.pop("HERDR_PANE_ID", None)
import decide as d

# the registry: connectors found on PATH, herdr first; machines from the machines file, this machine left out
assert d.connectors()[:2] == ["herdr", "tmux"], d.connectors()
os.makedirs(os.path.join(os.environ["XDG_CONFIG_HOME"], "decide"))
open(os.path.join(os.environ["XDG_CONFIG_HOME"], "decide", "machines"), "w").write(
    f"# name ssh-target\nmicro ben@micro.tail  # the laptop\n{d.HOST} localhost\n\nsurf surf.lan\n")
assert d.machines() == {"": (d.HOST, None), "micro": ("micro", "ben@micro.tail"), "surf": ("surf", "surf.lan")}, d.machines()
# a connector of its own: agents come back in decide's terms, tagged with the connector that reaches them
FAKE = tempfile.mkdtemp()
open(os.path.join(FAKE, "decide-connector-fake"), "w").write(
    "#!/bin/sh\ncase $1 in agents) echo '[{\"id\": \"a1\", \"name\": \"proj\", \"state\": \"blocked\", \"seq\": 3}]';;"
    " whoami) exit 1;; *) exit 1;; esac\n")
os.chmod(os.path.join(FAKE, "decide-connector-fake"), 0o755)
os.environ["PATH"] = FAKE + os.pathsep + os.environ["PATH"]
ag = d.agents_on("", {"": (d.HOST, None)}, "fake")
assert ag == [{"pane_id": "a1", "workspace": "proj", "agent": None, "agent_status": "blocked", "state_change_seq": 3,
               "asked_in_prose": False, "via": "fake", "machine": "", "host": d.HOST}], ag
assert d.whoami() == (None, None)   # no HERDR_PANE_ID, no TMUX_PANE

good = {"task": {"id": "story 0.15", "title": "macOS support"}, "context": "CI is green except one flaky test on macOS. Holding blocks story 0.16, which needs this merged first.",
        "questions": [{"header": "0.15 AC7", "question": "How should 0.15 close?",
                       "options": [{"label": "Merge", "description": "ships today, flaky test to 0.21", "recommended": True},
                                   {"label": "Hold", "description": "clean close, blocks 0.16 a day"}]}]}
assert d.decide_valid(good) is None
assert "task" in d.decide_valid(dict(good, task={"id": "1"}))
assert "context" in d.decide_valid(dict(good, context=" "))
assert "at least one question" in d.decide_valid(dict(good, questions=[]))
assert "options" in d.decide_valid(dict(good, questions=[{"question": "x", "options": []}]))
two = [{"label": "a", "description": "costs one thing here", "recommended": True},
       {"label": "b", "description": "costs another thing", "recommended": True}]
assert "at most one" in d.decide_valid(dict(good, questions=[{"question": "x", "options": two}]))
# Ben 2026-12-04: enough context, a tradeoff per option, a recommendation (or why not)
assert "context" in d.decide_valid(dict(good, context="Too short."))
none = [dict(o, recommended=False) for o in two]
assert "recommend" in d.decide_valid(dict(good, questions=[{"question": "x", "options": none}]))
assert d.decide_valid(dict(good, questions=[{"question": "x", "options": none, "no_recommendation": "taste: Ben's call"}])) is None
assert "tradeoff" in d.decide_valid(dict(good, questions=[{"question": "x", "options": [{"label": "a", "recommended": True}, two[1]]}]))
assert "two" in d.decide_valid(dict(good, questions=[{"question": "x", "options": two[:1]}]))

# decide ask: a pane is needed; a good file lands as <pane>.json with the agent filled in; a bad one exits 1 with why
env = dict(os.environ, HERDR_PANE_ID="w2:p1")
r = subprocess.run([sys.executable, "decide.py", "ask"], input=json.dumps(good), capture_output=True, text=True, env=env)
f = os.path.join(os.environ["XDG_STATE_HOME"], "decide", "w2_p1.json")
w = json.load(open(f))
assert r.returncode == 0 and w["source"] == "ask" and w["agent"]["pane"] == "w2:p1" and w["agent"]["machine"] == d.HOST and w["id"]
r = subprocess.run([sys.executable, "decide.py", "ask"], input='{"task": {}}', capture_output=True, text=True, env=env)
assert r.returncode == 1 and "task needs" in r.stderr
env.pop("HERDR_PANE_ID")
assert subprocess.run([sys.executable, "decide.py", "ask"], input=json.dumps(good), capture_output=True, text=True, env=env).returncode == 1

# the AskUserQuestion hook: pre writes the selector's questions ((Recommended) read off the label), post removes them
env["HERDR_PANE_ID"] = "w3:p2"
ti = {"tool_input": {"questions": [{"header": "Ship", "question": "Ship it?", "multiSelect": False,
                                    "options": [{"label": "Yes (Recommended)", "description": "green"}, {"label": "No"}]}]}}
subprocess.run([sys.executable, "decide.py", "pre"], input=json.dumps(ti), text=True, env=env, check=True)
s = json.load(open(os.path.join(os.environ["XDG_STATE_HOME"], "decide", "w3_p2.json")))
assert s["source"] == "selector" and s["questions"][0]["options"][0] == {"label": "Yes", "description": "green", "recommended": True}
subprocess.run([sys.executable, "decide.py", "post"], input="{}", text=True, env=env, check=True)
assert not os.path.exists(os.path.join(os.environ["XDG_STATE_HOME"], "decide", "w3_p2.json"))
# a prompt (UserPromptSubmit) removes a selector's file but keeps a `decide ask` one: a /loop wakeup is a prompt too
# (castiron 2026-12-04); `decide done` removes it
F = os.path.join(os.environ["XDG_STATE_HOME"], "decide", "w3_p2.json")
UPS = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "<<autonomous-loop-dynamic>>"})
subprocess.run([sys.executable, "decide.py", "pre"], input=json.dumps(ti), text=True, env=env, check=True)
subprocess.run([sys.executable, "decide.py", "post"], input=UPS, text=True, env=env, check=True)
assert not os.path.exists(F)
subprocess.run([sys.executable, "decide.py", "ask"], input=json.dumps(good), capture_output=True, text=True, env=env, check=True)
subprocess.run([sys.executable, "decide.py", "post"], input=UPS, text=True, env=env, check=True)
assert json.load(open(F))["source"] == "ask"
assert "removed" in subprocess.run([sys.executable, "decide.py", "done"], capture_output=True, text=True, env=env).stdout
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
assert sum(len(m["hooks"]) for ev in mine["hooks"].values() for m in ev) == 5
assert d.install_hooks(mine, remove=True) == {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other"}]}]}}
# errands: add writes <id>.json with the agent; the list shows it under its machine, and a waiting script (a
# NEEDS-BEN line, no .log yet); done removes it and prompts the agent that filed it; drop removes it silently
import contextlib, io
import errands as e
SD = tempfile.mkdtemp(); os.environ["ERRANDS_SCRIPTS"] = SD
open(os.path.join(SD, "a.sh"), "w").write("#!/bin/sh\n# NEEDS-BEN: sudo for the disk\n")
open(os.path.join(SD, "b.sh"), "w").write("#!/bin/sh\n# NEEDS-BEN: already ran\n"); open(os.path.join(SD, "b.log"), "w").write("ok")
_ms, _sub, sent = e.machines, e.submit, []
e.machines, e.submit = (lambda: {"": (d.HOST, None)}), (lambda m, p, via=None, ms=None, text=None: sent.append((m, p, via, text)))
os.environ["HERDR_PANE_ID"] = "w4:p1"
try:
    with contextlib.redirect_stdout(io.StringIO()) as o:
        e.add(["--at", "micro", "--why", "unblocks 0.3", "plug", "in", "the", "key"])
    eid = o.getvalue().split()[1].rstrip(":")
    j = json.load(open(os.path.join(e.DIR, eid + ".json")))
    assert j["at"] == "micro" and j["what"] == "plug in the key" and j["agent"]["pane"] == "w4:p1", j
    with contextlib.redirect_stdout(io.StringIO()) as o:
        e.show()
    out = o.getvalue()
    assert "== at micro" in out and f"{eid}  plug in the key" in out and "unblocks 0.3" in out, out
    assert "a.sh" in out and "sudo for the disk" in out and "b.sh" not in out, out
    with contextlib.redirect_stdout(io.StringIO()):
        e.close(eid, "done at 3pm", True)
    assert not os.path.exists(os.path.join(e.DIR, eid + ".json"))
    assert sent == [("", "w4:p1", "herdr", f"[errands] Ben did errand {eid} at micro: plug in the key -- done at 3pm")], sent
    with contextlib.redirect_stdout(io.StringIO()):
        e.add(["--at", "micro", "x"])
    eid = [f for f in os.listdir(e.DIR)][0][:-5]
    with contextlib.redirect_stdout(io.StringIO()):
        e.close(eid, "", False)
    assert not os.listdir(e.DIR) and len(sent) == 1
    # the list explains itself: numbered, what it unblocks, who asked, and how to close one (Ben 2026-12-05: "a blob
    # of tasks without instructions"); errands go walks this machine's: d done (with a note), x drop, s skip
    with contextlib.redirect_stdout(io.StringIO()):
        e.add(["--at", d.HOST, "--why", "unblocks 0.4", "touch", "the", "key"]); e.add(["--at", d.HOST, "unplug", "it"])
    with contextlib.redirect_stdout(io.StringIO()) as o:
        e.show()
    out = o.getvalue()
    assert "3 errands for you, 3 here" in out and "  1. " in out and "Unblocks: unblocks 0.4" in out, out
    assert "For: the " in out and "errands done ID" in out, out
    # what the screen's stale and unclear tell the agent: its errand, and how to fix it
    f = dict(id="ab12", at="micro", what="touch the key")
    assert "`errands drop ab12`" in e.STALE.format(**f, note="") and '"touch the key"' in e.STALE.format(**f, note="")
    assert '"touch the key"' in e.STAGE.format(**f, note="") and "on micro" in e.STAGE.format(**f, note="")
    assert e.MESSAGE.format(**f, note="step 1 done") == '[errands] Ben, on your errand ab12 at micro ("touch the key"): step 1 done'
    assert "Ben: which key?." in e.UNCLEAR.format(**f, note=" Ben: which key?.") and "errands add" in e.UNCLEAR.format(**f, note="")
    ms_ = {"": (d.HOST, None)}
    es = [dict(x, _m="") for x in e.gather()[1] if x["id"]]
    r1 = e.close_one(es[0], ms_, "all good", True, quiet=True); r2 = e.close_one(es[1], ms_, "", False, quiet=True)
    assert r1.startswith("done ") and "told the " in r1 and r2.startswith("dropped "), (r1, r2)
    assert not os.listdir(e.DIR) and sent[-1][3].endswith("-- all good") and len(sent) == 2, sent
finally:
    e.machines, e.submit = _ms, _sub
    os.environ.pop("HERDR_PANE_ID")
print("ok")
