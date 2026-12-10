---
name: working-with-your-human
description: How to work with the person you work for through decide, errands and tabs, as one workflow. Load it whenever you need them for anything - a decision, an approval, a question only they can answer, something only they can do at a machine (a sign-in, a token made in their browser, a key to plug in or touch) - and before you drive a browser (Claude in Chrome, Playwright, a debug port): opening, using, pointing at or closing tabs.
---

# Working with your human

They look after many agents on several machines. They answer from two screens: **`decide`** (every agent's
decisions) and **`errands`** (everything only their hands can do, by machine). Put what you need there, in the form
below, so they can act on it without a round trip to ask what you meant. Browser work goes through **`tabs`**, so
your tabs are yours, in the right browser, and gone when your task is.

A **work task** is your goal as your project names it: "story 3.2", "fleet 64", "NAG-2003". A browser tab is part of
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

With several questions, the context explains each one: no row, ticket or term they must already know (a
short question the context never mentions is refused). Then write the same question out in full in your reply (what happened, the options and their cost, your
recommendation) and end your turn. They may answer in either place: their answer from `decide` arrives as a prompt;
if they answer in your chat, run `decide done` to withdraw the card.

## Something only they can do at a machine: `errands add`

```
errands add --at <machine> --why "<your task>: what it unblocks" --done-if "<what they see when it worked>" \
  "<exactly what to do, with paths>"
```

Check the machine's logs and state yourself first: file only what a person must do or judge. `--done-if` is
required. `errands add` refuses an errand naming an `$OPS` script that doesn't exist, a near-copy of your own
open errand (`--again` if it really is a second one), steps left out (`> ... >`), and a web page with no address
(`--link` it; `--no-page` if none is involved).

They do it from the card alone, at that machine, without your chat. So name the exact device or page (its URL or
IP, the browser profile), every step as they will see it, the values to type, and what to tell you after. "Open
port 8080 on the router" or "make a GitLab token" comes back as unclear: which router, where, which scopes, then
what. Can you do it yourself (a browser you may drive, a script)? Do it, and file nothing.

When it happens on a web page (a sign-in, a token to make, a setting to change), don't open the tab now and leave it
waiting: give the page as a link, and they open it, marked, when they get to it:

```
errands add --at <machine> --why "story 3.2: the deploy token" --task "story 3.2" --done-if "the token is in my chat" \
  --link https://example.com/settings/tokens --browser <name> \
  --point "Generate token|click this last" --point "css:#scopes|tick repo and workflow" "make a token, paste it to me"
```

More than one page? Give `--link` again for each, its `--browser`, `--point`s and `--js` after it. A form to fill?
`--js 'await fill("Token name", "deploy"); await fill("css:#scope-repo", true)'` (or `--js @file.js`) runs in the page
as they open it: `fill(FIELD, VALUE)` finds a field by label, placeholder, name or `css:SELECTOR`, waits for it, and
sets it as typing would. Fill everything you can; never submit: the last click is theirs (point at it). `--point` targets are what they see: visible text (`TEXT|LABEL`), or `css:SELECTOR|LABEL`; numbered in that order. A
decision can carry the same as `"link": {"url", "browser", "point": [{"text"|"sel", "label"}]}` in `decide ask`.
After they open it, the tab is yours: `tabs use --browser <name> --task "story 3.2" --for link URL` returns it.

**Not yet relevant?** `errands add --from 2026-12-09` (or `"2026-12-09 09:00"`), and `"from"` the same in `decide
ask`: it stays hidden from them until then (a renewal due next week, a check after a release), so file it now
instead of remembering to later.

`errands done` on their side prompts you with `[errands] ... did ...`: carry on from there. `errands drop <id>` yours
when it stops mattering. A decision is never an errand, and an errand is never left to your reply alone.

## Which machine they are at: `at-desk`

`at-desk` prints the machine whose keyboard or mouse was used last (or `away` / `unknown`, non-zero exit). Use it
instead of guessing: the host for `sudo-from`, for `errands add --at`, for a browser you stage for them.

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
4. **Sending them there.** When they don't need to see it yet, prefer an errand or decision with `--link` (above):
   no tab waits open. For a tab you already have, `tabs look <id> "sign in as the work account, then tell me"` marks it 👉 and files the
   errand for this machine; they bring the tab to the front from `errands`, and done there tells you.
5. **Done with the task.** `tabs close --task "story 3.2"` closes all your tabs for it. `tabs keep <id>` answers the
   sweep's "still needed?" question. `tabs release <id>` hands a tab over to them.

Never close, claim or navigate a tab you don't own: untagged tabs are the human's (`tabs` shows "yours" for them),
and other agents' tabs are theirs.
