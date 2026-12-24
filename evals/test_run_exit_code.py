"""Regression test for the Dec 2026 eval.yml CI fix: the workflow's smoke-test
step now treats evals/run.py's own process exit code as the primary pass/fail
signal (propagated through `set -o pipefail`), instead of a fragile
`tail -1 smoke_test.log | grep "SMOKE TEST PASSED"` that could miss the marker
line entirely when stdout/stderr interleaved differently than expected. This
guards the contract the workflow now relies on: main()'s smoke branch must
sys.exit(0) only when the case produced a real reply AND passed every check
AND genuinely completed the task -- never merely "something non-empty came
back" -- and sys.exit(1) otherwise, regardless of output buffering."""
import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "backend"))

import run as evals_run  # noqa: E402


def _fake_evaluate_case(outcome: dict):
    async def _evaluate_case(client, base_url, case, adversarial):
        return outcome
    return _evaluate_case


@pytest.mark.parametrize(
    "outcome,expected_code",
    [
        ({"assistant_text": "a real reply", "all_checks_pass": True, "task_complete": True}, 0),
        ({"assistant_text": "", "all_checks_pass": True, "task_complete": True}, 1),  # no real reply
        ({"assistant_text": "a reply", "all_checks_pass": False, "task_complete": True}, 1),  # failed a check
        ({"assistant_text": "a reply", "all_checks_pass": True, "task_complete": False}, 1),  # didn't complete
    ],
)
def test_smoke_exit_code_requires_reply_and_checks_and_completion(monkeypatch, outcome, expected_code):
    monkeypatch.setattr(evals_run, "evaluate_case", _fake_evaluate_case(outcome))
    with pytest.raises(SystemExit) as exc:
        asyncio.run(evals_run.main("http://example.invalid", smoke=True))
    assert exc.value.code == expected_code


def test_local_key_warning_only_fires_for_a_local_base_url():
    assert evals_run._targets_local_backend("http://127.0.0.1:8000") is True
    assert evals_run._targets_local_backend("http://localhost:8000") is True
    assert evals_run._targets_local_backend("https://twiggy-genie-backend-rmi5.onrender.com") is False
