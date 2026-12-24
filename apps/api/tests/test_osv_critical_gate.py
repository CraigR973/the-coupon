"""Batch 292 — the advisory workflow fails on a critical, and only on a critical.

``scripts/osv-critical-gate.py`` reads osv-scanner's JSON report and decides, because the
scanner itself fails on any advisory at all. These tests drive the script as the workflow
does, as a subprocess on a report file, with ``--today`` fixed so no case depends on the
calendar. The last two read the committed workflow and exceptions file.

Shell-level; no database.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

_ROOT = Path(__file__).resolve().parents[3]
_GATE = _ROOT / "scripts" / "osv-critical-gate.py"
_WORKFLOW = _ROOT / ".github" / "workflows" / "advisories.yml"
_EXCEPTIONS = _ROOT / ".github" / "osv-critical-exceptions.json"

_TODAY = "2027-01-15"


def _vuln(vid: str, label: str | None, aliases: list[str] | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": vid, "aliases": aliases or []}
    if label is not None:
        entry["database_specific"] = {"severity": label}
    return entry


def _report(*packages: tuple[str, str, list[dict[str, Any]], str | None]) -> dict[str, Any]:
    """An osv-scanner report: one lockfile, each package with one group of its entries."""
    return {
        "results": [
            {
                "source": {"path": "/repo/example.lock", "type": "lockfile"},
                "packages": [
                    {
                        "package": {"name": name, "version": version, "ecosystem": "PyPI"},
                        "vulnerabilities": vulns,
                        "groups": [
                            {
                                "ids": [v["id"] for v in vulns],
                                "aliases": [a for v in vulns for a in v["aliases"]],
                                "max_severity": score or "",
                            }
                        ],
                    }
                    for name, version, vulns, score in packages
                ],
            }
        ]
    }


def _run(
    tmp_path: Path,
    report: dict[str, Any] | str,
    exceptions: list[dict[str, str]] | None = None,
) -> subprocess.CompletedProcess[str]:
    report_path = tmp_path / "osv.json"
    report_path.write_text(report if isinstance(report, str) else json.dumps(report))
    args = [sys.executable, str(_GATE), str(report_path), "--today", _TODAY]
    if exceptions is not None:
        exceptions_path = tmp_path / "exceptions.json"
        exceptions_path.write_text(json.dumps({"exceptions": exceptions}))
        args += ["--exceptions", str(exceptions_path)]
    return subprocess.run(args, capture_output=True, text=True, check=False)


def _exception(vid: str, package: str, until: str) -> dict[str, str]:
    return {"id": vid, "package": package, "until": until, "reason": "test"}


def test_a_report_with_no_advisories_passes(tmp_path: Path) -> None:
    result = _run(tmp_path, {"results": []})
    assert result.returncode == 0, result.stdout


def test_a_labelled_critical_fails_and_is_named(tmp_path: Path) -> None:
    result = _run(
        tmp_path, _report(("examplepkg", "1.0.0", [_vuln("GHSA-aaaa", "CRITICAL")], "9.8"))
    )
    assert result.returncode == 1
    assert "::error::critical advisory GHSA-aaaa in PyPI/examplepkg@1.0.0" in result.stdout


def test_high_and_lower_advisories_are_listed_but_do_not_fail(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        _report(
            ("highpkg", "1.0.0", [_vuln("GHSA-high", "HIGH")], "8.8"),
            ("modpkg", "2.0.0", [_vuln("GHSA-mod", "MODERATE")], "5.3"),
        ),
    )
    assert result.returncode == 0, result.stdout
    assert "GHSA-high" in result.stdout
    assert "GHSA-mod" in result.stdout


def test_the_database_label_outranks_the_score(tmp_path: Path) -> None:
    """GitHub's own label is what the review counted, so a HIGH with a 9.1 score passes."""
    result = _run(tmp_path, _report(("pkg", "1.0.0", [_vuln("GHSA-h", "HIGH")], "9.1")))
    assert result.returncode == 0, result.stdout


def test_an_unlabelled_entry_scoring_nine_or_more_fails(tmp_path: Path) -> None:
    result = _run(tmp_path, _report(("pkg", "1.0.0", [_vuln("PYSEC-1", None)], "9.0")))
    assert result.returncode == 1


def test_an_unlabelled_entry_scoring_under_nine_passes(tmp_path: Path) -> None:
    result = _run(tmp_path, _report(("pkg", "1.0.0", [_vuln("PYSEC-1", None)], "8.9")))
    assert result.returncode == 0, result.stdout


