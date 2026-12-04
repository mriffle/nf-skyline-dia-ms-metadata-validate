"""The small pieces on their own."""

from __future__ import annotations

import os

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from metadata_validate.checks import (
    MsFileListError,
    _converter_safe,
    check_ms_files,
    match_replicates,
    ms_replicate_name,
    parse_ms_files,
    split_ms_extension,
)
from metadata_validate.model import (
    Finding,
    Findings,
    Format,
    Level,
    Row,
    Table,
    cell_text,
    is_blank,
)
from metadata_validate.reader import decode, format_from_name, read_table
from metadata_validate.report import render_console, render_report, verdict
from metadata_validate.validate import Result, validate
from metadata_validate.writer import serialize

# ------------------------------------------------------------------- MS file names


@pytest.mark.parametrize(
    ("name", "stem", "extension"),
    [
        ("a.raw", "a", ".raw"),
        ("a.RAW", "a", ".RAW"),
        ("a.mzML", "a", ".mzML"),
        ("a.mzml", "a", ".mzml"),
        ("a.d", "a", ".d"),
        ("a.d.zip", "a", ".d.zip"),
        ("a.b.raw", "a.b", ".raw"),
        ("a.zip", "a.zip", ""),
        ("a.txt", "a.txt", ""),
        ("a", "a", ""),
        ("raw", "raw", ""),
        (".raw", ".raw", ""),
        ("a.raw.raw", "a.raw", ".raw"),
    ],
)
def test_split_ms_extension(name, stem, extension):
    assert split_ms_extension(name) == (stem, extension)


@pytest.mark.parametrize(
    ("file_name", "replicate"),
    [
        ("S 01.raw", "S 01"),
        ("S_1.5ug.mzML", "S_1.5ug"),
        ("x.d.zip", "x"),
        ("x.d", "x"),
        ("odd.wiff", "odd"),  # not a type the workflow reads: the name without its last suffix
        ("noext", "noext"),
    ],
)
def test_ms_replicate_name(file_name, replicate):
    assert ms_replicate_name(file_name) == replicate


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (["a.raw"], {None: ["a.raw"]}),
        ([], {None: []}),
        ({"p1": ["a.raw"], "p2": ["b.raw", "c.raw"]}, {"p1": ["a.raw"], "p2": ["b.raw", "c.raw"]}),
    ],
)
def test_parse_ms_files(data, expected):
    assert parse_ms_files(data) == expected


@pytest.mark.parametrize("data", ["a.raw", 3, None, [1], {"p1": "a.raw"}, {"p1": [1]}, [["a.raw"]]])
def test_parse_ms_files_refuses_other_shapes(data):
    with pytest.raises(MsFileListError):
        parse_ms_files(data)


FILE_STEMS = st.text(
    alphabet=st.characters(blacklist_categories=["Cs", "Cc"], blacklist_characters='/\\"'),
    min_size=1,
    max_size=12,
).filter(lambda s: s == s.strip() and split_ms_extension(s)[1] == "" and not s.startswith("."))


@settings(max_examples=500, deadline=None)
@given(
    stem=FILE_STEMS,
    extension=st.sampled_from([".raw", ".mzML", ".d", ".d.zip", ".RAW"]),
    written=st.sampled_from(["bare", "file", "other-extension", "d"]),
)
def test_a_matched_name_is_always_written_so_that_it_reads_back(stem, extension, written):
    """For any MS file and any way of naming it that matches: the cleaned name reads back
    as the replicate name (what follows the last dot dropped), and still matches."""
    ms_file = stem + extension
    value = {
        "bare": stem,
        "file": ms_file,
        "other-extension": stem + ".mzML",
        "d": stem + ".d",
    }[written]
    table = Table(Format.CSV, ["Replicate", "G"], [Row([value, "x"], line=2)])
    findings = Findings()
    by_replicate = check_ms_files({None: [ms_file]}, findings)
    assert by_replicate == {stem: ms_file}
    match_replicates(table, by_replicate, findings)
    assert not findings.has_errors, findings.all
    cleaned = table.rows[0].cells[0]
    assert os.path.splitext(cleaned)[0] == stem
    assert _converter_safe(cleaned, stem, ms_file) == cleaned

    again = Table(Format.CSV, ["Replicate", "G"], [Row([cleaned, "x"], line=2)])
    findings = Findings()
    match_replicates(again, by_replicate, findings)
    assert findings.all == []


# ------------------------------------------------------------------------ reading


@pytest.mark.parametrize(
    ("name", "expected", "code"),
    [
        ("a.tsv", Format.TSV, None),
        ("a.csv", Format.CSV, None),
        ("a.json", Format.JSON, None),
        ("a.b.csv", Format.CSV, None),
        ("a.TSV", None, "extension-case"),
        ("a.Json", None, "extension-case"),
        ("a.txt", None, "unknown-extension"),
        ("a", None, "unknown-extension"),
        ("a.csv.gz", None, "unknown-extension"),
    ],
)
def test_format_from_name(name, expected, code):
    findings = Findings()
    assert format_from_name(name, findings) is expected
    assert findings.codes() == ([code] if code else [])


def test_decode_reports_the_line_of_the_first_bad_byte():
    findings = Findings()
    assert decode(b"Replicate,G\nrep1,a\nrep2,\xff\n", findings) is None
    assert "line 3" in findings.all[0].message


def test_line_numbers_follow_quoted_line_breaks():
    """A cell with a line break spans two lines of the file; later rows count from there."""
    findings = Findings()
    table = read_table(b'Replicate,Note\nrep1,"a\nb"\nrep2,c\n', "m.csv", findings)
    assert [row.line for row in table.rows] == [2, 4]


