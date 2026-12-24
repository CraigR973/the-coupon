#!/usr/bin/env python3
"""Fail on any critical advisory in an osv-scanner JSON report (Batch 292).

osv-scanner exits 1 on *any* advisory, whatever its severity, and has no threshold of its
own. The Advisories workflow (`.github/workflows/advisories.yml`) therefore lets the scanner
write its JSON report and hands it to this script, which decides:

* **Critical** means the advisory database's own label says CRITICAL (GitHub's advisories
  carry one), or, for an entry with no label, a CVSS score of 9.0 or more.
* A critical is excused only by an entry in the exceptions file that names the same
  advisory id (or one of its aliases) *and* the same package, with an expiry date that has
  not passed. An expired exception excuses nothing, so a fix that slips turns the workflow
  red rather than staying quiet.
* Everything else is listed, so the report reads the same whether or not it fails.

Exit codes: 0 no unexcused critical; 1 at least one; 2 the report or the exceptions file
could not be read. Standard library only, so the workflow needs nothing installed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

CRITICAL_SCORE = 9.0


@dataclass
class Finding:
    package: str
    version: str
    ecosystem: str
    source: str
    ids: list[str]
    aliases: list[str]
    label: str | None
    score: float | None
    excused_by: dict[str, str] | None = None
    expired: list[dict[str, str]] = field(default_factory=list)

    @property
    def critical(self) -> bool:
        if self.label is not None:
            return self.label == "CRITICAL"
        return self.score is not None and self.score >= CRITICAL_SCORE

    @property
    def severity(self) -> str:
        if self.label is not None:
            return self.label
        return f"CVSS {self.score}" if self.score is not None else "UNRATED"


class ReportError(ValueError):
    """The report or the exceptions file is not in the shape this script reads."""


_LABEL_RANK = {"LOW": 1, "MODERATE": 2, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}


def _label(vulns: list[dict[str, object]]) -> str | None:
    """The highest database label among a group's entries, or None when none is labelled."""
    best: str | None = None
    for vuln in vulns:
        specific = vuln.get("database_specific")
        raw = specific.get("severity") if isinstance(specific, dict) else None
        if not isinstance(raw, str):
            continue
        label = raw.strip().upper()
        if label not in _LABEL_RANK:
            continue
        if best is None or _LABEL_RANK[label] > _LABEL_RANK[best]:
            best = label
    return best


def _score(raw: object) -> float | None:
    if not isinstance(raw, (str, int, float)) or raw == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def read_findings(report: dict[str, object]) -> list[Finding]:
    results = report.get("results")
    if not isinstance(results, list):
        raise ReportError("the report has no 'results' list")
    findings: list[Finding] = []
    for result in results:
        if not isinstance(result, dict):
            raise ReportError("a result is not an object")
        source_info = result.get("source")
        source = (
            str(source_info.get("path", "?")) if isinstance(source_info, dict) else "?"
        )
        for entry in result.get("packages") or []:
            if not isinstance(entry, dict) or not isinstance(
                entry.get("package"), dict
            ):
                raise ReportError("a package entry has no 'package' object")
            pkg = entry["package"]
            vulns = [
                v for v in entry.get("vulnerabilities") or [] if isinstance(v, dict)
            ]
            by_id = {str(v.get("id")): v for v in vulns}
            groups = entry.get("groups") or [{"ids": list(by_id), "aliases": []}]
            for group in groups:
                if not isinstance(group, dict):
                    raise ReportError("a group is not an object")
                ids = [str(i) for i in group.get("ids") or []]
                members = [by_id[i] for i in ids if i in by_id]
                aliases = {str(a) for a in group.get("aliases") or []}
                for member in members:
                    aliases.update(str(a) for a in member.get("aliases") or [])
                findings.append(
                    Finding(
                        package=str(pkg.get("name", "?")),
                        version=str(pkg.get("version", "?")),
                        ecosystem=str(pkg.get("ecosystem", "?")),
                        source=source,
                        ids=ids,
                        aliases=sorted(aliases - set(ids)),
                        label=_label(members),
                        score=_score(group.get("max_severity")),
                    )
                )
    return findings


def read_exceptions(path: Path) -> list[dict[str, str]]:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ReportError(f"cannot read the exceptions file: {exc}") from exc
    entries = data.get("exceptions") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ReportError("the exceptions file has no 'exceptions' list")
    for entry in entries:
        if not isinstance(entry, dict) or not all(
            isinstance(entry.get(key), str) and entry[key]
            for key in ("id", "package", "until", "reason")
        ):
            raise ReportError(
                "every exception needs a non-empty id, package, until and reason"
            )
        try:
            dt.date.fromisoformat(entry["until"])
        except ValueError as exc:
            raise ReportError(
                f"exception {entry['id']}: 'until' is not a date"
            ) from exc
    return entries


def apply_exceptions(
    findings: list[Finding], exceptions: list[dict[str, str]], today: dt.date
) -> None:
    for finding in findings:
        names = set(finding.ids) | set(finding.aliases)
        for entry in exceptions:
            if entry["id"] not in names or entry["package"] != finding.package:
                continue
            if dt.date.fromisoformat(entry["until"]) >= today:
                finding.excused_by = entry
                break
            finding.expired.append(entry)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", type=Path, help="osv-scanner --format=json output")
    parser.add_argument(
        "--exceptions", type=Path, help="JSON file of time-limited exceptions"
    )
    parser.add_argument(
        "--today", type=dt.date.fromisoformat, help="override today's UTC date"
    )
    args = parser.parse_args(argv)
    today = args.today or dt.datetime.now(dt.UTC).date()

    try:
        report = json.loads(args.report.read_text())
        if not isinstance(report, dict):
            raise ReportError("the report is not a JSON object")
        findings = read_findings(report)
        exceptions = read_exceptions(args.exceptions) if args.exceptions else []
    except (OSError, json.JSONDecodeError, ReportError) as exc:
        print(f"::error::advisory gate could not read its input: {exc}")
        return 2

    apply_exceptions(findings, exceptions, today)

    failing = [f for f in findings if f.critical and f.excused_by is None]
    excused = [f for f in findings if f.critical and f.excused_by is not None]
    print(
        f"{len(findings)} advisory groups across {len({f.package for f in findings})} packages; "
        f"{sum(f.critical for f in findings)} critical, {len(excused)} excused, {len(failing)} failing."
    )
    for finding in sorted(
        findings, key=lambda f: (not f.critical, f.source, f.package)
    ):
        mark = (
            "FAIL"
            if finding in failing
            else ("excused" if finding in excused else "info")
        )
        print(
            f"  [{mark}] {finding.severity:<10} {finding.ecosystem}/{finding.package}@{finding.version} "
            f"{', '.join(finding.ids)} ({finding.source})"
        )
        if finding.excused_by is not None:
            print(
                f"           until {finding.excused_by['until']}: {finding.excused_by['reason']}"
            )
        for entry in finding.expired:
            print(f"           exception {entry['id']} expired on {entry['until']}")

    used = {
        (f.excused_by["id"], f.excused_by["package"]) for f in excused if f.excused_by
    }
    for entry in exceptions:
        if (entry["id"], entry["package"]) not in used:
            print(
                f"::warning::exception {entry['id']} for {entry['package']} matched no critical; remove it"
            )

    for finding in failing:
        print(
            f"::error::critical advisory {', '.join(finding.ids)} in "
            f"{finding.ecosystem}/{finding.package}@{finding.version} ({finding.source})"
        )
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