def test_a_live_exception_excuses_its_critical(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        _report(("devtool", "1.0.0", [_vuln("GHSA-dev", "CRITICAL")], "9.8")),
        [_exception("GHSA-dev", "devtool", "2027-01-31")],
    )
    assert result.returncode == 0, result.stdout
    assert "[excused]" in result.stdout


def test_an_exception_still_holds_on_its_last_day(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        _report(("devtool", "1.0.0", [_vuln("GHSA-dev", "CRITICAL")], "9.8")),
        [_exception("GHSA-dev", "devtool", _TODAY)],
    )
    assert result.returncode == 0, result.stdout


def test_an_expired_exception_excuses_nothing(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        _report(("devtool", "1.0.0", [_vuln("GHSA-dev", "CRITICAL")], "9.8")),
        [_exception("GHSA-dev", "devtool", "2027-01-14")],
    )
    assert result.returncode == 1
    assert "expired on 2027-01-14" in result.stdout


def test_an_exception_for_another_package_excuses_nothing(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        _report(("realpkg", "1.0.0", [_vuln("GHSA-dev", "CRITICAL")], "9.8")),
        [_exception("GHSA-dev", "devtool", "2027-01-31")],
    )
    assert result.returncode == 1


def test_an_exception_matches_by_alias(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        _report(("devtool", "1.0.0", [_vuln("PYSEC-9", "CRITICAL", ["GHSA-dev"])], "9.8")),
        [_exception("GHSA-dev", "devtool", "2027-01-31")],
    )
    assert result.returncode == 0, result.stdout


def test_one_excused_critical_does_not_hide_another(tmp_path: Path) -> None:
    result = _run(
        tmp_path,
        _report(
            ("devtool", "1.0.0", [_vuln("GHSA-dev", "CRITICAL")], "9.8"),
            ("runtime", "2.0.0", [_vuln("GHSA-run", "CRITICAL")], "9.8"),
        ),
        [_exception("GHSA-dev", "devtool", "2027-01-31")],
    )
    assert result.returncode == 1
    assert "GHSA-run in PyPI/runtime@2.0.0" in result.stdout


def test_an_unused_exception_is_flagged_for_removal(tmp_path: Path) -> None:
    result = _run(tmp_path, {"results": []}, [_exception("GHSA-gone", "oldpkg", "2027-01-31")])
    assert result.returncode == 0
    assert "::warning::exception GHSA-gone for oldpkg matched no critical" in result.stdout


def test_a_report_it_cannot_read_fails_closed(tmp_path: Path) -> None:
    assert _run(tmp_path, "not json").returncode == 2
    assert _run(tmp_path, {"something": "else"}).returncode == 2


def test_an_exception_without_a_reason_or_date_is_refused(tmp_path: Path) -> None:
    incomplete = {"id": "GHSA-x", "package": "p", "until": "2027-01-31", "reason": ""}
    assert _run(tmp_path, {"results": []}, [incomplete]).returncode == 2
    undated = {"id": "GHSA-x", "package": "p", "until": "soon", "reason": "r"}
    assert _run(tmp_path, {"results": []}, [undated]).returncode == 2


def test_the_workflow_scans_both_lockfiles_on_every_push_and_weekly() -> None:
    workflow = yaml.safe_load(_WORKFLOW.read_text())
    # PyYAML reads the bare key `on` as the boolean True.
    triggers = workflow[True]
    assert triggers["push"]["branches"] == ["**"]
    assert triggers["schedule"], "the weekly run catches advisories against unchanged pins"
    text = _WORKFLOW.read_text()
    assert "--lockfile=apps/api/requirements.txt" in text
    assert "--lockfile=pnpm-lock.yaml" in text
    assert "sha256sum --check --strict" in text
    assert "scripts/osv-critical-gate.py" in text
    assert "--exceptions .github/osv-critical-exceptions.json" in text


def test_the_committed_exceptions_file_reads_and_every_entry_expires() -> None:
    """Every exception carries an id, a package, a reason and a date. No date check against
    today here: an exception expiring is the workflow's alarm, not a reason for the suite to
    fail on a calendar date."""
    data = json.loads(_EXCEPTIONS.read_text())
    assert data["exceptions"], "an empty list belongs in a deleted file, not a kept one"
    for entry in data["exceptions"]:
        assert entry["id"] and entry["package"] and entry["reason"]
        assert len(entry["until"]) == 10 and entry["until"][4] == "-"
