# Release 0.4.4: Claude Code runs that save no transcript

`vidbyte-sdk` 0.4.3 runs every `ClaudeCodeHarnessAgent` turn with a fresh `--session-id`, so Claude Code saves a transcript of each run under the user's Claude config folder. A caller that runs private prompt steps on a user's own Claude Code, such as vidbyte-cli, needs a turn that leaves no transcript on disk. This release adds one opt-in setting, so it is a patch release: no export is added, removed, or renamed, and every existing default is unchanged.

## What 0.4.4 changes

- `ClaudeCodeHarnessAgentSettings.persist_session` (default `True`). `False` sends `--no-session-persistence`, the agent keeps no session id (every run starts a new session and its cost total starts from zero), and `session_id` with `persist_session=False` is refused at construction.
- `ClaudeCodeFlag.NO_SESSION_PERSISTENCE` and `ClaudeCodeCommandRequest.persist_session` carry the switch to the command line, before the session flag.
- The opt-in live test (`VIDBYTE_LIVE_CLAUDE_CODE=1`) runs a persisted control turn and two unsaved turns and checks that no transcript named for an unsaved run's session id appears and that no file changed under any Claude config folder holds a canary word from the unsaved prompts, each search first proven on the control; it passed on Claude Code 2.1.332.
- Every literal that names the version moves from 0.4.3 to 0.4.4: `pyproject.toml`, `vidbyte/__init__.py`, the CLI fallback, the MCP server default, the MCP `clientInfo`, `README.md`, `llms.txt`, the bug template, and the regenerated `contracts/sdk-public-api.json`.

## Release steps

Merge, push the tag `v0.4.4` on the merge commit, and dispatch `publish.yml` on that tag. The workflow reruns CI and waits for approval on the `pypi` environment before uploading through trusted publishing. Release only with the owner's go-ahead.

## Downstream

vidbyte-cli feature-detects `persist_session` on the installed SDK and refuses the runs that need it on 0.4.3, so the CLI can ship before this release; raising the CLI's floor to `>=0.4.4` follows once 0.4.4 is on PyPI.
