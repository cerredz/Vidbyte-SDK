"""FILE: tests/features/claude_code_agent/test_claude_code_persist_session.py

PURPOSE: Tests of ClaudeCodeHarnessAgentSettings.persist_session, the option that turns Claude Code's session saving off (docs/design/release-0-4-4.md). With persist_session=False every run sends the bare switch --no-session-persistence before the session flag, settings that also name a saved session_id are refused at construction, and the agent keeps no session id after a run, so the next run starts a new session (--session-id with a fresh UUID) and never tries to resume one that was never saved.
ROLE IN CODEBASE: The definition of done for the persist_session option. Callers rely on this option to keep private prompt text out of the user's saved Claude Code sessions, so a flag that is silently not sent leaks the text, and a resume of an unsaved session breaks every second step.
ARCHITECTURE NOTE: Test names start with their category: unit (settings validation), argv (ClaudeCodeCommand.argv built directly from a ClaudeCodeCommandRequest), request (record validation), agent (runs against the offline stand-in), hidden (assumptions a caller makes without stating them), concurrency, error (error contracts) and fake (the stand-in honours the switch, which the agent tests depend on). New names (the field, the enum member) are looked up inside each test, never at import time, so a missing implementation fails each test on its own rather than breaking collection.
FUNCTION INVENTORY: option() reads one parsed option from a stand-in log record; request() builds a ClaudeCodeCommandRequest with test defaults; no_persistence_flag() looks up the new enum member; one test per rule.
COMMON MODIFICATION PATTERNS: A new rule of the option gets one test here under the matching category prefix, and is picked up by scripts/test-claude-code-persist-session.py without change.
KNOWN EDGE CASES: The stand-in writes no session file when --no-session-persistence is present (fake_claude.py), exactly as the live canary showed for Claude Code 2.1.327, so an agent that wrongly resumes after a non-persisted run fails with "No conversation found" here as it would for real.
RELATED DOCS: docs/design/release-0-4-4.md; tests/features/claude_code_agent/FEATURE.md
TESTS: PYTHONPATH=$(pwd) python -m pytest -q tests/features/claude_code_agent/test_claude_code_persist_session.py
"""

from __future__ import annotations

import asyncio
import dataclasses
import uuid
from pathlib import Path
from typing import Any

import pytest

from tests.features.claude_code_agent.claude_code_support import (
    SCHEMA,
    ClaudeSandbox,
    settings,
)
from vidbyte.agents.claude_code import (
    ClaudeCodeAgentError,
    ClaudeCodeFailureKind,
    ClaudeCodeHarnessAgent,
    ClaudeCodeHarnessAgentSettings,
)
from vidbyte.agents.claude_code.command import ClaudeCodeCommand
from vidbyte.lib.dataclasses.claude_code import ClaudeCodeCommandRequest
from vidbyte.lib.enums.claude_code import ClaudeCodeEffort, ClaudeCodeFlag
from vidbyte.lib.errors import ConfigurationError, VidbyteSdkError

SWITCH = "--no-session-persistence"
SESSION_FLAGS = ("--session-id", "--resume")
ISOLATION_SWITCHES = ("--print", "--verbose", "--safe-mode", "--strict-mcp-config", "--disable-slash-commands")
SETTINGS_FIELD = "ClaudeCodeHarnessAgentSettings.persist_session"
REQUEST_FIELD = "ClaudeCodeCommandRequest.persist_session"
BAD_BOOLS = (0, 1, "false", "False", "true", None, 0.0, "", [], (True,))


def option(record: dict[str, Any], name: str) -> Any:
    return record["options"].get(name)


def request(**overrides: Any) -> ClaudeCodeCommandRequest:
    # A full request with every optional choice made, so the argv carries
    # every flag the command can send; persist_session is always explicit.
    fields: dict[str, Any] = {
        "launcher": ("claude",),
        "instructions_file": Path("instructions.md"),
        "allowed_tools": ("Read", "Grep"),
        "model": "claude-haiku-5-5",
        "effort": ClaudeCodeEffort.HIGH,
        "output_schema_json": '{"type":"object"}',
        "session_id": str(uuid.uuid4()),
        "resume": False,
        "persist_session": True,
    }
    fields.update(overrides)
    return ClaudeCodeCommandRequest(**fields)


