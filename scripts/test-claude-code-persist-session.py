"""FILE: scripts/test-claude-code-persist-session.py

PURPOSE: Runs the persist_session test suite of the Claude Code harness agent (the new tests in tests/features/claude_code_agent/test_claude_code_persist_session.py, the opt-in live case, and every existing claude_code_agent test as the regression check) and prints PASS, FAIL or SKIP for each test, then "X/Y tests passed".
ROLE IN CODEBASE: The executable definition of done for ClaudeCodeHarnessAgentSettings.persist_session (docs/design/release-0-4-4.md). It does not replace the full gate, python scripts/run_ci.py.
ARCHITECTURE NOTE: Runs pytest in this process with a small plugin that records each test's outcome from its call phase (or its setup phase when setup fails or skips), so parametrized cases and async tests are each one line. Y counts the tests that ran; skipped tests (the live cases unless VIDBYTE_LIVE_CLAUDE_CODE=1) are listed and counted apart.
COMMON MODIFICATION PATTERNS: Add a test file to TEST_FILES when the suite grows beyond the folder.
KNOWN EDGE CASES: The repository root is put on sys.path and the working folder, so `tests.features...` imports resolve from any current directory. Any failed or errored test, or a run that collected nothing, exits 1.
RELATED DOCS: tests/features/claude_code_agent/FEATURE.md
TESTS: python scripts/test-claude-code-persist-session.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
TEST_FILES = ("tests/features/claude_code_agent",)


class OutcomeRecorder:
    """Keeps one outcome per test id and prints it as PASS, FAIL or SKIP."""

    def __init__(self) -> None:
        self.outcomes: dict[str, str] = {}

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        # A failure in any phase is a failure; otherwise the call phase decides,
        # and a skip in setup (the live marker) is a skip.
        if report.failed:
            self.outcomes[report.nodeid] = "FAIL"
        elif report.skipped and report.nodeid not in self.outcomes:
            self.outcomes[report.nodeid] = "SKIP"
        elif report.when == "call" and report.passed and report.nodeid not in self.outcomes:
            self.outcomes[report.nodeid] = "PASS"


def main() -> int:
    # Run from the repository root so the test package imports resolve.
    os.chdir(REPOSITORY_ROOT)
    if str(REPOSITORY_ROOT) not in sys.path:
        sys.path.insert(0, str(REPOSITORY_ROOT))

    # Run every test quietly; the recorder keeps the outcome of each one.
    recorder = OutcomeRecorder()
    exit_code = pytest.main(["-q", "-p", "no:cacheprovider", "--tb=short", *TEST_FILES], plugins=[recorder])

    # Print the checklist, then the summary line.
    for name, outcome in recorder.outcomes.items():
        print(f"{outcome} {name}")
    ran = [outcome for outcome in recorder.outcomes.values() if outcome != "SKIP"]
    passed = ran.count("PASS")
    skipped = len(recorder.outcomes) - len(ran)
    if skipped:
        print(f"{skipped} skipped (set VIDBYTE_LIVE_CLAUDE_CODE=1 to run the live cases)")
    print(f"{passed}/{len(ran)} tests passed")
    return 0 if ran and passed == len(ran) and exit_code == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
