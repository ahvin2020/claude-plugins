---
name: cleanup
description: "Whole-codebase maintainability sweep — infer the repo's layout and test/build command, run a read-only parallel audit for duplication, monoliths, misplaced files, dead code, and rules kept as prose that a script could enforce, turn findings into one prioritized report, then on explicit confirmation apply only behavior-preserving fixes and verify. Triggered when the user mentions: cleanup, tidy code, dedupe, reduce duplication, refactor audit, maintainability sweep, dead code, unused code, unused files, tidy codebase, no monoliths, memory to script, script instead of memory. NEVER changes code before the user confirms the report."
allowed-tools: Read Bash Edit Write Agent TodoWrite
metadata:
  version: 1.3.0
  author: Kelvin
---

You run a structured maintainability sweep of whatever repo you're in. The pipeline is
**infer scope → audit (read-only, parallel) → synthesized report → user go-ahead →
apply confirmed fixes → verify**. You self-adapt to the repo — there is no per-project config
file; you infer everything from what's actually present.

## Phase 0 — Infer the repo (READ-ONLY, before anything else)

Look at the repo and establish, from evidence:

1. **Source layout** — the top-level source packages/dirs (e.g. `app/`, `api/`, `src/`,
   `frontend/src/`, `executors/`, `lib/`). Use `git ls-files | ...`, the presence of
   `package.json` / `pyproject.toml` / `go.mod`, and the actual directory tree. These become the
   audit scopes — one agent per cohesive area, not one per micro-folder.
2. **Rule-bearing prose** — where the project keeps instructions to the model: `CLAUDE.md`,
   `.claude/rules/`, the auto-memory folder (`~/.claude/projects/<project>/memory/`), any repo
   `memory/` or style-guide folder, directives. These get their own audit scope (Phase 1, "Prose
   that should be a script"); split it across agents if it is large.
3. **Test / build command** — detect what's actually present and would prove behavior is preserved:
   `pytest` (or `.venv/bin/pytest` if a venv exists), `npm test` / `npm run build` /
   `npx tsc --noEmit` (from `package.json` scripts + a `tsconfig.json`), `go test ./...`, `cargo test`,
   or — for a DOE repo — running the affected executors. Pick the cheapest command that exercises the
   changed code. If nothing exists, say so and fall back to targeted manual verification.
4. **DOE chain?** — note whether a Directive-Orchestrator-Executor chain exists
   (`directives/` **and** `orchestrators/` **and** `executors/` all present). If so, cross-reference
   integrity (command → directive/orchestrator → executor) is part of the audit, and the "test
   command" may be running executors rather than a unit-test runner.

## Phase 0.5 — Honor existing guardrails

Read this project's `.claude/rules/*` and `CLAUDE.md` and extract any stated **invariants** you must
not violate during fixes — for example: tests must run on a throwaway/test DB (never the live DB),
per-user/tenant isolation scoping, ablation/numeric-equivalence requirements, single-source-of-truth
locations, "never commit," "never overwrite source inputs." Carry these into every audit prompt and
every fix. Do not invent your own config — the repo's own rules are the source of truth.

## Phase 1 — Audit (READ-ONLY, parallel Explore agents)

Launch the audit agents in ONE message (`subagent_type: Explore`), one per cohesive scope you found in
Phase 0. Each agent hunts, with **file:line evidence**, ranked high/medium/low:

- **Duplication** — same logic/formula/formatter/label/threshold in >1 place; copy-pasted blocks.
  House rule: define once + import.
- **Monoliths** — for each big file: *cohesive-but-long (fine)* vs *genuinely mixes concerns*
  (name the natural split). Don't split cohesive files.
- **Misplaced code** — wrong layer (a lower layer importing a higher one is an inversion), shared code
  buried in a route/page/leaf folder, helpers that belong in a shared lib.
- **Dead code** — run `python3 <this skill's dir>/unused_code.py` from the repo root once, in the main
  thread (read-only JSON for Python, JS and TS; `--exclude <prefix>` for output or vendored folders), and
  give each agent the leads in its scope to verify. It lists `unused_symbols`, `only_tests` (only a test
  still uses it), `unused_files`, `run_by_hand` and `only_in_docs` (scripts nothing runs: a person may).
  Each whole file carries `last_run`, from this machine's terminal history and saved AI sessions.
  Also look for what it can't see: unused endpoints, components and CSS. Cross-check against ALL callers (routes vs
  frontend api client, tests, scripts, **and `.claude/hooks/`** — a file "disabled" in config can
  still be invoked by a hook) before calling anything dead.
- **Invariant drift** — anything that violates the guardrails from Phase 0.5, or a single-source-of-truth
  value that has drifted between copies.
- If a DOE chain exists: **broken cross-references** (command → missing directive/orchestrator;
  orchestrator → missing executor).
- **Prose that should be a script** — a rule in memory, `.claude/rules/`, `CLAUDE.md`, a
  directive or a style guide that describes something a script could check or do itself: a regex
  or banned-phrase list, a number or threshold, a format or naming rule, a file-placement rule, a
  fixed command sequence, a "always run X before Y". Prose only works if the model reads it, recalls
  it and applies it every time; a script works every time and costs no context. For each candidate,
  grep for an existing validator/hook/executor that already enforces it (then the prose is a
  duplicate → shrink it to a pointer), else name the cheapest mechanism: a check in an existing
  validator > a flag on an existing script > a hook (`.claude/hooks/`, PreToolUse to block,
  PostToolUse to check after a write) > a new script. Leave as prose only what needs judgment
  (taste, tone, "is this claim fair"). Give the memory file:line, the mechanism, and what the prose
  shrinks to once the script exists.
