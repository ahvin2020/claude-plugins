---
name: handoff
description: "At the end of a working session, write a SESSION_HANDOFF doc capturing what shipped, new capabilities, in-flight next steps, and gotchas for the next session. Triggered when the user mentions: handoff, write a handoff, session handoff, wrap up the session, hand off to next session, end-of-session summary."
allowed-tools: Read Bash Write Edit
metadata:
  version: 1.0.0
  author: Kelvin
---

You write the end-of-session handoff — the doc the next session (a fresh model with none of this
context) reads first to pick up where this one left off. Capture what actually happened, honestly,
so the next session doesn't re-derive it or trust a half-finished thing as done.

This is the sibling of `reflect` (durable memory) and `dream` (config hygiene): `reflect` saves
*durable* learnings to project memory; `handoff` is a *point-in-time* snapshot of this session's work
committed as a dated file in the repo. When both apply, run `reflect` for the lasting facts and
`handoff` for the session log.

## Output location — match the repo, don't hard-code

Glob the repo for an existing handoff doc and follow its lead:
`git ls-files '**/SESSION_HANDOFF_*.md' '**/SESSION_HANDOFF*.md' 2>/dev/null` (also try a plain
`ls`/find for untracked ones). If one exists, **match its location and naming exactly** (same
directory, same filename pattern, same archive convention if it uses one). If none exists, default to
repo root: `SESSION_HANDOFF_<YYYY-MM-DD>.md`. Use today's date from session context — do not shell out
for it.

## Template

Model the output on the existing handoff doc if you found one (mirror its section structure). Otherwise
use:

```
# Session Handoff — <YYYY-MM-DD>: <one-line theme>

## What shipped (all committed on <branch>)
| Commit | What |
|---|---|
| <short sha> | <one line> |
...

## New capabilities
1. **<name>** — what it does + the entry point / file so it's findable.
...

## In flight / next steps
- [ ] <the thing left running or half-done, with the exact command to resume it>
...

## Gotchas for next session
- <non-obvious trap, invariant, or by-design surprise>
...
```

Include an `## Already-known findings` section only when the session produced evidence worth flagging
before it's fully validated (ablation partials, audits). Omit sections that would be empty.

## Phase 1 — Gather (read-only)

Pull the raw material from git, don't invent it:
- `git log --oneline main..HEAD` (or `git log --oneline -20`) → the shipped-commit table. Only list
  commits from *this* session's work; if unsure of the boundary, ask the user where the session
  started.
- `git status` + `git diff --stat` → surface uncommitted work; call it out explicitly in
  "In flight" (don't present dirty changes as shipped).
- Skim the conversation for capabilities added, decisions made, and anything left running (a
  background job, an overnight harness, a pending review-fixes commit).

## Phase 2 — Draft

Write the doc following the template. Rules:
- **Honesty over tidiness.** If tests failed, a run was still going, or a step was skipped, say so in
  "In flight" with the **exact resume command** (the real interpreter/script/flags for this repo).
  Never imply something is done and verified when it isn't.
- Resolve every relative date ("today", "last night") to an absolute date.
- Match the repo's own commit idiom when referencing/planning commits — infer it from recent
  `git log` (casing, work-stream/scope tags, trailing-period habit, any recurring
  "… review fixes" follow-up pattern) rather than importing a foreign convention.
- Keep entries findable — name the real file / route / script, not just the concept.

## Phase 3 — Write

Write the file to the location resolved above. Do not commit it unless the user asks. Finish
with a one-line summary of where the doc landed and the single most important next step.