def no_persistence_flag() -> ClaudeCodeFlag:
    return getattr(ClaudeCodeFlag, "NO_SESSION_PERSISTENCE")


def session_flag_index(argv: tuple[str, ...]) -> int:
    (index,) = [position for position, element in enumerate(argv) if element.split("=", 1)[0] in SESSION_FLAGS]
    return index


# ---------------------------------------------------------------- unit


def test_unit_persist_session_defaults_to_true() -> None:
    assert settings().persist_session is True
    (spec,) = [item for item in dataclasses.fields(ClaudeCodeHarnessAgentSettings) if item.name == "persist_session"]
    assert spec.default is True


def test_unit_persist_session_accepts_true_and_false() -> None:
    assert settings(persist_session=True).persist_session is True
    assert settings(persist_session=False).persist_session is False


@pytest.mark.parametrize("value", BAD_BOOLS, ids=repr)
def test_unit_non_bool_persist_session_is_refused_naming_the_field(value: Any) -> None:
    with pytest.raises(ConfigurationError) as caught:
        settings(persist_session=value)
    assert caught.value.details.get("field") == SETTINGS_FIELD
    assert SETTINGS_FIELD in str(caught.value)


def test_unit_saved_session_with_persistence_off_is_refused(tmp_path: Path) -> None:
    # The workspace is set, so only the new rule can refuse these settings.
    with pytest.raises(ConfigurationError) as caught:
        settings(workspace=tmp_path, session_id=str(uuid.uuid4()), persist_session=False)
    error = caught.value
    assert error.details.get("field") in {"ClaudeCodeHarnessAgentSettings.session_id", SETTINGS_FIELD}
    assert "session_id" in str(error) and "persist_session" in str(error)


def test_unit_saved_session_with_persistence_off_and_no_workspace_is_refused() -> None:
    with pytest.raises(ConfigurationError):
        settings(session_id=str(uuid.uuid4()), persist_session=False)


def test_unit_saved_session_with_persistence_on_is_allowed(tmp_path: Path) -> None:
    saved = str(uuid.uuid4())
    value = settings(workspace=tmp_path, session_id=saved, persist_session=True)
    assert (value.session_id, value.persist_session) == (saved, True)


def test_unit_persistence_off_with_a_workspace_and_no_session_is_allowed(tmp_path: Path) -> None:
    value = settings(workspace=tmp_path, persist_session=False)
    assert (value.workspace, value.session_id, value.persist_session) == (tmp_path.resolve(), None, False)


def test_unit_flag_member_is_the_bare_switch() -> None:
    assert no_persistence_flag() == SWITCH
    assert no_persistence_flag().value == SWITCH


# ---------------------------------------------------------------- argv


def test_argv_persistence_off_adds_the_switch_exactly_once_as_a_bare_element() -> None:
    argv = ClaudeCodeCommand.argv(request(persist_session=False))
    assert argv.count(SWITCH) == 1
    assert not any(element.startswith(SWITCH + "=") for element in argv)


def test_argv_persistence_off_puts_the_switch_before_the_session_flag_which_stays_last() -> None:
    argv = ClaudeCodeCommand.argv(request(persist_session=False))
    assert argv.index(SWITCH) < session_flag_index(argv)
    assert session_flag_index(argv) == len(argv) - 1


def test_argv_persistence_on_sends_no_switch() -> None:
    argv = ClaudeCodeCommand.argv(request(persist_session=True))
    assert SWITCH not in argv
    assert not any(element.startswith(SWITCH) for element in argv)
    assert session_flag_index(argv) == len(argv) - 1


def test_argv_switch_is_the_only_difference_between_the_two_modes() -> None:
    # Same session id and choices: removing the switch must give exactly the
    # persisted argv, so no isolation flag or other option moved or vanished.
    session = str(uuid.uuid4())
    persisted = ClaudeCodeCommand.argv(request(session_id=session, persist_session=True))
    unsaved = ClaudeCodeCommand.argv(request(session_id=session, persist_session=False))
    assert len(unsaved) == len(persisted) + 1
    assert tuple(element for element in unsaved if element != SWITCH) == persisted


def test_argv_isolation_flags_are_unchanged_when_persistence_is_off() -> None:
    argv = ClaudeCodeCommand.argv(request(persist_session=False, allowed_tools=(), model=None, effort=None, output_schema_json=None))
    for switch in ISOLATION_SWITCHES:
        assert argv.count(switch) == 1
    assert "--setting-sources=" in argv
    assert "--tools=" in argv
    assert "--bare" not in argv


