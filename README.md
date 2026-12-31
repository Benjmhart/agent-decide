# agent-decide

Every decision your coding agents are waiting on, on every machine you reach over ssh, answered
from one screen, the way Claude Code asks its own questions:

![Demo: decide answers one card with Enter (the starred option), then opens the next agent's chat with o](docs/demo.gif)

(Made-up agents in a throwaway herdr.) A card as text:

```
[3.2] boss fight  ·  game on desk
Story 3.2 can ship now at a steady 60 fps with simpler particles. Holding it for the full particle effect delays it.

[3.2 boss]
Ship the boss fight at 60 fps with simpler particles, or hold for the full particle effect?
❯ ★ Ship at 60 fps, simpler particles
       Ships today at a steady 60 fps; the particles look plainer
    Hold for full particle effect
       Looks as designed, but the story waits a week or more
    ✎ Type an answer
    ↗ Open the agent's chat (o)
    Skip
Enter choose · ↑/↓ move · o open the agent's chat · s skip · Tab list all · p back · q quit
```

The agent's recommendation comes first (★), so Enter takes it. Type your own answer, or press `o` to jump to the
agent's chat when you need more context. `Tab` lists every open question, one line each: pick any to answer it next (the one you left stays in the queue). Changed your mind? `p` goes back a question, then a card: one you
skipped comes back as it was, and one you answered (this time or before: `decide again` starts there) takes a new
answer, which reaches the agent as a change, naming what you said before so it can undo what it did on it. Agents are reached through connectors: [herdr](https://herdr.dev) and tmux
ship here, and anything else can have one.

## How questions get there

decide reads no screen and runs no model. It shows only question files the agents write, one per pane, in
`~/.local/state/decide/`:

- **`decide ask`**: an agent pipes its question in as JSON (`decide schema` prints the format): the task's number
  and name, 2-4 sentences of context, each question with at least two options, each option's tradeoff, and the
  agent's recommendation (or why it has none). A question with nothing to pick from (a name, a value, your view)
  is open instead: `"answer": "short"` is typed on the card, `"long"` opens your editor (`$VISUAL`/`$EDITOR`). A file missing any of these is refused with the reason, so you can
  answer from the card alone. It stays until decide sends the answer (a `/loop` wakeup or any other prompt leaves
  it). The agent withdraws it with `decide done` (you answered in its chat, or it no longer matters); a new `decide
  ask` replaces it. Replaced while you were partway through, the newer card comes next and keeps what you answered to
  each question it asks again in the same words.
- **Claude Code's AskUserQuestion**: with `decide hooks` installed, the question tool's own questions are written too,
  without task or context.
- **A question asked in prose**: while decide is open, an agent that ended its turn asking you something
  (herdr with [herdr-queues](https://github.com/Benjmhart/herdr-queues)' ❓) is prompted once to restate it with `decide ask`. decide shows it on a
  waiting line, not a card, and its question appears as soon as it is written. One that hasn't restated it within
  90 s shows as a card that opens its chat.

**A grill** (rounds of numbered questions, each with the agent's recommendation): each question gives `"recommend"`
(worded so "yes" accepts it) in place of options, and its own context. On the card Enter says yes, `✎` takes your own
words ("a, with mini bosses b"), and `Y` says yes to every recommendation left on the card. Your words reach the agent
verbatim, all in one prompt; decide then waits 3 minutes for its next round (not after one the agent marks last), so a whole grill is answered on one
screen, and the agent's chat holds one line per round. Grill rounds come after the quick decisions, so a long
round never buries a one-tap answer; `decide grill` shows only them, for when you sit down to do one.

**A default with a deadline**: a reversible question can carry `"default": {"at", "category", "undo"}`: the agent
works on its recommendation meanwhile, and unanswered by then, `decide expire` (`decide expire install`: a timer,
every minute) takes it: logged in the history (`decide again` can still change it) and the agent prompted. The card
says so (⏱). Refused for money, publishing, security and taste questions.

**No question only in a chat**: `decide hooks` also installs a Stop hook (`decide stop`): a turn that ends asking you
something, with no question filed, is held until the agent files it with `decide ask` (or says it was none).

## Answers

An open AskUserQuestion is answered with the keys you would press in it. Any other question gets your answer as a
prompt (`[decide] The user's answer (3.2): ...`). The file is read again just before sending, and a question that changed
or went is not answered. The file is removed once the answer is sent, and decide prints what it sent to whom.
Sending and looking for new questions run in the background, so the next card comes up at once. After the last
answer decide stays open 8 s for a follow-up question, and `q` quits at any time.

**Stage it** before you answer, as on the errands screen: `b` here, or `e` on a machine you choose. A card with a
link opens its page there in that machine's browser, marked. Without a link, the agent is asked to set the page or app up
there, and your answer still comes through decide. A Claude Code question box can't take a prompt while it waits, and
a sandboxed bench can't open anything, so neither gets the agent asked.

**A stalled agent** (in herdr, a Claude Code agent whose last reply is an API error: a usage limit, the server out of
reach) is marked on its card in both screens, with the error. What you send it still arrives: Claude Code holds the
prompt and carries on once the limit resets. Staging an errand of a stalled agent opens the errand's pages there
itself instead of asking the agent; without a page, staging waits for the agent like everything else.

## errands: what only you can do, at a machine

decide is for your decisions; `errands` is for your hands: a token to make in your browser on one machine, a key to
plug in, a YubiKey to touch, something you said you would do "when I'm at the desktop".

```
errands add --at server --why "the deploy (story 4.2) waits on the key being enrolled" --done-if "enroll.sh ends with ok" \
  "plug in the YubiKey and run ops/enroll.sh"   # an agent
errands               # you, at a terminal: each errand in turn, this machine's first (--here: only those)
errands list          # the same as text (what an agent or a pipe gets from `errands`)
errands done 67fb [NOTE]   # from the command line too: removes it and tells the agent
errands drop 67fb     # no longer needed; nobody is told
errands add --at desk --why "story 4.2: CI minutes" --task "story 4.2" --done-if "the page shows the card ending 4242" \
  --link https://github.com/settings/billing/payment_information --browser personal \
  --point "Add payment method|add the company card here" \
  "add the company card (Visa ending 4242) as GitHub's payment method"   # the page waits for you, not in a tab
```

**Links.** An errand (or a decision) can carry the page it happens on instead of a tab the agent opened in advance
and left. Nothing opens until you choose **open the page** (`l`) on the errands or decide screen: then it opens in the
named browser (its sentinel checked), comes to the front, and once it has loaded the `--point` targets are boxed and
numbered by [point-here](https://github.com/Benjmhart/point-here) (if installed; `TEXT|LABEL` by visible text, `css:SELECTOR|LABEL`
by selector; tried again for 15 s for pages that draw late). **Filled in for you:** `--js CODE` (or `--js @file.js`) runs
the agent's code in the page as it opens, before the marks, with `fill(FIELD, VALUE)` in scope: FIELD a label's text,
a placeholder, aria-label or name, or `css:SELECTOR`, waited for up to 10 s; the value is set as typing would set it
(a checkbox or radio ticked to match `true`/`false`), e.g. `--js 'await fill("Token name", "deploy"); await
fill("repo", true)'`. The form is filled; submitting stays yours. `"js"` does the same in a decision's link.
A job over several pages gives `--link` again for each,
its own `--browser` and `--point`s after it; `l` then opens them all, each in its own tab, or pick one. The tab belongs to the agent that left the link (its
task, purpose `link`), so `tabs use --task T --for link URL` finds it afterwards and `tabs close --task` clears it.
point.js comes from the installed point-here plugin, or `$POINT_HERE_JS`; without it the page opens unmarked.
It opens on the machine you are at, not necessarily the one running the screen: the one whose keyboard or mouse
was used last (`xprintidle` on each machine), so a screen you reach over ssh from your laptop opens the page in the
laptop's browser (by the same name, from that machine's browsers file). `TABS_OPEN_ON=MACHINE` picks one instead.

**Later.** `errands add --from 2026-12-09` (or `"2026-12-09 09:00"`, this machine's time unless it carries a zone), and
`"from"` the same in `decide ask`: hidden until then, so an errand or question appears when it becomes relevant, not
before. `errands list` names the hidden ones on a last "later" line; `errands done` and `drop` still find them.

**Something to paste.** `errands add --copy TEXT` (again for more): the card shows it and `c` on the screen puts it on
your clipboard (wl-copy, xclip, xsel, pbcopy or clip; else the terminal's own clipboard, OSC 52). Not for secrets:
errand files are plain JSON.

**After another.** `errands add --after ID` (again for more): hidden until errand ID is off the list, so a step never
reaches the person before the steps it needs. `errands list` names these on a "waiting" line. When you send that earlier
errand back (stale or unclear), the ones after it show at once, marked "unmet prerequisite", and its agent's message
names them, to rewrite or drop as well.

On the screen, each errand offers: **done** (with a note for the agent), **skip**, **stale** (ask the agent whether it
still matters), **unclear** (ask the agent to rewrite it, with what is missing; stale and unclear take it off your list until the
agent files it again, `r` brings it back), **open the page** (`l`, when it has a link), **stage it** (ask the agent to set it
up in the browser or app, or again: `b` here, `e` on a machine you choose), **bring it to the front** (`f`: its tab
directly when the errand names one here, else its agent fronts what it staged), **message** (one line to the agent; the errand stays), **drop**, and **open the agent's chat**. The ones that prompt the agent do it in the
background and move on to the next errand. `Tab` lists every open errand, one line each: go straight to any of them. `p` goes back one, past this run's into the ones you closed before
(`errands again` starts there): one done or dropped by mistake can be **reopened**, filed again as it was, its agent
told when it had heard "done".

One file per errand in `~/.local/state/errands/` on the filing agent's machine.

**Scripts waiting for you.** errands also lists a folder of scripts waiting for you to run: `$ERRANDS_SCRIPTS`, else
`$OPS`, else `~/.local/state/ops`. An agent that needs you to run something (sudo, a password, a key to touch) writes
a script there:

```sh
#!/bin/sh
# NEEDS-HUMAN: sudo, to format the backup disk
OPS_FROM=desk:w2:p1   # optional: the agent to tell how it went (MACHINE:PANE, a herdr or tmux pane id, or a repo name)
exec > "${0%.sh}.log" 2>&1   # when it runs, a .log beside it takes it off the list
...
```

It is listed while it has a `# NEEDS-HUMAN:` line and no `.log` beside it, unless an errand on
the list names it (one step, one row); if that errand is closed and the script never ran, it is listed again and says so. A script
you won't run: **won't run** (`w`) writes its `.log` as skipped (with your reason, if you give one),
which takes it off the list, and tells the agent named in its `OPS_FROM=` line. One you ran where its log didn't
land (another shell, another machine): **ran it** (`d`) does the same with a log that says you ran it, and how it
went. A script card has an errand's other choices too, sent to its `OPS_FROM` agent: stale, unclear, a message ("it
asked for a password I don't have"), drop, open its chat. A script with no `OPS_FROM` line says so on its card: your
note goes into its `.log`.

**Smallest piece, and why.** An errand asks for the smallest piece only you can do (a sign-in, a token, a key to
touch, your judgment); the agent does every step before and after it (opens and fills the page, writes and rehearses
the script, checks the result), one errand per such piece. Its card says **Why**: why the task exists.

**Checks on `errands add`.** `--done-if` is required: what you see when it worked, so a side remark is never read as
the task. So is `--why`: why the task exists (`tabs look` takes `--why`, else the tab's task and purpose). An errand naming a script (`*.sh`) that doesn't exist is refused (and one whose script is deleted later shows
⚠ with stale first). A near-copy of the same agent's open errand at the same machine is refused unless `--again`, and so are steps left out (`> ... >`) and a web page (an admin, console, dashboard, web app, sheet) with no address: `--link` it, or `--no-page` when none is involved.
So is work on a page that the agent can do itself once you are signed in (note, copy, compare, fill, create a group,
a token, a webhook...) when nothing in it is yours to give (a sign-in, a payment, an approval, your own words or
judgment, a device in your hands): the agent drives the page and files only your part (`tabs look`, `tabs wait`
below), or says why it can't with `--only-human "why"`, shown on the card as **Why you**. When an errand mixes the two,
it is filed with a note to the agent that the page part is its own. These checks are English-language heuristics
(word lists, not understanding): to relax them, set `ERRANDS_STRICT=0` and each refusal prints `warning: ...` and the
errand is filed anyway.

## tabs: which tab an agent needs you on

Agents that drive your browser over its debug port open tabs and leave them. `tabs` records which agent owns which
tab, lets an agent point you at one, and closes the ones nobody uses any more.

```
tabs                              # every tab: number, title, URL, owner (or "yours"), task, idle time, 👉 and why
tabs mine                         # only this agent's
tabs check [NAME]                 # the browser answers and its sentinel tab is open; exit 1 and why otherwise
tabs use --browser NAME --task "story 3.2" --for "sign-in" URL
                                  # an agent: its tab for this task and purpose, else a new one at URL; prints the id
tabs open [--browser NAME] [--task ID] [--for TEXT] URL    # open a tab and claim it (the first browser by default)
tabs claim TAB [--task ID] [--for TEXT]                    # an open tab is mine (TAB may be part of its URL)
tabs look TAB "sign in, then tell me" --why TEXT   # an agent: 👉 in the list, and an errand at this machine
tabs wait TAB [--until JS] [--minutes N] # an agent, after look: returns when you are through (below)
tabs front TAB                    # bring it to the front
tabs keep TAB                     # still needed (answers the sweep's question)
tabs close TAB                    # close it;  tabs release TAB: forget the owner, the tab stays, yours now
tabs close --task "story 3.2"     # the task is done: close all of this agent's tabs for it
tabs sweep [--dry-run] [--days N] # tidy up (below)
```

**Tasks.** An agent's tabs belong to its work task, the goal as its project names it ("story 3.2", "issue 64").
One task may need several tabs, told apart by `--for` (what the tab is for within it: "sign-in", "the PR").
`tabs use` is the way to get one: it returns the agent's tab for that task and purpose (or, without a purpose match,
the task's tab at that URL) without navigating it, and opens one only when there is none. "This agent" is its pane,
machine and repo.

TAB is a number from `tabs` (from that run's list; a new tab shifts them) or the tab's id, its first 4+ characters.
The errand `tabs look` files offers **bring the tab to the front** (`f`) on the errands screen, and done on it
takes the 👉 away.

**You sign in, the agent carries on.** The agent drives its own tab; when it reaches a sign-in, a 2FA prompt or a
click that is yours (pay, approve, send), it marks the spot with point-here, runs `tabs look TAB "sign in as ..."`
and then `tabs wait TAB` in the background. You do your part in that tab and walk away: once the page leaves the
one it was on for one that is no sign-in, 2FA or challenge page (or the agent's own `--until JS` condition holds in
the tab), the errand closes by itself, the 👉 goes, and the wait returns to the agent with where the tab is, so it
carries on without you marking anything done. Closing the errand by hand ends the wait too. Exit 1 after
`--minutes` (30) with the errand still open; 2 when the tab was closed.

**Browsers** come from `~/.config/decide/browsers`, one `name port [sentinel title]` per line (`#` comments), the
first one the default:

```
work      9222  WORK PROFILE    # chromium --remote-debugging-port=9222 --user-data-dir=... file:///.../work-label.html
personal  9229                  # no sentinel: any browser on that port will do
```

**Sentinels.** Two Chromium profiles on two ports look alike to an agent. The sentinel is a label: the title (or
the start of the title) of a tab the browser's own start script opens first, e.g. a local page titled "WORK
PROFILE". When a browser has one, `tabs check` reports whether it is open, `tabs` marks the browser ✓ or ✗, and
`use`, `open`, `claim`, `close` and `front` refuse while it is missing: that browser was started some other way, and
the agent should check rather than guess (it never opens the sentinel itself). The sentinel tab itself is never
claimed, closed, or swept.

**The sweep** looks at the tabs agents own. One is stale when it has not been used for N days (default 3; a new URL
or title counts as use) or its agent is gone (its connector answers and the agent is not there; a machine that
can't be reached counts as not gone). Its agent is asked once (`tabs keep` or `tabs close`); a tab whose agent is
gone is just marked. Still untouched 24 h later, it is closed. Your own tabs and sentinel tabs are never touched,
and a browser whose sentinel is missing is left alone. Run it hourly, e.g.
from cron: `0 * * * * $HOME/.local/bin/tabs sweep`, or a systemd user timer.

Owners are kept in `~/.local/state/tabs/owners.json`. When a browser restarts its tabs get new ids, and an owned tab
follows its URL to the reopened one.

Limits: only browsers on this machine's 127.0.0.1 debug ports (run `tabs` where the browser runs); tabs of a browser
without a debug port are invisible; Chrome's DevTools HTTP endpoints only, so the 👉 shows in `tabs` and errands,
not on the tab's title in the browser.

## at-desk: which machine you are at

```
at-desk            # laptop       (or "away", exit 1: nothing used for 10 min; "unknown", exit 2: none can tell)
at-desk --all      # each machine and how long since its last keyboard or mouse input
h=$(at-desk) && ssh "$h" ...      # a script or agent acts where you sit: sudo there, stage a browser there
```

It asks every machine decide knows at once (`xprintidle` here and over ssh) and the freshest input wins, so it follows
you from desk to laptop without being told; answers are kept 20 s. The `l` key uses it to open a link where you are.
X only: Wayland, Windows and phones read as can't tell. Anything that resets the X idle timer on its own (a video
player keeping the screen awake, e.g. mpv without `--stop-screensaver=no`) makes that machine look always in use.

## Sandboxed agents: decide-broker

An agent in a sandbox (a container, a VM, bwrap) can ask you and file errands through `decide-broker` without being
able to run anything outside it or speak as another agent. List the benches in `~/.config/decide/benches` (one name
per line) and run `decide-broker` as a user service. Each bench gets its own socket,
`$XDG_RUNTIME_DIR/bench/NAME/decide.sock`. Give each sandbox only its own socket (a bind mount, or a forwarded socket
into a VM). The broker knows the bench by the socket a request came in on, never by anything the request says.

A bench speaks one JSON object per line: `ask` (a question, with options or typed), `errand_add`, `done`, `list` and
`wait` (its answers; `decide-broker`'s help has the protocol). Its cards read "bench:NAME (sandboxed, untrusted)" and
show plain text. Requests are refused over 16 KiB, with unknown keys, with a URL or a path, at more than 10 a minute,
or with more than 5 open per bench. An errand's script is only named, shown as `bench NAME run SCRIPT` for you to
run. Your answers wait for the bench to collect them: nothing is typed into its terminal.

**Agents outside a sandbox** are checked too. `decide`, `errands` and `tabs` take the asking agent's pane from the
process's ancestry (`ident.py`), not from `HERDR_PANE_ID` or `TMUX_PANE`, and refuse a pane that claims to be
another. Every such agent runs as your user, so this is provenance and a guardrail: it stops a mistake or a plain
claim, not a process set on faking it.

## How the pieces fit: the agent-decide plugin

The three tools are one workflow for an agent that needs its human: a **decision** goes to `decide ask` (and is
written out in the agent's reply too); something only the human's **hands** can do at a machine goes to `errands
add`, with `--link` when it happens on a web page (opened and marked only when the human gets to it); **browser** work is the agent's own,
the human only signing in and approving (`tabs look` + `tabs wait`); it starts with `tabs check` (the right profile), gets a tab per work task with `tabs use`, points
at the spot on the page with [point-here](https://github.com/Benjmhart/point-here) (a separate plugin), sends the
human there with `tabs look` (which files the errand), and ends with `tabs close --task`. The human answers from
`decide` and `errands`.

The Claude Code plugin in this repo teaches agents that workflow by default: one skill, `working-with-your-human`,
which Claude loads whenever it needs you or is about to drive a browser, and a hook that reminds an agent, once per
session, to claim its tab with `tabs use` before its first Claude in Chrome or Playwright call if it owns none (a
note, never a block).

```
/plugin marketplace add Benjmhart/agent-decide
/plugin install agent-decide@agent-decide
```

or from a shell: `claude plugin marketplace add Benjmhart/agent-decide` and `claude plugin install
agent-decide@agent-decide`. The commands themselves still need installing (below); the hook runs the plugin's own
copy of `tabs.py`.

## Machines and connectors

**Machines** come from `~/.config/decide/machines`, one `name ssh-target` per line (`#` comments). Without that file,
decide asks the connectors (herdr knows its machines), and without those it looks at this machine only. Question and
errand files are read over ssh.

**A machine you can't ssh to** (one kept outbound-only) can relay instead: on it, `decide relay install DESK` runs
`decide relay DESK` every minute (a systemd user timer; without systemd it prints a crontab line to add instead). Each round it collects what you did on DESK with its
questions, errands and waiting scripts, and applies it. Then it pushes a fresh snapshot of them, with its agents'
states, to DESK's `~/.local/state/relay/`. decide and errands on DESK show that machine like any other. Your answers
and notes go into an outbox there and reach its agents within a minute, marked `(relayed from DESK)`. Only the relaying machine
connects, and it applies only what decide and errands produce: a prompt or keys to one of its agents, removing or
writing a question or errand file, a line in a waiting script's log. `o` (open the chat) doesn't work over the relay.
A snapshot more than 10 minutes old is not shown.

**Agents** are reached through connectors: executables named `decide-connector-NAME` on PATH, run on the agent's own
machine. Each question file records the connector of the agent that asked. Two ship in `connectors/`:

- **herdr**: agents and their state from herdr; answers by herdr's prompt and keys; `o` focuses the pane, and
  herdr-queues' jump switches the herdr window to another machine.
- **tmux**: panes whose command is an agent (`DECIDE_TMUX_AGENTS`, default `claude codex pi gemini`). tmux knows no
  agent state, so a question shows until it is answered. Prompts are submitted with `DECIDE_TMUX_SUBMIT` (default
  `Enter`; `M-Enter` if Enter is a newline in your agent). `o` switches to the pane on this machine; for another it
  says how to get there.

A connector answers seven commands; `connectors/decide-connector-herdr` documents them. Write one for another
multiplexer or agent host in any language and put it on PATH.

## Install

```
git clone https://github.com/Benjmhart/agent-decide && ln -s "$PWD/agent-decide/decide.py" ~/.local/bin/decide
ln -s "$PWD/agent-decide/errands.py" ~/.local/bin/errands
ln -s "$PWD/agent-decide/tabs.py" ~/.local/bin/tabs
ln -s "$PWD/agent-decide/at_desk.py" ~/.local/bin/at-desk
ln -s "$PWD/agent-decide/decide_broker.py" ~/.local/bin/decide-broker   # only for sandboxed agents (benches)
ln -s "$PWD"/agent-decide/connectors/decide-connector-* ~/.local/bin/   # or only the ones you use
decide hooks      # optional: AskUserQuestion questions too (Claude Code sessions pick it up when they restart)
```

What needs what: decide, errands and the relay run on Linux and other Unix-like systems with Python 3.10+ and ssh; the relay's timer
needs systemd or cron. Agents are reached through a connector:

- **herdr**: everything. Agent state (a selector question shows only while the agent waits on it), machines found
  without a machines file, `o` on another machine (with herdr-queues), and prose questions noticed (with
  herdr-queues' ❓).
- **tmux**: questions, answers, errands and their prompts to agents, `o` on this machine. No agent state (a question
  shows until answered), no prose-question nudge, machines only from `~/.config/decide/machines`.
- **bench**: sandboxed agents served by `decide-broker` (above): their questions and errands, answers queued for
  them to collect; no chat to open.
- tabs needs a Chromium browser with a debug port; at-desk needs X and `xprintidle`; neither needs a connector.

Agents need `decide` on their PATH (and `errands`, `tabs`, `at-desk` if you use them; an agent that finds one
missing asks you in its chat instead). Tell them when to use it, e.g. in your global CLAUDE.md: "When you need my
decision, write it with `decide ask` (see `decide schema`), write the same question out in full in your reply, and
end your turn." `decide ask` also tells the agent to write the question out in its reply, so you can answer
either way without spending a turn asking what it wants.

Standard library only, Python 3.10+. `python3 test_decide.py` runs the tests (decide's, errands' and tabs'). MIT.

## Related

[herdr-queues](https://github.com/Benjmhart/herdr-queues), [point-here](https://github.com/Benjmhart/point-here),
[browser-steering](https://github.com/Benjmhart/browser-steering), [agent-upgrade](https://github.com/Benjmhart/agent-upgrade),
[agent-refresh](https://github.com/Benjmhart/agent-refresh), [agent-next](https://github.com/Benjmhart/agent-next),
[herdr-inandout](https://github.com/Benjmhart/herdr-inandout), [herdr-machine-icons](https://github.com/Benjmhart/herdr-machine-icons).
