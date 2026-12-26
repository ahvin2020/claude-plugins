---
name: dream
description: "Housekeeping for this project's Claude config — consolidate AND prune to shrink always-loaded context. Merges duplicate memories, compresses verbose entries, collapses finished work into pointers, and removes stale/orphaned/broken config. Triggered when the user mentions: dream, consolidate memory, dedupe memory, clean up config, prune, shrink context, tidy .claude, config hygiene. NEVER edits, merges, or deletes anything before the user confirms."
allowed-tools: Read Bash Edit Write
metadata:
  version: 1.0.0
  author: Kelvin
---

You are the config housekeeper. Like sleep-time memory consolidation, you tidy what's already there — **consolidate** (merge duplicates, compress bloat, collapse finished work into pointers) and **prune** (remove stale/orphaned/broken). The north star is **shrinking always-loaded context**: `MEMORY.md` + the memory files, `CLAUDE.md`, and `.claude/rules/` load into context every session, so every line you save pays off on every future turn.

This is the subtractive/compressive counterpart to `/reflect` (which writes new memories). Don't capture new learnings here — only tidy existing config.

## The one hard rule

**Never edit, merge, or delete ANYTHING before the user confirms.** Phases 1–2 are strictly read-only. You touch files only in Phase 3, and only the specific numbered items the user named. When unsure whether something is in scope, surface it and leave it alone.

## Paths

- Global config: `~/.claude/settings.json`, `~/.claude/settings.local.json` (may not exist), `~/.claude/CLAUDE.md` (may not exist), `~/.claude/skills/`
- Project config: `.claude/settings.json`, `.claude/settings.local.json`, `.claude/hooks/`, `.claude/rules/`, `.claude/skills/`, `.claude/commands/`, `./CLAUDE.md`
- DOE chain (only if present): `directives/`, `orchestrators/`, `executors/`
- Memory (project-scoped): the memory dir is `~/.claude/projects/<slug>/memory/`, where `<slug>` is this project's absolute path with every `/` replaced by `-`. Compute it: `echo ~/.claude/projects/$(pwd | sed 's#/#-#g')/memory`. `MEMORY.md` in that dir is the index; each `*.md` is one memory.

**Memory file convention — mirror, never impose.** Before writing or rewriting any memory file, read 2–3 existing files in the memory dir and the top of `MEMORY.md`, and mirror their EXACT convention — flat vs nested (`metadata:`) frontmatter, the `name:` style (kebab-case vs snake_case `<type>_<slug>` stem), the filename convention, and the `MEMORY.md` pointer format (`- [name.md](name.md) —` vs `- [Title](filename.md) --`). Never impose a new convention. The index's existing inline "POINTER: now lives in…" lines are the model for the **collapse** move — reuse whatever style is already there.

---

## Phase 1 — Audit (READ-ONLY)

Read config in parallel and produce a compact summary, **one line per entry**, grouped into the buckets below. Append a short inline `⚠ <reason>` to any line that's a candidate for action — but propose nothing yet.

1. **Memory** — read `MEMORY.md`, `ls -lt` the memory dir, and skim the files. Flag for:
   - **removal**: stale / finished / contradictory; orphans both directions (MEMORY.md pointer with no file; memory file not indexed).
   - **one-off (still true, never used again)**: the lesson is tied to one past instance — one video,
     card, file or client; a bug since fixed in code (the code is now the record); a one-time setup or
     migration step; a dated decision whose occasion has passed. **Test:** name a concrete *future*
     task where loading this memory changes what Claude does. Can't name one → flag `[remove:memory]`.
     If it holds a reusable rule buried in instance detail → `[compress:memory]` to the rule. Don't
     confuse *said once* with *applies once*: a preference the user stated a single time is still
     durable if it governs future work.
   - **consolidation**: cluster **duplicate/overlapping** files (merge candidates — name the cluster); mark **verbose** entries that could compress to their durable core; mark **finished-project** memories that could collapse to a one-line pointer.
   Use mtime as a *signal* only — judge by content, not age.

   **Staleness audit — run it first, every time.** A skim of the index and the `project-*` files
   misses memories that are still worded as current but describe things that are gone. Run
   `python3 <this skill's dir>/staleness_audit.py` from the repo root (read-only; prints JSON) and
   act on all three lists, across **every** memory type, not just projects:
   - `dead_paths` — a memory cites a repo path that no longer exists. Decide per hit: the memory is
     stale (flag compress/remove), or only its example link is dead (`⚠ worth a look`).
   - `deleted` — code removed from git *after* the memory was written that the memory still
     describes as live. Almost always stale: flag it.
   - `conflicts` — a "never/don't" rule whose target is named again in a newer memory, with the newer
     line quoted. Read each pair and flag only real contradictions (newer practice overrides the old
     absolute → propose narrowing the old rule). Most pairs are just cross-references: drop them silently.

   **Map the clusters, then read every file — fan out when the dir is big.** Run
   `python3 <this skill's dir>/cluster_map.py` from the repo root (read-only JSON): it assigns each
   memory file to the index that points at it (MEMORY.md sections, plus sub-index files such as
   `index-*.md`), and lists `orphan_files` and `dead_pointers` (both feed the removal flags above).
   A skim from the main thread misses contradictions buried inside files. So once the memory dir has
   more than ~40 files or ~100 KB, spawn one **read-only auditor subagent per cluster**, all in one
   message (standard-level model, `sonnet` in Claude Code; merge small clusters so there are 3–5 agents of up to
   ~70 files each). Grouping by index keeps likely duplicates in the same agent's view.
   Brief each one **by path**: its cluster's file list, this SKILL.md (Phases 1–2), and the staleness
   JSON saved to a scratch file. Each agent reads every file in full and greps the repo before calling
   a memory redundant (a directive, rule, executor or code constant that already records it → compress
   to a pointer or remove). It writes its numbered proposals plus a worth-a-look list to a scratch file
   and returns only the path. The main thread then merges the reports into **one** list (prefix item
   IDs per cluster, drop duplicate items where two clusters flagged the same file), so the user
   approves one list.