def test_argv_persistence_off_with_resume_still_keeps_the_resume_flag_last() -> None:
    # The command builder is pure: it renders what the request says, and the
    # session flag stays last whichever flag it is.
    session = str(uuid.uuid4())
    argv = ClaudeCodeCommand.argv(request(session_id=session, resume=True, persist_session=False))
    assert argv[-1] == f"--resume={session}"
    assert argv.index(SWITCH) < len(argv) - 1


# ---------------------------------------------------------------- request record


def test_request_has_a_persist_session_field() -> None:
    names = [item.name for item in dataclasses.fields(ClaudeCodeCommandRequest)]
    assert "persist_session" in names
    assert request(persist_session=False).persist_session is False
    assert request(persist_session=True).persist_session is True


@pytest.mark.parametrize("value", BAD_BOOLS, ids=repr)
def test_request_non_bool_persist_session_is_refused_naming_the_field(value: Any) -> None:
    with pytest.raises(ConfigurationError) as caught:
        request(persist_session=value)
    assert caught.value.details.get("field") == REQUEST_FIELD


def test_request_persist_session_has_no_default() -> None:
    # The internal record must be told; a default of True would let a new
    # caller that forgets the field save a hidden run's transcript silently.
    (spec,) = [item for item in dataclasses.fields(ClaudeCodeCommandRequest) if item.name == "persist_session"]
    assert spec.default is dataclasses.MISSING
    complete = request()
    fields = {item.name: getattr(complete, item.name) for item in dataclasses.fields(ClaudeCodeCommandRequest) if item.name != "persist_session"}
    with pytest.raises(TypeError):
        ClaudeCodeCommandRequest(**fields)


def test_request_is_frozen() -> None:
    record = request(persist_session=False)
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.persist_session = True  # type: ignore[misc]


# ---------------------------------------------------------------- agent behaviour


@pytest.mark.asyncio
async def test_agent_non_persisted_run_sends_the_switch_and_reports_its_session(sandbox: ClaudeSandbox) -> None:
    agent = ClaudeCodeHarnessAgent(settings(output_schema=SCHEMA, persist_session=False))

    result = await agent.arun("A hidden step.")

    (record,) = sandbox.records()
    assert option(record, SWITCH) is True
    assert record["argv"].count(SWITCH) == 1
    assert record["unknown"] == []
    assert option(record, "--resume") is None
    assert option(record, "--session-id") == result.session_id
    assert uuid.UUID(result.session_id).version == 4
    assert result.output == {"answer": "turn 1", "first_prompt": "A hidden step."}


@pytest.mark.asyncio
async def test_agent_keeps_no_session_id_after_a_non_persisted_run(sandbox: ClaudeSandbox) -> None:
    agent = ClaudeCodeHarnessAgent(settings(persist_session=False))

    result = await agent.arun("one")

    assert result.session_id
    assert agent.session_id is None


@pytest.mark.asyncio
async def test_agent_second_non_persisted_run_starts_a_new_session_never_resumes(sandbox: ClaudeSandbox) -> None:
    agent = ClaudeCodeHarnessAgent(settings(output_schema=SCHEMA, persist_session=False))

    first = await agent.arun("Remember PLUM.")
    second = await agent.arun("Which word?")

    started, restarted = sandbox.records()
    assert option(restarted, "--resume") is None
    assert option(restarted, "--session-id") == second.session_id
    assert second.session_id != first.session_id
    assert uuid.UUID(second.session_id).version == 4
    # Both runs send the switch, not only the first.
    assert option(started, SWITCH) is True and option(restarted, SWITCH) is True
    # A new session has no memory of the first prompt.
    assert second.output == {"answer": "turn 1", "first_prompt": "Which word?"}
    assert agent.session_id is None


@pytest.mark.asyncio
async def test_agent_non_persisted_runs_in_a_caller_folder_never_resume(sandbox: ClaudeSandbox) -> None:
    agent = ClaudeCodeHarnessAgent(settings(workspace=sandbox.workspace, persist_session=False))

    results = [await agent.arun(f"step {index}") for index in range(3)]

    records = sandbox.records()
    assert [option(record, "--resume") for record in records] == [None, None, None]
    assert [option(record, "--session-id") for record in records] == [result.session_id for result in results]
    assert len({result.session_id for result in results}) == 3
    assert all(record["cwd"] == str(sandbox.workspace) for record in records)


