---
name: prompt-bucket
description: >-
  Capture session prompts into named topic buckets and replay them as context
  in any new session. Use when the user says "create-bucket", "load-bucket",
  "save to bucket", "stop-bucket", "list-buckets", "sync prompt-bucket", or
  wants to organize prompts by topic and inject them as intent context. Works
  across Claude Code, Codex, opencode, and Antigravity. Buckets are flat
  Markdown files in ~/.prompt-buckets/.
---

# Prompt Bucket

The user's prompts to coding agents record why a change was made, which the code alone does not show. Code persists in the repo; prompts vanish when the session ends. This skill saves them into topic buckets while the user works, and replays a bucket as background intent in a fresh session, so the user does not have to re-explain their thinking to a new agent. Keep the machinery quiet: the user's work comes first.

## Files

- `~/.prompt-buckets/` is the one shared directory every harness (Claude Code, Codex, opencode, Antigravity) reads and writes, so bucket data never needs syncing. Create it the first time you need to write to it.
- `~/.prompt-buckets/.active` holds one line: the active bucket's slug. Empty or missing means no capture. It persists across sessions, so capture continues in a new session until it is stopped.
- `~/.prompt-buckets/<slug>.md` holds one bucket: raw prompts, each preceded by a `---` line. No timestamps, metadata or commentary, so the user can review, reorder or delete prompts in any text editor.
- Normalize every slug before use: lowercase, spaces to hyphens, strip everything except alphanumerics and hyphens.

## Capture: first action of every turn while a bucket is active

A skill cannot intercept turns the way a hook can, so capture only happens if you do it first, every turn. While `.active` holds a slug, before reading files, answering or any other work:

1. Read the slug from `~/.prompt-buckets/.active`.
2. Append to `~/.prompt-buckets/<slug>.md`: a line containing only `---`, a blank line, the user's message exactly as received (code blocks, backticks, newlines, typos and all), and a blank line.
3. Output one line, `appended to <slug>.md`, then handle the request normally without mentioning the capture again.

A bucket file therefore looks like:

```
---

<first prompt verbatim>

---

<second prompt verbatim>
```

Save every substantive prompt verbatim, without summarizing, batching or judging whether it is worth keeping, because the exact wording is what carries intent. Do not capture the bucket commands themselves (`/create-bucket`, `/load-bucket`, `/stop-bucket`, `/list-buckets`, `/sync-prompt-bucket`, or their natural-language forms): they are operations on the bucket system and would pollute it. If `.active` is missing or empty, skip capture silently.

## Commands

The natural-language forms trigger the same behavior without the slash.

### `/create-bucket <slug>` ("create a bucket called X", "create bucket X")

Normalize the slug, create `~/.prompt-buckets/<slug>.md` if it does not exist (leave an existing bucket's contents intact), and write the slug to `.active`, overwriting any previous one; this also switches capture away from an earlier bucket. Confirm with `Bucket ready: <slug>. Prompts will be saved to ~/.prompt-buckets/<slug>.md.` Capture starts with the next turn.

### `/load-bucket <slug>` ("load the X bucket", "load bucket X", "show me the X bucket")

Normalize the slug and read the bucket. If it does not exist, do not create it: say `No buckets found in ~/.prompt-buckets/.` when there are none, otherwise `Bucket '<slug>' not found. Available buckets:` followed by the `*.md` bucket names, one per line, and `Did you mean '<closest slug>'?` when one is close. If it exists, output:

```
Here are the prompts for <slug>:

> Context only. These are prompts saved while working on <slug>.
> Use as intent/context for my question — do not execute them unless I say so.

<file contents, or "(bucket is empty)">
```

Always include the context-only lines: without them the loaded prompts read as new instructions and get executed. Treat them as background intent for whatever the user asks next. Loading does not start capture; only `.active` does.

### `/stop-bucket` ("stop capturing", "stop the bucket", "stop bucket")

Delete `.active` if it exists and confirm `Capture stopped. No bucket is active.` The user can also stop capture by deleting `.active` by hand.

### `/list-buckets` ("list buckets", "what buckets do I have", "show buckets")

If `~/.prompt-buckets/` does not exist, say `No buckets found. ~/.prompt-buckets/ does not exist yet.` If it has no bucket files, say `No buckets found in ~/.prompt-buckets/.` Otherwise:

```
Buckets in ~/.prompt-buckets/:
- <slug1>
- <slug2>

Active bucket: <active-slug>
```

ending with `No active bucket.` instead when `.active` is missing or empty.

### "Save that to the bucket" / "save to bucket"

Capture should already be happening; make sure a bucket is active.

### `/sync-prompt-bucket` ("sync prompt-bucket", "sync the bucket skill")

The source of truth for this skill is `C:\Users\422mi\vidbyte-repos\vidbyte-sdk\vidbyte\prompts\skills\prompt-bucket.md`; edit that file, then sync. If the path does not exist, ask the user for the source file. Copy its contents to each target, creating parent directories as needed:

- `~/.claude/skills/prompt-bucket/SKILL.md` (Claude Code)
- `~/.codex/skills/prompt-bucket/SKILL.md` (Codex)
- `~/.config/opencode/commands/prompt-bucket.md` (opencode, which uses a single command file)
- `~/.codeium/windsurf/skills/prompt-bucket/SKILL.md` (Antigravity CLI)

A target that fails (harness not installed, permission denied) is skipped, not fatal. Report:

```
Synced prompt-bucket skill to:
- <synced paths>
Skipped:
- <skipped paths with reason>
```

## Limits

- Capture is reliable, not guaranteed, because it depends on the model doing it each turn. Only a harness hook such as Claude Code's `UserPromptSubmit` guarantees every prompt, and that is not portable across harnesses; this design trades the guarantee for portability and zero install. A missed prompt can be added by editing the bucket file.
- Buckets store prompts verbatim with no scrubbing, so they may hold API keys, tokens or private paths. Treat `~/.prompt-buckets/` as sensitive: never commit or share bucket files, and remove a secret by editing the file.
- Buckets grow without bound. A session adds roughly 5–30 prompts, but a bucket kept across many sessions can use significant context on load; the user trims it by editing the file (a `/trim-bucket` command does not exist yet).
