---
name: working-with-your-human
description: How to work with the person you work for through decide, errands and tabs, as one workflow. Load it whenever you need them for anything - a decision, an approval, a question only they can answer, something only they can do at a machine (a sign-in, a token made in their browser, a key to plug in or touch) - and before you drive a browser (Claude in Chrome, Playwright, a debug port): opening, using, pointing at or closing tabs.
---

# Working with your human

They look after many agents on several machines. They answer from two screens: **`decide`** (every agent's
decisions) and **`errands`** (everything only their hands can do, by machine). Put what you need there, in the form
below, so they can act on it without a round trip to ask what you meant. Browser work goes through **`tabs`**, so
your tabs are yours, in the right browser, and gone when your task is. If one of these commands is missing (`command
not found`), ask the person directly in your chat instead.

A **work task** is your goal as your project names it: "story 3.2", "issue 64", "PROJ-2003". A browser tab is part of
one; a task may need several tabs (a sign-in, a PR, a dashboard).

## A decision: `decide ask`, and the question in your reply

```
decide schema                       # the format, once
decide ask <<'EOF'
{"task": {"id": "story 3.2", "title": "boss fight"},
 "context": "The boss fight drops to 40 fps with the full particle effect. Simpler particles hold 60 fps today; the full effect needs a week of work, and story 3.3 waits on 3.2.",
 "questions": [{"header": "3.2", "question": "Ship at 60 fps with simpler particles, or hold?",
   "options": [{"label": "Ship", "description": "today, plainer particles", "recommended": true},
               {"label": "Hold", "description": "as designed, a week later"}]}]}
EOF
```

**No choices to offer?** (a name, a value, their view, an explanation): `"answer": "short"` (one line on the card) or
`"long"` (written in their editor) in place of `"options"`, with an optional `"suggestion"`. Ask it there too, not
only in your chat. Most answers are one word: a yes/no or a pick ("(a) apply, (b) skip") is `"options"` with one
recommended, or `"recommend"` (Enter says yes); `"long"` is only for what needs their paragraphs (a role, a story,
their view), and decide refuses it for a yes/no.

With several questions, the context explains each one: no row, ticket or term they must already know (a
short question the context never mentions is refused). Then write the same question out in full in your reply (what happened, the options and their cost, your
recommendation) and end your turn. They may answer in either place: their answer from `decide` arrives as a prompt;
if they answer in your chat, run `decide done` to withdraw the card.

**Don't stall on it: a default with a deadline.** When the question is reversible and you have a plan, add
`"default": {"at": "2026-12-21 09:00", "category": "code", "undo": "revert the merge commit"}` and carry on now with
your recommendation; say so in your reply ("I go with (a) on Monday 09:00 unless you answer"). "at" is 3 days away at
the soonest (decide refuses sooner): they may be away that long. Unanswered by then,
decide takes it, logs it, and prompts you `[decide] No answer by ...: your default is taken`. If they answer otherwise
(before, or later through `decide again`), undo as you said. Every question needs your recommendation (a
`"suggestion"` for an open one). Never for money, publishing, security or taste: those wait for them (the category is
checked).

**Proof of an answer** is the `[decide]` prompt in the asking session: record what matters to others in your repo's own
decision record. decide's `history.jsonl` is on the machine they answered from and keeps only the newest 200, so a line
missing on yours proves nothing.