@pytest.mark.asyncio
async def test_agent_persisted_runs_still_resume_regression(sandbox: ClaudeSandbox) -> None:
    agent = ClaudeCodeHarnessAgent(settings(output_schema=SCHEMA, persist_session=True))

    first = await agent.arun("Remember PLUM.")
    second = await agent.arun("Which word?")

    started, resumed = sandbox.records()
    assert option(started, SWITCH) is None and option(resumed, SWITCH) is None
    assert option(resumed, "--resume") == first.session_id
    assert option(resumed, "--session-id") is None
    assert second.session_id == first.session_id == agent.session_id
    assert second.output == {"answer": "turn 2", "first_prompt": "Remember PLUM."}


@pytest.mark.asyncio
async def test_agent_default_settings_send_no_switch_regression(sandbox: ClaudeSandbox) -> None:
    agent = ClaudeCodeHarnessAgent(settings())

    await agent.arun("one")
    await agent.arun("two")

    assert all(SWITCH not in record["argv"] for record in sandbox.records())


@pytest.mark.asyncio
async def test_agent_saved_session_with_persistence_on_resumes_regression(sandbox: ClaudeSandbox) -> None:
    saved = (await ClaudeCodeHarnessAgent(settings(workspace=sandbox.workspace)).arun("first")).session_id

    agent = ClaudeCodeHarnessAgent(settings(workspace=sandbox.workspace, session_id=saved, persist_session=True))
    result = await agent.arun("continue")

    assert option(sandbox.records()[-1], "--resume") == saved
    assert option(sandbox.records()[-1], SWITCH) is None
    assert result.text == "turn 2: continue"


# ---------------------------------------------------------------- hidden assumptions


def test_hidden_settings_equality_and_repr_follow_the_field() -> None:
    off = settings(persist_session=False)
    assert off == settings(persist_session=False)
    assert off != settings()
    assert settings() == settings(persist_session=True)
    assert "persist_session=False" in repr(off)
    # The instructions stay out of repr as before.
    assert "careful test advisor" not in repr(off)


def test_hidden_settings_stay_frozen() -> None:
    value = settings(persist_session=False)
    with pytest.raises(dataclasses.FrozenInstanceError):
        value.persist_session = True  # type: ignore[misc]


def test_hidden_replace_reruns_the_session_rule(tmp_path: Path) -> None:
    saved = settings(workspace=tmp_path, session_id=str(uuid.uuid4()))
    with pytest.raises(ConfigurationError):
        dataclasses.replace(saved, persist_session=False)


def test_hidden_field_is_appended_right_after_session_id() -> None:
    names = [item.name for item in dataclasses.fields(ClaudeCodeHarnessAgentSettings)]
    pinned = ["name", "instructions", "model", "output_schema", "effort", "allowed_tools", "workspace", "claude_bin", "timeout_seconds", "session_id"]
    assert names[: len(pinned)] == pinned
    assert names[len(pinned)] == "persist_session"


def test_hidden_existing_positional_construction_is_unchanged() -> None:
    # Callers that pass the pinned fields positionally keep working and get
    # the persisted default.
    value = ClaudeCodeHarnessAgentSettings("positional", "x", None, None, None, (), None, None, 60.0, None)
    assert value.persist_session is True


@pytest.mark.asyncio
async def test_hidden_cost_fallback_restarts_from_zero_for_each_new_session(sandbox: ClaudeSandbox) -> None:
    # Without a per-run cost, a run's cost is its session total minus the
    # last total the agent saw. Each non-persisted run is a new session that
    # starts at zero, so the first run's total must not be subtracted.
    sandbox.scenario({"omit_run_usage": True, "cost": 0.001}, {"omit_run_usage": True, "cost": 0.004})
    agent = ClaudeCodeHarnessAgent(settings(persist_session=False))

    first = await agent.arun("one")
    second = await agent.arun("two")

    assert first.cost_usd == pytest.approx(0.001)
    assert second.cost_usd == pytest.approx(0.004)
    assert second.session_cost_usd == pytest.approx(0.004)


