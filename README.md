# herdr-decide

Every decision your coding agents are waiting on, on every machine [herdr](https://herdr.dev) reaches, answered
from one screen, the way Claude Code asks its own questions:

```
[3.2] boss fight  ·  dungeon-smash on beast-arch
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
Enter choose · ↑/↓ move · o open the agent's chat · s skip · q quit
```

The agent's recommendation comes first (★), so Enter takes it. Type your own answer, or press `o` to jump to the
agent's chat when you need more context; on another machine, [herdr-queues](https://github.com/Benjmhart/herdr-queues)'
jump switches the herdr window there.

## How questions get there

decide reads no screen and runs no model. It shows only question files the agents write, one per pane, in
`~/.local/state/decide/`:

- **`decide ask`**: an agent pipes its question in as JSON (`decide schema` prints the format): the task's number
  and name, 2-4 sentences of context, each question with at least two options, each option's tradeoff, and the
  agent's recommendation (or why it has none). A file missing any of these is refused with the reason, so you can
  answer from the card alone. It stays until decide sends the answer (a `/loop` wakeup or any other prompt leaves
  it). The agent withdraws it with `decide done` (you answered in its chat, or it no longer matters); a new `decide
  ask` replaces it.
- **Claude Code's AskUserQuestion**: with `decide hooks` installed, the question tool's own questions are written too,
  without task or context.
- **A question asked in prose**: while decide is open, an agent that ended its turn asking you something
  (herdr-queues' ❓, Claude Code agents) is prompted once to restate it with `decide ask`. decide shows it on a
  waiting line, not a card, and its question appears as soon as it is written. One that hasn't restated it within
  90 s shows as a card that opens its chat.

## Answers

An open AskUserQuestion is answered with the keys you would press in it. Any other question gets your answer as a
prompt (`[decide] Ben's answer (3.2): ...`). The file is read again just before sending, and a question that changed
or went is not answered. The file is removed once the answer is sent, and decide prints what it sent to whom.
Sending and looking for new questions run in the background, so the next card comes up at once. After the last
answer decide stays open 8 s for a follow-up question, and `q` quits at any time.

## errands: what only you can do, at a machine

decide is for your decisions; `errands` is for your hands: a token to make in your browser on one machine, a key to
plug in, a YubiKey to touch, something you said you would do "when I'm at the desktop".

```
errands add --at micro --why "unblocks the deploy (story 4.2)" "plug in the YubiKey and run ops/enroll.sh"   # an agent
errands               # you: every open errand on every machine, grouped by where you must be, this one first
errands --here        # only this machine's
errands done 67fb [NOTE]   # removes it and prompts the agent that filed it: "[errands] Ben did errand 67fb at micro: ..."
errands drop 67fb     # no longer needed; nobody is told
```

One file per errand in `~/.local/state/errands/` on the filing agent's machine. It also lists scripts waiting for
you to run: each `*.sh` in `$ERRANDS_SCRIPTS` (default `$OPS`) with a `# NEEDS-BEN: why` line and no `.log` beside
it yet.

## Install

```
git clone https://github.com/Benjmhart/herdr-decide && ln -s "$PWD/herdr-decide/decide.py" ~/.local/bin/decide
ln -s "$PWD/herdr-decide/errands.py" ~/.local/bin/errands
decide hooks      # optional: AskUserQuestion questions too (Claude Code sessions pick it up when they restart)
```

Agents need `decide` on their PATH. Tell them when to use it, e.g. in your global CLAUDE.md: "When you need my
decision, write it with `decide ask` (see `decide schema`), write the same question out in full in your reply, and
end your turn." `decide ask` also tells the agent to write the question out in its reply, so you can answer
either way without spending a turn asking what it wants.

Standard library Python 3. `python3 test_decide.py` runs the tests (decide's and errands'). MIT.