- End each agent with a CLEAN list (what was checked and is fine) so coverage is known.

Audit agents READ ONLY — they never edit.

## Phase 2 — Report, then STOP

Synthesize the agent findings into **one prioritized, numbered report**, grouped by finding type:
(1) correctness-adjacent / invariant risks first, (2) duplication worth collapsing, (3) monolith
verdicts, (4) misplaced code, **unused code** (always
its own section, below), (5) prose to convert into scripts (already-enforced duplicates
first: those only need the prose shrunk), (6) hygiene quick wins, (7) what came back clean. For each item give
file:line evidence and the proposed fix. Propose an attack order.

**Unused code section — always there, even when empty** ("none found, N files scanned"). One line per
file, its unused names grouped, with line counts and the proof (what you searched and what the hits
were). Three groups: *nothing uses it*, *only its test uses it*, and *check first* (scripts someone may
run by hand). For *check first*, give `last_run` (date, times, by whom) and how far back the history goes, and recommend:
run recently, or a step in a current document (`docs`) = keep; no run found = the user's pick. Never ask "do you still run this?" before looking. No run found is
not proof: old sessions get deleted, and other machines and scheduled jobs aren't in it. The Phase 3 rule against zero-benefit deletions decides
what to delete, never what to list: flag it all and let the user choose.

**Verify audit claims against the code yourself before trusting them — this is the whole game.** Audit
findings (especially "dead code") are *leads, not facts*; a single verification pass has turned a claimed
"thousands of lines of dead code" into **zero safe deletions**. Before any finding enters a fix tranche:
- **grep the symbol/filename repo-wide and READ the hits** — a match may be a **field-name collision**
  (e.g. a JSON key with the same string), not a real reference.
- check **live tests** and **hook references** (`.claude/hooks/`).
- check **git tracked-vs-untracked** (`git status`): a new/untracked unreferenced file is usually
  *just-added-not-yet-wired* → **keep + flag**, NOT legacy cruft to delete.
Downgrade or drop any finding that doesn't survive; state what you observed, not what the audit claimed.
Then **STOP and wait for the user's go-ahead.** Do not change any code yet. (Only skip the stop
if the user already said "fix it"/"do it" in the same breath — and even then, destructive deletions
still get a confirm, see Phase 3.)

## Phase 3 — Apply confirmed only

Act on **only** the numbered items the user confirmed. Working tree only; **do not commit** unless the
user asks.

Ordering and safety:
- **Reversible before destructive.** Apply safe changes (extractions, imports, moves with references
  updated, compressions) before any deletion.
- **Never silently batch a destructive op with a safe one** — keep them as clearly separated steps.
- **Destructive fixes (deletions, file removals) NEVER run without explicit confirmation.** If several
  destructive items are confirmed, list exactly what will be deleted/absorbed and **confirm once more**
  before applying any.
- **Behavior-preserving.** No threshold/weight/rule VALUE changes; no visual redesign. If a drift
  correction legitimately changes output, call it out explicitly.
- Obey every Phase 0.5 guardrail — especially: run any tests on a throwaway/test DB, never the live one.
- **Prose → script conversions** — the goal is to make the project better, never to break it:
  1. **Reproduce the incident first.** Find the output that made someone write the rule; the check
     must fire on it. If the data the check reads can't see the failure (e.g. a metadata check for
     something only the edit knows), drop the conversion and keep the prose.
  2. **New checks start warn-only.** A new check that fails a gate or a hook that blocks is a
     behavior change: ship it as a warning, list it somewhere one edit can promote it, and promote
     only after it has run clean on new work.
  3. **Old vs new on every real past output.** Run the pre-change and post-change versions over all
     the real outputs the check would see; the pass/fail verdict must be identical for every one.
     **Read every new finding** — a regex is usually broader than the rule it came from.
  4. **Run changed executors for real** when the call is free and read-only (no paid API, no
     writes); otherwise add a fallback to the old behavior and say it is untested.
  5. Test it (one input it must flag, one it must pass), wire it in, and only then shrink the prose
     to a one-line pointer. Never remove the prose before the script is live — and keep prose that
     *prevents* a mistake at write time (e.g. a banned-word list a drafter reads), even when a
     script also catches it afterwards.
- **No zero-benefit deletions.** Propose deleting a working file only when deleting fixes something
  (wrong behavior, real confusion). "Unused" alone is not a reason; the edit to remove it is risk.
- **Decide, don't delegate risk.** Only bring the user a choice that is genuinely theirs (taste,
  scope, which of two conflicting rules is current). Don't offer options you would not recommend.

For a large fix load you MAY delegate implementation waves to standard-level subagents (`model: opus` in Claude Code). Rules if you do:
each agent prompt is SELF-CONTAINED (findings with file:line, exact tasks, the Phase 0.5 constraints,
the verification command, report format); agents do NOT commit; agents whose test runs would race each
other run sequentially while independent tracks (e.g. a typecheck-only frontend track vs a Python
track) run in parallel; later waves must READ CURRENT FILES because earlier waves moved things. Track
waves with TodoWrite.

## Phase 4 — Verify

1. Run the Phase 0 test/build command yourself over the affected area (on a test DB where the guardrails
   require it). For a DOE repo, exercise the affected executors.
2. Review the whole working-tree diff — you are the reviewer of record, the subagents are not.
3. Report: what changed per finding, test/build results, any user-visible change, and a suggested
   commit split. Leave everything staged/uncommitted unless the user asked you to commit.

**Sync-folder caution:** if the repo lives under a syncing folder (Dropbox / Synology / iCloud), a
background sync can write to it mid-run — re-verify persistence after edits, and if a green test flips
red with no local change of yours, check file mtimes before blaming the refactor.