@pytest.mark.asyncio
async def test_hidden_close_after_non_persisted_runs_leaves_no_session(sandbox: ClaudeSandbox) -> None:
    agent = ClaudeCodeHarnessAgent(settings(persist_session=False))
    await agent.arun("one")
    folder = agent.workspace

    agent.close()

    assert agent.session_id is None
    assert folder is not None and not folder.exists()


# ---------------------------------------------------------------- concurrency


@pytest.mark.asyncio
async def test_concurrency_gathered_runs_on_a_non_persisted_agent_never_resume(sandbox: ClaudeSandbox) -> None:
    sandbox.scenario({"delay": 0.5})
    agent = ClaudeCodeHarnessAgent(settings(persist_session=False))

    first, second = await asyncio.gather(agent.arun("one"), agent.arun("two"))

    records = sandbox.records()
    assert len(records) == 2
    assert [option(record, "--resume") for record in records] == [None, None]
    assert all(option(record, SWITCH) is True for record in records)
    assert {option(record, "--session-id") for record in records} == {first.session_id, second.session_id}
    assert first.session_id != second.session_id
    assert agent.session_id is None


@pytest.mark.asyncio
async def test_concurrency_two_non_persisted_agents_share_a_folder_without_collision(sandbox: ClaudeSandbox) -> None:
    left = ClaudeCodeHarnessAgent(settings(workspace=sandbox.workspace, persist_session=False))
    right = ClaudeCodeHarnessAgent(settings(workspace=sandbox.workspace, persist_session=False))

    results = await asyncio.gather(left.arun("a"), right.arun("b"), left.arun("c"), right.arun("d"))

    records = sandbox.records()
    assert [option(record, "--resume") for record in records] == [None] * 4
    assert len({result.session_id for result in results}) == 4


# ---------------------------------------------------------------- error contracts


def test_error_settings_refusal_is_a_configuration_error_and_an_sdk_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError) as caught:
        settings(workspace=tmp_path, session_id=str(uuid.uuid4()), persist_session=False)
    assert isinstance(caught.value, VidbyteSdkError)
    assert isinstance(caught.value.details, dict) and "field" in caught.value.details


def test_error_refusal_happens_before_any_process(sandbox: ClaudeSandbox) -> None:
    with pytest.raises(ConfigurationError):
        settings(workspace=sandbox.workspace, session_id=str(uuid.uuid4()), persist_session=False)
    with pytest.raises(ConfigurationError):
        settings(persist_session="no")
    assert sandbox.records() == []


@pytest.mark.asyncio
async def test_error_claude_too_old_for_the_switch_fails_loudly(sandbox: ClaudeSandbox) -> None:
    sandbox.scenario({"mode": "unknown_option"})
    agent = ClaudeCodeHarnessAgent(settings(persist_session=False))

    with pytest.raises(ClaudeCodeAgentError) as caught:
        await agent.arun("hello")

    assert caught.value.kind is ClaudeCodeFailureKind.EXIT_NONZERO
    assert option(sandbox.records()[0], SWITCH) is True
    assert agent.session_id is None


@pytest.mark.asyncio
async def test_error_failed_non_persisted_run_then_success_never_resumes(sandbox: ClaudeSandbox) -> None:
    sandbox.scenario({"mode": "crash"}, {})
    agent = ClaudeCodeHarnessAgent(settings(persist_session=False))

    with pytest.raises(ClaudeCodeAgentError):
        await agent.arun("first")
    result = await agent.arun("second")

    failed, succeeded = sandbox.records()
    assert option(succeeded, "--resume") is None
    assert option(succeeded, "--session-id") == result.session_id != option(failed, "--session-id")
    assert option(succeeded, SWITCH) is True


# ---------------------------------------------------------------- the stand-in


@pytest.mark.asyncio
async def test_fake_saves_a_session_file_only_when_persistence_is_on(sandbox: ClaudeSandbox) -> None:
    # The agent tests above are only meaningful if the stand-in, like Claude
    # Code, writes nothing for a non-persisted run.
    saved = await ClaudeCodeHarnessAgent(settings()).arun("kept")
    store = sandbox.home / "sessions"
    assert (store / f"{saved.session_id}.json").is_file()

    unsaved = await ClaudeCodeHarnessAgent(settings(persist_session=False)).arun("not kept")
    assert not (store / f"{unsaved.session_id}.json").exists()
