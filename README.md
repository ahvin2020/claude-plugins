# session-kit — session-lifecycle & hygiene skills for Claude Code

A Claude Code plugin marketplace bundling four generic, self-adapting
session/config skills that work in **any** project with zero per-project config:

| Skill | Invoke | What it does |
|---|---|---|
| **dream** | `/session-kit:dream` | Config hygiene — consolidate + prune always-loaded context (memory, rules, CLAUDE.md, DOE cross-refs). Propose-then-confirm. |
| **reflect** | `/session-kit:reflect` | Capture durable session learnings into project memory, mirroring the repo's existing memory convention. Propose-then-confirm. |
| **handoff** | `/session-kit:handoff` | Write a dated `SESSION_HANDOFF` doc (git-driven, honest) for the next session. |
| **cleanup** | `/session-kit:cleanup` | Maintainability sweep — infer layout + test/build cmd, read-only audit, prioritized report, then apply only confirmed behavior-preserving fixes. |

Marketplace name: `session-kit`. Plugin name: `session-kit`. So the install target is
`session-kit@session-kit` and skills invoke as `/session-kit:dream`, `/session-kit:reflect`,
etc. All four are also model-invoked from their `description:` trigger cues (e.g. saying
"let's do a handoff" fires `handoff`).

---

## Install (any machine)

```sh
claude plugin marketplace add ahvin2020/claude-plugins
claude plugin install session-kit@session-kit
```

That's it — the skills are now available in every project. The plugin is fetched into
Claude Code's own runtime cache; you do **not** need a local clone to use it.

Anyone can install with the same two commands above. If you fork this repo, point the
marketplace `add` at your own fork slug (`<your-user>/claude-plugins`) instead of
`ahvin2020/claude-plugins`.

An editable-source clone is **optional**, only needed if you want to edit the skills:

```sh
git clone https://github.com/ahvin2020/claude-plugins ~/dev/claude-plugins
```

## Update loop

After editing a skill in the source clone:

1. Edit the `SKILL.md`.
2. **Bump the version** in BOTH `plugins/session-kit/.claude-plugin/plugin.json` and
   `.claude-plugin/marketplace.json` (keep them in sync).
3. `git push`.
4. Pull it into the runtime:
   ```sh
   claude plugin marketplace update session-kit       # refresh the catalog first
   claude plugin update session-kit@session-kit       # note: the @marketplace form is required
   ```
   (or, inside Claude Code, `/plugin marketplace update` then update the plugin). Restart
   the session to apply. Plain `claude plugin update session-kit` fails with "not found" —
   use `session-kit@session-kit`.

## Editing & adding skills — the two-copy model

There are two copies of every skill and it matters which you touch:

- **Editable source** — this repo (`~/dev/claude-plugins/…`). This is what you edit and
  push. Nothing here affects a running session until it's published + pulled.
- **Runtime cache** — Claude Code's internal copy, populated by `install`/`update`. This
  is what actually loads in sessions. Never hand-edit it; it gets overwritten on update.

**Modify a skill:** edit its `SKILL.md` in the source repo, bump the version (both
manifests), push, `claude plugin marketplace update session-kit` then `claude plugin update session-kit@session-kit`.

**Add a new skill:** create `plugins/session-kit/skills/<name>/SKILL.md`. Skills are
**auto-discovered** from the skills dir — you do **not** need to edit `marketplace.json`
or `plugin.json` to register a new skill (bump the plugin version so the update is picked
up). Write a strong `description:` with **"Triggered when the user mentions: …"** cues so
the skill model-invokes on natural phrasing, not just its slash command.

**Test a change locally before publishing** — point Claude Code straight at the source
plugin dir, no install/push needed:

```sh
claude --plugin-dir ~/dev/claude-plugins/plugins/session-kit
```

and inside the session run `/reload-plugins` after each edit to pick it up.

**Validate manifests:**

```sh
claude plugin validate ~/dev/claude-plugins/plugins/session-kit   # the plugin
claude plugin validate ~/dev/claude-plugins                       # the marketplace
```