**Never only in your chat.** A turn that ends asking them something with no card filed is held (decide's Stop hook)
until you file it with `decide ask`, or say in one line that it was no question. Work you park while waiting on them
stays visible the same way: a decide card or an errand, never only your scrollback.

## A grill (rounds of questions): `decide ask`, round by round, off your chat

When you must settle a whole plan with them (the grilling skill: rounds of numbered questions, each with your
recommendation), put each round in decide instead of your chat. Each question takes `"recommend"` (your answer,
worded so "yes" accepts it) in place of `"options"`, and carries its own context in `"question"` (what it is about,
the choices a/b/c), so one round may cover unrelated topics:

```
decide ask <<'EOF'
{"task": {"id": "M2 grill", "title": "Rocketpunch M2 controls, round 2 of ~3"},
 "context": "Round 2 of the M2 controls grill. Round 1 settled the pilot, the feel and the camera (briefs/rocketpunch-m2-controls-grill-2026-12-17.md).",
 "questions": [
  {"header": "Q1 energy", "question": "Energy gauge: (a) one gauge for dash, wall-run and specials, (b) a gauge for specials only, movement free, (c) none.", "recommend": "b, movement free"},
  {"header": "Q2 failure", "question": "Failure: (a) restart the wave, (b) checkpoint at the lieutenant, (c) soulslike: drop progress, walk back to it.", "recommend": "b"}]}
EOF
```

Then say one line in your reply ("round 2, 6 questions on M2 controls, is in decide") and end your turn. Their answers
come back as one prompt, in their own words ("Q1: yes (your recommendation: ...)", "Q2: a, with mini bosses b");
quote them verbatim where your project keeps its record. Write what is settled into your brief file in the repo
(`briefs/<topic>-grill-<date>.md`: Settled per round, Open), then ask the next round the same way; decide waits 3
minutes for it, so they answer round after round on one screen. Facts are yours to find (a subagent), never a question.
The last round asks them to confirm the brief, with `"last": true` on the card so decide closes right after it; act
on it only after they do. To keep even the answers out of a busy
thread (an orchestrator), hand a grill that will run past ~2 rounds to an agent of its own in its own pane, with
the brief's path. The task's title names the topic and the round: it is what they see before `Y` (yes to all).

## Something only they can do at a machine: `errands add`

```
errands add --at <machine> --why "<why the task exists: what it is for, what waits on it>" --done-if "<what they see when it worked>" \
  "<exactly what to do, with paths>"
```

Check the machine's logs and state yourself first: file only what a person must do or judge. Ask for the
**smallest piece only they can do** (a sign-in, a token only they may make, a key to touch, their judgment) and do every
step before and after it yourself: open and fill the page (`--link`, `--js`), write and rehearse the script, check the
result. One errand per such piece. `--done-if` and `--why` (why the task exists, shown on the card) are required. `errands add` refuses an errand naming a script that doesn't exist, a near-copy of your own
open errand (`--again` if it really is a second one), steps left out (`> ... >`), a web page with no address
(`--link` it; `--no-page` if none is involved), and page work you can do yourself (below; `--only-human "why"` when
you truly can't).

They do it from the card alone, at that machine, without your chat. So name the exact device or page (its URL or
IP, the browser profile), every step as they will see it, the values to type, and what to tell you after. "Open
port 8080 on the router" or "make a GitLab token" comes back as unclear: which router, where, which scopes, then
what. They clear the whole list in one pass, so each card must stand alone and come in order:

- **Order:** a step that needs an earlier one is filed `--after ID`; file the sequence at once, first step first.
- **A value from a page** (a token, an id) that a later step or script needs: an errand of its own, with `--link`
  and a `--point` on exactly where the value is, and it says how to hand it over (`--copy` the command, or "paste
  it into ..."); the script's errand comes `--after` it. Better: copy the value yourself from your own tab.
- **Every page:** `--link` with `--point` on what they must find or click (a `>_` icon, a button), and `--js`
  filling every required field you may fill; check the form's required fields before you file. A link with
  neither is refused (a sign-in page excepted).
- **One step, one errand:** `tabs look` on a page your open errand already covers is refused: wait on that one.

Can you do it yourself (a browser you may drive, a script)? Do it, and file nothing, or only the part that is theirs.
A script they must run (sudo, a password, a key to touch) goes in the scripts folder (`$ERRANDS_SCRIPTS`, else `$OPS`,
else `~/.local/state/ops`) with a `# NEEDS-HUMAN: why` line and `OPS_FROM=<machine>:<your pane>`; it is listed until
its `.log` appears, and only once: an errand on the list that names the script takes its place. File from your own
pane, on the machine you run on (`--at` names theirs): filed over ssh, nobody is told it was done. The checks are English heuristics; `ERRANDS_STRICT=0` makes them warnings when one misfires.

## On a web page: you steer, they sign in and approve

Drive the page yourself, in your own tab (`tabs use`, below; the browser-steering skill, if installed): read it, fill it, create
the token or the group, copy the value, compare, check. Their part is only what you can't or mustn't do: a sign-in or
2FA, a CAPTCHA, a payment, an approval or a final click that is theirs (send, publish, delete, accept terms), their
own words or judgment, a device in their hands. Split mixed work: do the page part, file only theirs. When you reach
their part:

```
# point at the spot first (point-here, if installed), then:
tabs look <tab> "sign in as the work account (Google); leave the tab open" --why "<why>"   # 👉, and an errand at this machine
tabs wait <tab>     # run it in the background: it returns once they are through, and closes that errand itself
```

`tabs wait` returns when the page leaves the one it was on for one that is no sign-in, 2FA or challenge page; give
`--until 'JS'` (true in the tab when they're through) when the URL won't change (a dialog, an approval button). Then
carry on in the tab. Exit 1 after `--minutes` (30): the errand stays open, wait again or ask. Exit 2: they closed the tab.

When their part is for later (they're away, a renewal next week), don't leave a tab waiting: give the page as a
link, and they open it, marked, when they get to it:

```
errands add --at <machine> --why "story 3.2: CI minutes" --task "story 3.2" --done-if "the page shows the card ending 4242" \
  --link https://example.com/settings/billing --browser <name> \
  --point "Add payment method|add the company card here" "add the company card (Visa ending 4242) as the payment method"
```

More than one page? Give `--link` again for each, its `--browser`, `--point`s and `--js` after it. A form to fill?
`--js 'await fill("Token name", "deploy"); await fill("css:#scope-repo", true)'` (or `--js @file.js`) runs in the page
as they open it: `fill(FIELD, VALUE)` finds a field by label, placeholder, name or `css:SELECTOR`, waits for it, and
sets it as typing would. Fill everything you can; never submit: the last click is theirs (point at it). `--point` targets (marked by point-here, if installed) are what they see: visible text (`TEXT|LABEL`), or `css:SELECTOR|LABEL`; numbered in that order. A
decision can carry the same as `"link": {"url", "browser", "point": [{"text"|"sel", "label"}]}` in `decide ask`.
After they open it, the tab is yours: `tabs use --browser <name> --task "story 3.2" --for link URL` returns it.

**Not yet relevant?** `errands add --from 2026-12-09` (or `"2026-12-09 09:00"`), and `"from"` the same in `decide
ask`: it stays hidden from them until then (a renewal due next week, a check after a release), so file it now
instead of remembering to later.

**Something they must paste?** (a command, an address, a value): `errands add --copy TEXT` (again for more); `c` on
their screen puts it on their clipboard. Never a secret: errand files are plain JSON.

**Needs an earlier errand?** `errands add --after ID` (the earlier one's id; again for more): it stays hidden until
that errand is off their list, so they never meet a step whose prerequisite they haven't done. File the whole
sequence at once.

**A deadline?** `errands add --by 2026-12-20` (or `"2026-12-20 18:00"`): their list shows "due in Nd" and puts the
soonest first. Unfinished when it passes, you are prompted once: set a later one (`errands edit <id> --by WHEN`), drop
it, or tell them in your reply what slips.

**Can a command tell when it's done?** `errands add --check 'ssh-add -l | grep -q ed25519'`: once a minute decide's
timer runs it (in your folder) and closes the errand when it exits 0; you are told as if they had marked it done.

**Change one you filed?** `errands edit <id> [add's options] [WHAT]` (a better `--why`, `--done-if`, `--link`...): same
id, same place in their list; what you give replaces, the rest stays. Never drop and add again: it leaves a gap.

`errands done` on their side prompts you with `[errands] ... did ...`: carry on from there. `errands drop <id>` yours
when it stops mattering. A decision is never an errand, and an errand is never left to your reply alone.

## Which machine they are at: `at-desk`

`at-desk` prints the machine whose keyboard or mouse was used last (or `away` / `unknown`, non-zero exit). Use it
instead of guessing: the host to ssh to, for `errands add --at`, for a browser you stage for them.

## The browser: `tabs`, per work task

1. **The right browser.** `tabs check` (or `tabs check NAME`). Each browser in `~/.config/decide/browsers` can name a
   sentinel: the title of a tab its start script opens to mark the profile. ✗ means it was started some other way:
   stop and say so (or file an errand to start it properly). Never open a sentinel tab yourself, and never use one
   browser's profile for another's work.
2. **Your tab.** `tabs use --browser NAME --task "story 3.2" --for "sign-in" URL` prints a tab id: the one you already
   have for that task and purpose (left where it is), or a new one at URL. Work in that tab only (with Claude in
   Chrome, select it; with Playwright or CDP, attach to that target id). Another purpose, another `--for`.
   `tabs mine` lists yours.
3. **Showing them where.** On a page they must act on (sign-in, 2FA, payment, a confirmation only they may click), use
   the point-here skill if it is installed: a numbered box and arrow on the spot, instead of a description.
4. **Handing them the tab.** `tabs look <id> "sign in as the work account"` marks it 👉 and files the errand for this
   machine (they bring the tab to the front from `errands`); `tabs wait <id>` in the background returns when they
   are through and closes that errand, so you carry on without them marking anything done. For later, an errand or
   decision with `--link` (above): no tab waits open.
5. **Done with the task.** `tabs close --task "story 3.2"` closes all your tabs for it. `tabs keep <id>` answers the
   sweep's "still needed?" question. `tabs release <id>` hands a tab over to them.

Never close, claim or navigate a tab you don't own: untagged tabs are the human's (`tabs` shows "yours" for them),
and other agents' tabs are theirs.
