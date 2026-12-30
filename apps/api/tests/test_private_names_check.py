"""Batch 297: the gate step that refuses a listed member name or id in a branch's text."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "check-private-names.sh"
PLANTED = "Synthetic Person"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _check(repo: Path, names: Path | None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "COUPON_NAMES_ROOT": str(repo)}
    env["COUPON_PRIVATE_NAMES"] = str(names) if names else str(repo / "absent.txt")
    return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=env)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "names@example.invalid")
    _git(repo, "config", "user.name", "names test")
    (repo / "notes.md").write_text("A member picked the draw.\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "baseline")
    _git(repo, "checkout", "-q", "-b", "feat/batch-900-synthetic")
    return repo


@pytest.fixture
def names(tmp_path: Path) -> Path:
    listed = tmp_path / "private-names.txt"
    listed.write_text(f"# private\n\n{PLANTED}\n00000000-0000-4000-8000-000000000001\n")
    return listed


def test_a_planted_name_in_a_changed_file_fails_and_names_only_the_path(
    repo: Path, names: Path
) -> None:
    (repo / "notes.md").write_text(f"A member picked the draw.\n{PLANTED.lower()} held it.\n")
    result = _check(repo, names)
    assert result.returncode == 1
    assert "notes.md" in result.stderr
    assert PLANTED.lower() not in result.stderr + result.stdout


def test_a_planted_id_in_a_new_file_fails(repo: Path, names: Path) -> None:
    (repo / "new.txt").write_text("profile 00000000-0000-4000-8000-000000000001\n")
    result = _check(repo, names)
    assert result.returncode == 1
    assert "new.txt" in result.stderr


def test_clean_text_passes(repo: Path, names: Path) -> None:
    (repo / "notes.md").write_text("A member picked the draw.\nMember C held it.\n")
    result = _check(repo, names)
    assert result.returncode == 0, result.stderr
    assert "PASS" in result.stdout


def test_a_name_already_on_main_is_not_this_branchs_text(repo: Path, names: Path) -> None:
    _git(repo, "checkout", "-q", "main")
    (repo / "old.md").write_text(f"{PLANTED}\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "older text")
    _git(repo, "checkout", "-q", "-b", "feat/batch-901-other")
    assert _check(repo, names).returncode == 0


def test_without_a_list_it_says_it_skipped(repo: Path) -> None:
    result = _check(repo, None)
    assert result.returncode == 0
    assert "SKIP" in result.stdout
