# herdr-decide

Every decision your coding agents are waiting on, on every machine [herdr](https://herdr.dev) reaches, answered
from one screen, the way Claude Code asks its own questions:

```
[3.2] boss fight  ·  dungeon-smash on beast-arch
Story 3.2 can ship now at a steady 60 fps with simpler particles. Holding it for the full particle effect delays it.

[3.2 boss]
Ship the boss fight at 60 fps with simpler particles, or hold for the full particle effect?
❯ ★ Ship at 60 fps, simpler particles
       Story ships now and holds 60 fps
    Hold for full particle effect
       Story waits until the full effect is ready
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
  and name, a few sentences of context, each question with its options and the agent's recommendation. The file is
  checked, and a bad one is refused with the reason. It stays until decide sends the answer (a `/loop` wakeup or any
  other prompt leaves it), or until the agent runs `decide done` because it was settled in the chat.
- **Claude Code's AskUserQuestion**: with `decide hooks` installed, the question tool's own questions are written too,
  without task or context.
- **A question asked in prose**: an agent that ended its turn asking you something (herdr-queues' ❓) is prompted
  once to restate it with `decide ask`. Until it does, decide lists it as waiting, with its chat one key away.

## Answers

An open AskUserQuestion is answered with the keys you would press in it. Any other question gets your answer as a
prompt (`[decide] Ben's answer (3.2): ...`). The file is read again just before sending, and a question that changed
or went is not answered. The file is removed once the answer is sent, and decide prints what it sent to whom.

## Install

```
git clone https://github.com/Benjmhart/herdr-decide && ln -s "$PWD/herdr-decide/decide.py" ~/.local/bin/decide
decide hooks      # optional: AskUserQuestion questions too (Claude Code sessions pick it up when they restart)
```

Agents need `decide` on their PATH. Tell them when to use it, e.g. in your global CLAUDE.md: "When you need my
decision, write it with `decide ask` (see `decide schema`) and end your turn."

Standard library Python 3. `python3 test_decide.py` runs the tests. MIT.