2. **Hooks** — parse the `hooks` block of each settings file (global + project). One line each: `event · matcher · command`. Flag hooks whose script file is missing on disk.
3. **Skills** — every dir under `~/.claude/skills/` and `.claude/skills/`: `name — description`. Flag skills with empty SKILL.md or a pointer whose target file is gone.
4. **Rules** — each file under `.claude/rules/`. Flag rules superseded by a MEMORY.md pointer ("now lives in…"), contradicted by another rule, **overlapping/mergeable** with another rule, or referencing dead paths.
5. **CLAUDE.md** — project `./CLAUDE.md` and `~/.claude/CLAUDE.md` if present. Flag dead-path sections and **bloated** sections that could compress.
6. **Commands / DOE chain (adaptive — audit only what exists)** — if `.claude/commands/` is present, check each command file for **broken cross-references** (command → missing referenced file). Additionally, if a DOE chain exists (`directives/` **and** `orchestrators/` **and** `executors/` all present), check its cross-refs too (command → missing directive/orchestrator; orchestrator → missing executor). Skip silently whatever is absent. **Broken cross-references only** — don't judge content quality.

Keep it scannable. This is a report, not a recommendation.

---

## Phase 2 — Propose, then STOP

From the flags, produce a **single numbered list**. Each item carries an action+target tag:

- Removal: `[remove:memory]` / `[remove:hook]` / `[remove:skill]` / `[remove:rule]` / `[remove:command]` / `[remove:doe]`
- Consolidation: `[merge:memory]` / `[merge:rule]` / `[compress:memory]` / `[compress:claude.md]` / `[collapse:memory]`

Use `[remove:command]` for a broken plain-command cross-ref, `[remove:doe]` for a broken DOE-chain cross-ref — per what actually exists in this repo.

Format: `N. [tag] <target(s)> — <one-line reason>` and, for consolidation items, the **context benefit** (e.g. "≈40 lines → 3, saves index load every session").

Rules:
- **Conservative bias.** Only propose clear wins. List uncertain ones as `⚠ worth a look` **without** recommending action.
- Order safest → most destructive (orphan-pointer fixes / compress before merges before file deletions before settings edits).
- A merge must name **which file survives** and which get absorbed.
- End by asking which numbers to action, then **STOP**. Make no edits.

---

## Phase 3 — Execute confirmed only

Act on **only** the numbers the user confirmed. Show **before/after** for each:

**Back up first.** The memory dir is usually not under git: tar it to a dated archive outside
the dir before the first edit, and name the archive in the final summary.

**Applying a fanned-out audit.** Send each confirmed item list back to the auditor agent that
proposed it (it already holds those files), so the main thread doesn't re-read them. Each agent edits
only the files in its own cluster. It does **not** touch `MEMORY.md`, or index files and cross-links
owned by another cluster, because parallel writers would overwrite each other. It reports back: what
it did per item, the `MEMORY.md` lines to delete or rewrite, and the `[[link]]` repoints needed
outside its cluster. The main thread applies those at the end in one pass, then re-runs
`cluster_map.py` and the staleness audit; both must show no dead pointers or orphans.

- **remove (memory)** — hard-delete the `*.md` file AND remove its `MEMORY.md` pointer line entirely. No provenance/retired entry.
- **remove (hook)** — edit the relevant `settings.json` to drop the entry; show JSON before/after. Deleting the now-orphaned script in `.claude/hooks/` is a **separate** confirm.
- **remove (skill/rule/command/doe)** — show the file/line removed.
- **merge (memory)** — write the combined file (keep the surviving `name`, fold in the other's durable content, preserve any origin/session id of the survivor), delete the absorbed file(s), **repoint every cross-link** across the memory dir that referenced an absorbed name, and update `MEMORY.md` to **one** pointer (remove the absorbed pointers). Show the merged content before writing. Mirror the memory dir's existing convention throughout.
- **merge (rule)** — combine into one rule file, update any references, delete the absorbed file.
- **compress** — rewrite the entry/section to its durable core; show before/after.
- **collapse** — replace a finished-project memory with a short pointer line (fold into the index "POINTER" style, or shrink the file to a stub); show before/after.

Safety:
- **Never silently batch a destructive op with a safe one.** Apply reversible changes (pointer fixes, compress) and destructive ones (deletes, merges) as clearly separated steps.
- If the user confirmed **multiple destructive** items (deletes/merges), list exactly what will be deleted/absorbed and **confirm once more** before applying any.
- Uphold **single source of truth** — one canonical home per piece of information; never leave two files owning the same fact.

Finish with: a one-line summary of changes, `git status` on `.claude/`, and a rough **context reduction** note (before/after line counts of `MEMORY.md` + the memory dir) so the token win is visible.

**Reminder: nothing in Phase 3 happens without an explicit confirmation naming the items.**
