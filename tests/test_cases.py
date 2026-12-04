"""Every corpus case through the library and through the command line."""

from __future__ import annotations

import pytest
from corpus import ACCEPTED, CASES
from helpers import codes, expected_output, run_command_line, run_library

from metadata_validate.model import Level

by_name = pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)


@by_name
def test_library(case):
    result = run_library(case)
    assert codes(result, Level.ERROR) == case.errors
    assert codes(result, Level.REPAIR) == case.repairs
    assert codes(result, Level.WARNING) == case.warnings
    assert result.accepted == (case.exit == 0)
    if case.exit == 0:
        assert result.output == expected_output(case)
    else:
        assert result.output is None


@by_name
def test_command_line(case, tmp_path):
    done = run_command_line(case, tmp_path)
    assert "Traceback" not in done.stderr
    assert done.returncode == case.exit, done.stderr

    cleaned = tmp_path / "validated" / case.file_name
    if case.exit == 0:
        assert cleaned.read_bytes() == expected_output(case)
    else:
        assert not cleaned.exists()
        assert "was rejected" in done.stderr

    # Every finding is named on the console (errors and warnings on stderr, repairs on
    # stdout) and in the report.
    reports = list((tmp_path / "validated").glob("*.validation_report.txt"))
    assert len(reports) == 1
    report = reports[0].read_text(encoding="utf-8")
    for code in case.errors:
        assert f"ERROR [{code}]" in done.stderr
        assert f"ERROR [{code}]" in report
    for code in case.warnings:
        assert f"WARNING [{code}]" in done.stderr
        assert f"WARNING [{code}]" in report
    for code in case.repairs:
        assert f"REPAIRED [{code}]" in done.stdout
        assert f"REPAIRED [{code}]" in report
    assert ("REJECTED" in report) == (case.exit != 0)


@pytest.mark.parametrize("case", ACCEPTED, ids=lambda case: case.name)
def test_cleaned_file_needs_no_further_repair(case):
    """Idempotence on the corpus: the cleaned file is accepted again, unchanged."""
    cleaned = expected_output(case)
    again = run_library(type(case)(**{**case.__dict__, "data": cleaned}))
    assert again.accepted
    assert codes(again, Level.REPAIR) == ()
    assert again.output == cleaned
