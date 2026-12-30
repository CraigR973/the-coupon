"""Batch 297: the guard's owner approvals live in a data file read from main.

Each case builds a throwaway git repository holding this checkout's guard, runs it the way
``scripts/ci-local.sh`` does (main's copy, judging the checked-out branch) and reads its
exit status. The point of the move: recording an approval is a commit to main that changes
no protected file, so its own run passes, while a branch still cannot approve itself.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GUARD = ROOT / "scripts" / "assert-quality-guardrails.sh"
HEADER = "# approvals\n"
ROW = "- [ ] **Batch 900 — A synthetic batch** — for the guard's own tests.\n"
OLD_LINE = "    assert total == 3"
NEW_LINE = "    assert total == 3, total"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


def _write(repo: Path, path: str, text: str) -> None:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


def _guard(repo: Path) -> subprocess.CompletedProcess[str]:
    """Main's guard judging the checked-out tree, as ci-local.sh runs it."""
    script = _git(repo, "show", "main:scripts/assert-quality-guardrails.sh")
    return subprocess.run(
        ["bash"],
        input=script,
        capture_output=True,
        text=True,
        cwd=repo,
        env={**os.environ, "COUPON_GUARD_ROOT": str(repo)},
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "guard@example.invalid")
    _git(repo, "config", "user.name", "guard test")
    _write(repo, "scripts/assert-quality-guardrails.sh", GUARD.read_text())
    _write(repo, "scripts/gate-approvals.txt", HEADER)
    _write(repo, "scripts/ci-test-counts.env", "BACKEND_TEST_COUNT=1\nFRONTEND_TEST_COUNT=1\n")
    _write(repo, "scripts/ci-local.sh", "#!/usr/bin/env bash\necho gate\n")
    _write(repo, "docs/BUILD_PLAN.md", f"# Plan\n\n{ROW}\n- [ ] **Batch 901 — Next** — x.\n")
    _write(
        repo,
        "apps/api/tests/test_sum.py",
        f"def test_sum() -> None:\n    total = 1 + 2\n{OLD_LINE}\n",
    )
    _commit(repo, "baseline")
    return repo


def _approve(repo: Path, lines: list[str], row_note: str) -> None:
    """The owner's approval: a commit straight to main, the data file and the row only."""
    _git(repo, "checkout", "-q", "main")
    approvals = (repo / "scripts/gate-approvals.txt").read_text() + "".join(
        f"{line}\n" for line in lines
    )
    _write(repo, "scripts/gate-approvals.txt", approvals)
    plan = (repo / "docs/BUILD_PLAN.md").read_text().replace(ROW, ROW + f"  {row_note}\n")
    _write(repo, "docs/BUILD_PLAN.md", plan)
    _commit(repo, "approve Batch 900")


def _replay_main_push(repo: Path) -> subprocess.CompletedProcess[str]:
    """CI on a push to main: main is the commit before, the push is a ci/main-* branch."""
    head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "-q", "--detach", head)
    _git(repo, "branch", "-f", "main", f"{head}^")
    _git(repo, "checkout", "-q", "-B", "ci/main-1", head)
    try:
        return _guard(repo)
    finally:
        _git(repo, "checkout", "-q", "--detach", head)
        _git(repo, "branch", "-f", "main", head)
        _git(repo, "checkout", "-q", "main")


def _replace_the_assertion(repo: Path, branch: str) -> None:
    _git(repo, "checkout", "-q", "-b", branch, "main")
    test = repo / "apps/api/tests/test_sum.py"
    test.write_text(test.read_text().replace(OLD_LINE, NEW_LINE))


ORACLE = [
    "oracle-path 900 apps/api/tests/test_sum.py",
    f"oracle 900 apps/api/tests/test_sum.py|{OLD_LINE.strip()}",
]
ORACLE_NOTE = "**Oracle changes approved** (owner): `apps/api/tests/test_sum.py`."


def test_an_approval_commit_passes_its_own_run(repo: Path) -> None:
    _approve(repo, ORACLE, ORACLE_NOTE)
    result = _replay_main_push(repo)
    assert result.returncode == 0, result.stderr
    assert "quality guardrails: PASS" in result.stdout


def test_an_approved_oracle_replacement_passes_on_its_batch_branch(repo: Path) -> None:
    _approve(repo, ORACLE, ORACLE_NOTE)
    _replace_the_assertion(repo, "feat/batch-900-synthetic")
    result = _guard(repo)
    assert result.returncode == 0, result.stderr
    assert "owner-approved exact oracle replacements applied" in result.stdout


def test_the_same_replacement_without_an_approval_fails(repo: Path) -> None:
    _replace_the_assertion(repo, "feat/batch-900-synthetic")
    result = _guard(repo)
    assert result.returncode == 1
    assert "removes a test, assertion or expectation" in result.stderr


def test_an_approval_for_another_batch_approves_nothing(repo: Path) -> None:
    _approve(repo, ORACLE, ORACLE_NOTE)
    _replace_the_assertion(repo, "feat/batch-901-next")
    assert _guard(repo).returncode == 1


def test_a_batch_cannot_approve_itself_from_its_own_branch(repo: Path) -> None:
    _replace_the_assertion(repo, "feat/batch-900-synthetic")
    approvals = (repo / "scripts/gate-approvals.txt").read_text()
    _write(repo, "scripts/gate-approvals.txt", approvals + "\n".join(ORACLE) + "\n")
    plan = (repo / "docs/BUILD_PLAN.md").read_text().replace(ROW, ROW + f"  {ORACLE_NOTE}\n")
    _write(repo, "docs/BUILD_PLAN.md", plan)
    result = _guard(repo)
    assert result.returncode == 1
    assert "changes scripts/gate-approvals.txt" in result.stderr


def test_gate_maintenance_is_approved_from_the_data_file(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feat/batch-900-synthetic", "main")
    _write(repo, "scripts/ci-local.sh", "#!/usr/bin/env bash\necho gate, changed\n")
    refused = _guard(repo)
    assert refused.returncode == 1
    assert "changes its own gate" in refused.stderr

    _git(repo, "stash", "-q")
    _approve(
        repo,
        ["gate 900 scripts/ci-local.sh"],
        "**Gate maintenance approved** (owner): `scripts/ci-local.sh`.",
    )
    assert _replay_main_push(repo).returncode == 0
    _git(repo, "checkout", "-q", "feat/batch-900-synthetic")
    _git(repo, "rebase", "-q", "main")
    _git(repo, "stash", "pop", "-q")
    approved = _guard(repo)
    assert approved.returncode == 0, approved.stderr
    assert "owner-approved gate maintenance changes" in approved.stdout


def test_the_checked_in_approvals_parse_into_three_known_kinds() -> None:
    kinds = set()
    for line in (ROOT / "scripts/gate-approvals.txt").read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        kind, batch, rest = line.split(" ", 2)
        assert batch.isdigit(), line
        assert rest.strip(), line
        kinds.add(kind)
    assert kinds == {"gate", "oracle-path", "oracle"}
