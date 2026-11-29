"""FILE: tests/features/claude_code_agent/test_claude_code_live.py

PURPOSE: Opt-in live tests of ClaudeCodeHarnessAgent against the real Claude Code on this machine: two turns on one agent with a JSON schema, proving that the first run starts a session, the second resumes it and remembers the first turn, structured output arrives through --json-schema with every built-in tool off and the isolation flags on, the instructions file is read, and usage, per-run cost, session cost and model come back as observed; and that persist_session=False turns leave no transcript named for their session id under any Claude config folder (after a persisted control turn proves the search finds one) and no copy of a canary word from their prompt in any file changed under those folders during the turns.
ROLE IN CODEBASE: The end-to-end check that the offline stand-in (fake_claude.py) still matches the real program. It is skipped unless VIDBYTE_LIVE_CLAUDE_CODE=1, so the gate and remote CI never spend model calls.
ARCHITECTURE NOTE: ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN are removed from this process's environment for the test, so Claude Code uses the machine's own Claude login, as a Claude subscriber's would. The model defaults to the haiku alias (about $0.001 per turn, five turns); VIDBYTE_LIVE_CLAUDE_CODE_MODEL overrides it.
COMMON MODIFICATION PATTERNS: Keep it to a few cheap turns; a new behaviour belongs in the offline tests, with the live shape recorded in the design doc.
KNOWN EDGE CASES: It needs a signed-in Claude Code on PATH (`claude auth login`); without one it fails with NOT_AUTHENTICATED, which is itself the live check of that path. The agent's temporary folder is removed by close() at the end.
RELATED DOCS: docs/design/claude-code-harness-agent.md section 4
TESTS: VIDBYTE_LIVE_CLAUDE_CODE=1 PYTHONPATH=$(pwd) python -m pytest -q tests/features/claude_code_agent/test_claude_code_live.py
"""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

import pytest

from vidbyte.agents.claude_code import (
    ClaudeCodeHarnessAgent,
    ClaudeCodeHarnessAgentSettings,
)

LIVE = os.environ.get("VIDBYTE_LIVE_CLAUDE_CODE") == "1"
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"], "additionalProperties": False}

pytestmark = pytest.mark.skipif(not LIVE, reason="set VIDBYTE_LIVE_CLAUDE_CODE=1 to run two real Claude Code turns on this machine's login")


@pytest.mark.asyncio
async def test_two_real_turns_share_one_isolated_session(monkeypatch: pytest.MonkeyPatch) -> None:
    # Use this machine's Claude login, never a key from the environment.
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    agent = ClaudeCodeHarnessAgent(
        ClaudeCodeHarnessAgentSettings(
            name="live-check",
            instructions="You are a terse test assistant. Always answer through the structured output.",
            model=os.environ.get("VIDBYTE_LIVE_CLAUDE_CODE_MODEL", "haiku"),
            output_schema=SCHEMA,
            timeout_seconds=180.0,
        )
    )
    try:
        first = await agent.arun("Remember the codeword PLUM for later. For now set answer to the single word ok.")
        second = await agent.arun("What codeword did I ask you to remember? Put just the codeword in answer.")
        assert agent.workspace is not None and list(agent.workspace.iterdir()) == []
    finally:
        agent.close()

    assert first.output is not None and second.output is not None
    assert "plum" in second.output["answer"].lower()
    assert second.session_id == first.session_id
    assert first.usage.output_tokens > 0 and second.usage.output_tokens > 0
    assert first.model.startswith("claude-") and second.model.startswith("claude-")
    assert first.cost_usd is not None and first.cost_usd > 0
    assert second.cost_usd is not None and second.session_cost_usd is not None
    assert second.session_cost_usd > second.cost_usd


def claude_roots() -> set[Path]:
    # Claude Code's config folder (CLAUDE_CONFIG_DIR, else ~/.claude) plus every
    # other ~/.claude* folder or file, so a second account folder or
    # ~/.claude.json cannot hide a copy.
    roots = {Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser()} if os.environ.get("CLAUDE_CONFIG_DIR") else set()
    roots.update(Path.home().glob(".claude*"))
    return roots


def transcripts_named(session_id: str) -> list[Path]:
    # Claude Code keeps a session's transcript as projects/<folder>/<id>.jsonl.
    return sorted(found for root in claude_roots() if root.is_dir() for found in (root / "projects").glob(f"**/*{session_id}*"))


def file_holds(path: Path, needle: bytes) -> bool:
    # Read in chunks that overlap by the needle's length, so a large history
    # file is searched whole without loading it at once.
    tail = b""
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            if needle in tail + chunk:
                return True
            tail = chunk[-len(needle) :]
    return False


def files_holding(text: str, since: float) -> list[Path]:
    # Every file under the Claude roots changed since the turns began, checked
    # for the text; files that vanish or cannot be read mid-walk are skipped.
    needle = text.encode("utf-8")
    found: list[Path] = []
    for root in claude_roots():
        paths = [root] if root.is_file() else [Path(folder) / name for folder, _folders, names in os.walk(root) for name in names]
        for path in paths:
            try:
                if path.stat().st_mtime >= since and file_holds(path, needle):
                    found.append(path)
            except OSError:
                continue
    return sorted(found)


@pytest.mark.asyncio
async def test_live_non_persisted_turn_leaves_no_transcript(monkeypatch: pytest.MonkeyPatch) -> None:
    # Use this machine's Claude login, never a key from the environment.
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    model = os.environ.get("VIDBYTE_LIVE_CLAUDE_CODE_MODEL", "haiku")

    # Control: a persisted turn does leave a transcript, and a copy of its own
    # canary word, that the searches find, so empty searches below mean "not
    # saved", not "looked in the wrong place".
    kept_canary = f"canary{uuid.uuid4().hex}"
    kept_since = time.time() - 2.0
    control = ClaudeCodeHarnessAgent(ClaudeCodeHarnessAgentSettings(name="live-control", instructions="You are a terse test assistant.", model=model, timeout_seconds=180.0))
    try:
        kept = await control.arun(f"Reply with the single word ok. Ignore this tag: {kept_canary}")
        saved = transcripts_named(kept.session_id)
        copies = files_holding(kept_canary, kept_since)
    finally:
        control.close()
    assert saved, "the persisted control turn left no transcript where the search looks; fix transcripts_named before trusting the check below"
    assert copies, "the persisted control turn's prompt was found in no file; fix files_holding before trusting the check below"
    for path in saved:
        if path.is_file():
            path.unlink(missing_ok=True)

    # The unsaved turns carry a canary word that appears nowhere else, so any
    # file holding it afterwards is a copy of their prompt.
    canary = f"canary{uuid.uuid4().hex}"
    since = time.time() - 2.0
    hidden = ClaudeCodeHarnessAgent(ClaudeCodeHarnessAgentSettings(name="live-unsaved", instructions="You are a terse test assistant.", model=model, timeout_seconds=180.0, persist_session=False))
    try:
        first = await hidden.arun(f"Reply with the single word ok. Ignore this tag: {canary}")
        second = await hidden.arun(f"Reply with the single word ok. Ignore this tag: {canary}")
        assert hidden.workspace is not None and list(hidden.workspace.iterdir()) == []
    finally:
        hidden.close()

    # Each turn started its own session, and neither left a transcript.
    assert hidden.session_id is None
    assert first.session_id != second.session_id
    assert transcripts_named(first.session_id) == []
    assert transcripts_named(second.session_id) == []
    # No file changed under any Claude folder holds the prompt.
    assert files_holding(canary, since) == []