def test_skyline_header_is_recognised_only_in_csv():
    findings = Findings()
    assert read_table(b"ElementLocator,annotation_G\nReplicate:/a,1\n", "m.csv", findings).fmt is (
        Format.SKYLINE
    )
    assert read_table(
        b"ElementLocator\tannotation_G\nReplicate:/a\t1\n", "m.tsv", findings
    ).fmt is (Format.TSV)


@pytest.mark.parametrize(
    ("cell", "blank", "as_text"),
    [
        ("", True, ""),
        ("  ", True, "  "),
        ("\t", True, "\t"),
        (None, True, ""),
        ("a", False, "a"),
        (0, False, "0"),
        (False, False, "False"),
        (True, False, "True"),
        (2.5, False, "2.5"),
    ],
)
def test_cells(cell, blank, as_text):
    assert is_blank(cell) is blank
    assert cell_text(cell) == as_text


# ------------------------------------------------------------------------ writing


def test_serialize_quotes_only_what_needs_it():
    table = Table(
        Format.CSV,
        ["Replicate", "A, B", "C"],
        [Row(["rep1", "x, y", "plain"]), Row(["rep2", "", " padded "])],
    )
    assert serialize(table) == b'Replicate,"A, B",C\nrep1,"x, y",plain\nrep2,, padded \n'


def test_serialize_tsv_and_json():
    assert serialize(Table(Format.TSV, ["Replicate", "A"], [Row(["r", "x\ty"])])) == (
        b'Replicate\tA\nr\t"x\ty"\n'
    )
    table = Table(
        Format.JSON, ["Replicate", "A", "B"], [Row(["r", None, 1.5]), Row(["s", True, 2])]
    )
    assert serialize(table).decode() == (
        '{\n    "r": {\n        "A": null,\n        "B": 1.5\n    },\n'
        '    "s": {\n        "A": true,\n        "B": 2\n    }\n}\n'
    )


# ----------------------------------------------------------------------- reporting


def _result(findings, output=b"x"):
    return Result("meta.csv", findings, output, Format.CSV, 3, 2, 3, 1)


def test_verdicts():
    assert verdict(_result([])) == "accepted, unchanged"
    repair = Finding(Level.REPAIR, "blank-rows", "Dropped 1 completely blank row(s).", ("line 3",))
    assert verdict(_result([repair])) == "accepted, with 1 repair(s)"
    error = Finding(Level.ERROR, "row-length", "Bad.", ())
    assert verdict(_result([error, error], None)) == "REJECTED: 2 problem(s) must be fixed"


def test_console_limits_items_and_report_does_not():
    items = tuple(f"line {i}" for i in range(2, 27))
    finding = Finding(Level.ERROR, "row-length", "Rows differ.", items)
    result = _result([finding], None)
    console = render_console(result, Level.ERROR, limit=10)
    assert console.count("\n") == 11
    assert "... and 15 more (all are listed in the report file)" in console
    report = render_report(result)
    assert all(f"    {item}\n" in report for item in items)
    assert "more (all are listed" not in report


def test_report_of_an_unchanged_file():
    report = render_report(_result([]))
    assert "Result: accepted, unchanged" in report
    assert "No repairs were needed. The file was copied as it is." in report


def test_report_counts_batches():
    result = validate(b"Replicate,G\na,1\nb,2\n", "m.csv", {"p1": ["a.raw"], "p2": ["b.raw"]})
    assert "MS files in the run: 2 in 2 batches" in render_report(result)


# ------------------------------------------------------------- order of the checks


def test_an_unreadable_file_is_reported_with_the_ms_file_problems():
    result = validate(b"", "m.csv", {"p1": ["a.raw"], "p2": ["a.raw"]})
    assert [f.code for f in result.findings] == ["duplicate-ms-file", "empty-file"]


def test_report_settings_are_not_checked_against_a_ragged_table():
    """With rows of the wrong length no cell can be assigned to a column."""
    from metadata_validate.checks import Settings

    result = validate(
        b"Replicate,G\na,1,2\n", "m.csv", {None: ["a.raw"]}, settings=Settings(batch1="Plate")
    )
    assert [f.code for f in result.of(Level.ERROR)] == ["row-length"]


# --------------------------------------------------------------------------- scale


def test_a_large_run_in_which_nothing_matches_is_answered_quickly():
    """Hints are found for the first few missing files only: finding one compares a name
    with every unmatched row, which for thousands of each took a minute."""
    import time

    from metadata_validate.checks import CLOSE_NAME_HINTS

    n = 3000
    ms_files = {None: [f"sample_{i:05}.raw" for i in range(n)]}
    rows = "".join(f"smpl-{i:05},a\n" for i in range(n))
    started = time.monotonic()
    result = validate(("Replicate,Group\n" + rows).encode(), "m.csv", ms_files)
    assert time.monotonic() - started < 20
    missing = next(f for f in result.findings if f.code == "missing-replicate")
    assert len(missing.items) == n
    hinted = [item for item in missing.items if "closest name" in item]
    assert len(hinted) == CLOSE_NAME_HINTS
    assert hinted == list(missing.items[:CLOSE_NAME_HINTS])


# ----------------------------------------------------------------------- packaging


def test_the_two_places_that_state_the_version_agree():
    import re
    from pathlib import Path

    from metadata_validate import __version__

    pyproject = (Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    declared = re.search(r'^version = "([^"]+)"$', pyproject, re.M).group(1)
    assert declared == __version__
