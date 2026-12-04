"""The text the program shows: the full report file and the short console summary."""

from __future__ import annotations

from .model import Finding, Level
from .validate import Result

_TITLES = {
    Level.ERROR: "Problems that must be fixed",
    Level.WARNING: "Warnings",
    Level.REPAIR: "Repairs made",
}
_LABELS = {Level.ERROR: "ERROR", Level.WARNING: "WARNING", Level.REPAIR: "REPAIRED"}


def verdict(result: Result) -> str:
    if not result.accepted:
        return f"REJECTED: {len(result.of(Level.ERROR))} problem(s) must be fixed"
    if result.repaired:
        return f"accepted, with {len(result.of(Level.REPAIR))} repair(s)"
    return "accepted, unchanged"


def _finding_lines(finding: Finding, limit: int | None) -> list[str]:
    lines = [f"{_LABELS[finding.level]} [{finding.code}]: {finding.message}"]
    shown = finding.items if limit is None else finding.items[:limit]
    lines += [f"    {item}" for item in shown]
    hidden = len(finding.items) - len(shown)
    if hidden > 0:
        lines.append(f"    ... and {hidden} more (all are listed in the report file)")
    return lines


def render_report(result: Result) -> str:
    """The report file: everything, with no limit on the number of items."""
    lines = [
        "Replicate metadata validation",
        "",
        f"File: {result.file_name}",
        f"Format: {result.fmt.value if result.fmt else 'not readable'}",
        f"Result: {verdict(result)}",
        f"Replicate rows: {result.replicate_rows}",
        f"Annotation columns: {result.annotation_columns}",
        f"MS files in the run: {result.ms_files}"
        + (f" in {result.batches} batches" if result.batches > 1 else ""),
    ]
    for level in (Level.ERROR, Level.REPAIR, Level.WARNING):
        findings = result.of(level)
        if not findings:
            continue
        lines += ["", f"{_TITLES[level]} ({len(findings)})", ""]
        for finding in findings:
            lines += _finding_lines(finding, None)
    if result.accepted and not result.repaired:
        lines += ["", "No repairs were needed. The file was copied as it is."]
    return "\n".join(lines) + "\n"


def render_console(result: Result, level: Level, limit: int = 10) -> str:
    """The findings of one level for the console, a few items each."""
    lines: list[str] = []
    for finding in result.of(level):
        lines += _finding_lines(finding, limit)
    return "\n".join(lines)
