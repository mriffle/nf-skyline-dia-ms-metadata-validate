"""Properties that must hold for any input, checked on generated inputs.

1. Whatever the bytes, the validator answers; it never raises.
2. The cleaned file is a fixed point: validated again it needs no repair and comes back
   byte for byte.
3. A valid table with any mix of the repairable defects is repaired back to that table.
4. A valid table with one defect that cannot be repaired is refused, for that reason.
5. Whatever went in, a cleaned file has what the later steps need: one cell per column,
   distinct non-empty column names, one row per replicate, a row for every MS file, and
   none of the characters those steps mishandle.
"""

from __future__ import annotations

import csv
import io
import json
import os
import string

import pytest
from corpus import ACCEPTED
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from metadata_validate.checks import parse_ms_files, split_ms_extension
from metadata_validate.model import Level
from metadata_validate.validate import validate

BOM = "﻿"

relaxed = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def codes(result, level):
    return [f.code for f in result.of(level)]


def assert_fixed_point(result, file_name, ms_files):
    """The cleaned file is accepted again, with no repair, and unchanged."""
    again = validate(result.output, file_name, ms_files)
    assert again.accepted, [f.message for f in again.of(Level.ERROR)]
    assert codes(again, Level.REPAIR) == []
    assert again.output == result.output


# ---------------------------------------------------------------- 1 and 2: any input

MS_FILE_SETS = st.sampled_from(
    [
        [],
        ["rep1.raw"],
        ["rep1.raw", "rep2.raw"],
        ["rep1.mzML", "a.b.mzML"],
        ["x.d.zip", "rep1.d.zip"],
        ["rep 1.raw", "a.b.c.raw"],
    ]
)
FILE_NAMES = st.sampled_from(["m.csv", "m.tsv", "m.json", "m.CSV", "m.txt", "m"])

# Pieces that, strung together at random, look enough like a metadata file to get past the
# first checks and into every branch of the parsers.
TOKENS = st.sampled_from(
    [
        ",",
        ",",
        ",",
        "\t",
        "\t",
        "\n",
        "\n",
        "\n",
        "\r\n",
        "\r",
        '"',
        '""',
        " ",
        "  ",
        "Replicate",
        "Replicate",
        "replicate",
        "ElementLocator",
        "Replicate:/",
        "annotation_",
        "Molecule:/",
        "rep1",
        "rep2",
        "rep1.raw",
        "rep2.mzML",
        "a.b",
        "x",
        "x.d",
        "x.d.zip",
        "rep 1",
        "Group",
        "Dose",
        "a",
        "b",
        "1",
        "2.5",
        "NA",
        "",
        BOM,
        "\x00",
        "µ",
        "\xa0",
        "{",
        "}",
        "[",
        "]",
        ":",
        "null",
        "true",
        '"rep1"',
        '"Group"',
        '"a"',
        '"\\ud800"',
        '"\\n"',
        "NaN",
        ".",
        "..",
        "'",
    ]
)


@relaxed
@given(data=st.binary(max_size=300), file_name=FILE_NAMES, ms_files=MS_FILE_SETS)
def test_arbitrary_bytes_get_an_answer(data, file_name, ms_files):
    result = validate(data, file_name, {None: ms_files})
    if result.accepted:
        assert_fixed_point(result, file_name, {None: ms_files})


@settings(max_examples=500, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    pieces=st.lists(TOKENS, max_size=60),
    file_name=FILE_NAMES,
    ms_files=MS_FILE_SETS,
    bom=st.booleans(),
)
def test_scrambled_text_gets_an_answer(pieces, file_name, ms_files, bom):
    """Random pieces of file syntax: this reaches the parsers' error paths, little else."""
    data = ((BOM if bom else "") + "".join(pieces)).encode("utf-8")
    result = validate(data, file_name, {None: ms_files})
    assert bool(result.of(Level.ERROR)) == (not result.accepted)
    if result.accepted:
        assert_fixed_point(result, file_name, {None: ms_files})


def assert_usable_downstream(output: bytes, fmt: str, ms_files: list[str]) -> None:
    """What the conversion step and Skyline need of a cleaned delimited file."""
    grid = parse(output, fmt)
    header, rows = grid[0], grid[1:]
    skyline = header[0] == "ElementLocator"
    assert header[0] in ("Replicate", "ElementLocator")
    names = [h.removeprefix("annotation_") if skyline else h for h in header[1:]]
    assert names, "no annotation columns"
    assert all(name != "" and name == name.strip() for name in names)
    assert len(set(names)) == len(names)
    assert not any('"' in name or "\n" in name or "\r" in name for name in names)
    assert all(len(row) == len(header) for row in rows)

    if skyline:
        rows = [row for row in rows if row[0].startswith("Replicate:/")]
        replicates = [row[0].removeprefix("Replicate:/") for row in rows]
    else:
        replicates = [row[0] for row in rows]
    assert rows, "no replicate rows"
    assert all(name != "" and name == name.strip() for name in replicates)
    for row in rows:
        assert not any('"' in cell or "\n" in cell or "\r" in cell for cell in row)
    # The name the conversion step reads back from each row: distinct, and one per MS file.
    read_back = [os.path.splitext(name)[0] for name in replicates]
    expected = {split_ms_extension(name)[0] for name in ms_files}
    assert expected <= set(read_back)
    matched = [name for name in read_back if name in expected]
    assert len(matched) == len(set(matched))


HEADER_FIRST = st.sampled_from(
    ["Replicate"] * 8 + [" Replicate", "replicate", "ElementLocator", ""]
)
HEADER_REST = st.sampled_from(
    [
        "Group",
        "Dose",
        "Note",
        "Group ",
        " Dose",
        "",
        "",
        " ",
        "annotation_Group",
        "annotation_Dose",
        "annotation_",
        "a.b",
        "µ",
        'q"',
        "Replicate",
    ]
)
REPLICATE_CELLS = st.sampled_from(
    [
        "rep1",
        "rep2",
        "rep1",
        "rep2",
        "rep1.raw",
        "rep2.mzML",
        " rep2",
        "rep1 ",
        "",
        "rep9",
        "a.b",
        "a.b.mzML",
        "a.b.c",
        "x",
        "x.d",
        "x.d.zip",
        "rep 1",
        "REP1",
        "Replicate:/rep1",
        "Replicate:/rep2",
        " Replicate:/ rep1 ",
        "Replicate:/a.b",
        "Molecule:/q",
        "junk",
    ]
)
VALUE_CELLS = st.sampled_from(
    ["a", "b", "", "", "  ", "1", "2.5", "NA", "µ", " a ", "a,b", "a\tb", 'x"y', "p\nq", "'"]
)


SAFE_VALUES = st.sampled_from(["a", "b", "", "1", "2.5", "NA", "µ", " a ", "a,b", "a\tb"])
COLUMN_NAMES = st.lists(
    st.sampled_from(["Group", "Dose", "Note", "a.b", "µ", "With Space"]),
    min_size=1,
    max_size=4,
    unique=True,
)
PERTURBATIONS = st.sampled_from(
    [
        "blank-row",
        "empty-line",
        "empty-column",
        "pad-header",
        "duplicate-header",
        "unnamed-column-with-value",
        "short-row",
        "long-row",
        "drop-row",
        "duplicate-row",
        "other-value",
        "other-replicate",
        "other-header",
        "other-first-header",
    ]
)


@st.composite
def nearly_valid_files(draw):
    """A valid delimited file for a set of MS files, then up to two things done to it.

    Starting from a valid file keeps about half of the examples acceptable, so that the
    checks on accepted files run as often as the checks on refused ones.
    """
    fmt = draw(FORMATS)
    ms_files = draw(MS_FILE_SETS)
    skyline = fmt == "csv" and draw(st.integers(0, 4)) == 0
    names = draw(COLUMN_NAMES)
    prefix = "Replicate:/" if skyline else ""
    header = ["ElementLocator" if skyline else "Replicate"]
    header += [f"annotation_{name}" if skyline else name for name in names]
    rows = []
    for ms_file in ms_files:
        stem = split_ms_extension(ms_file)[0]
        written = draw(st.sampled_from([stem, stem, stem, ms_file, f" {stem}", f"{stem}  "]))
        rows.append([prefix + written, *(draw(SAFE_VALUES) for _ in names)])
    if draw(st.integers(0, 3)) == 0:
        rows.append([prefix + "not_in_the_run", *(draw(SAFE_VALUES) for _ in names)])

    for _ in range(draw(st.sampled_from([0, 0, 1, 1, 2]))):
        what = draw(PERTURBATIONS)
        row = draw(st.integers(0, len(rows) - 1)) if rows else None
        column = draw(st.integers(1, len(header) - 1)) if len(header) > 1 else None
        if what == "blank-row":
            rows.insert(
                draw(st.integers(0, len(rows))), [draw(st.sampled_from(["", " "]))] * len(header)
            )
        elif what == "empty-line":
            rows.insert(draw(st.integers(0, len(rows))), [])
        elif what == "empty-column":
            position = draw(st.integers(1, len(header)))
            header.insert(position, draw(st.sampled_from(["", "  "])))
            for cells in rows:
                if cells:
                    cells.insert(position, "")
        elif what == "pad-header" and column:
            header[column] = f" {header[column]}  "
        elif what == "duplicate-header" and column:
            header.append(header[column])
            for cells in rows:
                if cells:
                    cells.append("x")
        elif what == "unnamed-column-with-value" and row is not None and rows[row]:
            header.append("")
            for cells in rows:
                if cells:
                    cells.append("")
            rows[row][-1] = "x"
        elif what == "short-row" and row is not None and len(rows[row]) > 1:
            rows[row].pop()
        elif what == "long-row" and row is not None:
            rows[row].append(draw(st.sampled_from(["", "x"])))
        elif what == "drop-row" and row is not None:
            del rows[row]
        elif what == "duplicate-row" and row is not None:
            rows.append(list(rows[row]))
        elif what == "other-value" and row is not None and column and len(rows[row]) > column:
            rows[row][column] = draw(VALUE_CELLS)
        elif what == "other-replicate" and row is not None and rows[row]:
            rows[row][0] = draw(REPLICATE_CELLS)
        elif what == "other-header" and column:
            header[column] = draw(HEADER_REST)
        elif what == "other-first-header":
            header[0] = draw(HEADER_FIRST)

    line_end = draw(st.sampled_from(["\n", "\n", "\r\n"]))
    text = draw(st.sampled_from(["", "", "", line_end, BOM])) + render(header, rows, fmt, line_end)
    return fmt, text.encode("utf-8"), ms_files


@settings(max_examples=4000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(file=nearly_valid_files())
def test_nearly_valid_files(file):
    fmt, data, ms_files = file
    result = validate(data, f"m.{fmt}", {None: ms_files})
    assert bool(result.of(Level.ERROR)) == (not result.accepted)
    if not result.accepted:
        assert result.output is None
        return
    if not result.of(Level.REPAIR):
        assert result.output == data
    assert result.output.decode("utf-8")[:1] != BOM
    assert_usable_downstream(result.output, fmt, ms_files)
    assert_fixed_point(result, f"m.{fmt}", {None: ms_files})


@st.composite
def nearly_valid_json(draw):
    ms_files = draw(MS_FILE_SETS)
    names = draw(COLUMN_NAMES)
    json_values = st.sampled_from(["a", "", " a ", None, True, False, 1, 2.5, "NA"])
    document = {}
    for ms_file in ms_files:
        stem = split_ms_extension(ms_file)[0]
        written = draw(st.sampled_from([stem, stem, ms_file, f" {stem}"]))
        document[written] = {name: draw(json_values) for name in names}
    if draw(st.integers(0, 3)) == 0:
        document["not_in_the_run"] = {name: draw(json_values) for name in names}
    for _ in range(draw(st.sampled_from([0, 0, 1, 1, 2]))):
        if not document:
            break
        what = draw(
            st.sampled_from(
                [
                    "drop-key",
                    "other-value",
                    "pad-name",
                    "empty-name",
                    "other-replicate",
                    "drop-replicate",
                    "extra-key",
                ]
            )
        )
        replicate = draw(st.sampled_from(sorted(document)))
        entry = document[replicate]
        name = draw(st.sampled_from(names))
        if what == "drop-key":
            entry.pop(name, None)
        elif what == "other-value" and name in entry:
            entry[name] = draw(st.sampled_from(['x"y', "p\nq", [1], {"a": 1}]))
        elif what == "pad-name" and name in entry:
            entry[f" {name} "] = entry.pop(name)
        elif what == "empty-name":
            for other in document.values():
                other[""] = draw(st.sampled_from([None, "", "  ", "x"]))
        elif what == "other-replicate":
            document[draw(st.sampled_from(["", " ", "REP1", "a.b.c", "rep9"]))] = document.pop(
                replicate
            )
        elif what == "drop-replicate":
            del document[replicate]
        elif what == "extra-key":
            entry["Only here"] = "x"
    return json.dumps(document, ensure_ascii=False).encode("utf-8"), ms_files


@settings(max_examples=2000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(file=nearly_valid_json())
def test_nearly_valid_json(file):
    data, ms_files = file
    result = validate(data, "m.json", {None: ms_files})
    assert bool(result.of(Level.ERROR)) == (not result.accepted)
    if not result.accepted:
        return
    cleaned = json.loads(result.output)
    names = [list(entry) for entry in cleaned.values()]
    assert names[0] and all(entry == names[0] for entry in names)
    assert all(name != "" and name == name.strip() and '"' not in name for name in names[0])
    assert all(name != "" and name == name.strip() for name in cleaned)
    for entry in cleaned.values():
        assert not any(isinstance(v, str) and ('"' in v or "\n" in v) for v in entry.values())
    read_back = [os.path.splitext(name)[0] for name in cleaned]
    expected = {split_ms_extension(name)[0] for name in ms_files}
    assert expected <= set(read_back)
    assert_fixed_point(result, "m.json", {None: ms_files})


@pytest.mark.parametrize("case", ACCEPTED, ids=lambda case: case.name)
@settings(max_examples=40, deadline=None)
@given(data=st.data())
def test_damaging_an_accepted_file_never_crashes(case, data):
    """Cut, repeat or overwrite a stretch of a real file: still an answer, never a crash."""
    raw = case.data
    start = data.draw(st.integers(0, len(raw)))
    end = data.draw(st.integers(start, len(raw)))
    how = data.draw(st.sampled_from(["cut", "repeat", "overwrite"]))
    if how == "cut":
        damaged = raw[:start] + raw[end:]
    elif how == "repeat":
        damaged = raw[:end] + raw[start:]
    else:
        damaged = raw[:start] + data.draw(st.binary(max_size=8)) + raw[end:]
    ms_files = parse_ms_files(case.ms_files)  # the corpus keeps them as the workflow writes them
    result = validate(damaged, case.file_name, ms_files)
    if result.accepted:
        assert_fixed_point(result, case.file_name, ms_files)


# ------------------------------------------------------- 3 and 4: generated tables

NAME_ALPHABET = string.ascii_letters + string.digits + "_-. ()%&;:µé试"
VALUE_ALPHABET = NAME_ALPHABET + ",'<>\\/=+"


def _names(alphabet):
    return (
        st.text(alphabet=alphabet, min_size=1, max_size=10).map(str.strip).filter(lambda s: s != "")
    )


@st.composite
def tables(draw):
    """A valid table: (column names, replicate names, value rows)."""
    columns = draw(
        st.lists(
            _names(NAME_ALPHABET).filter(lambda s: s != "Replicate"),
            min_size=1,
            max_size=5,
            unique=True,
        )
    )
    replicates = draw(
        st.lists(
            # A replicate is named after an MS file, so it does not end in an MS extension.
            _names(NAME_ALPHABET).filter(lambda s: split_ms_extension(s)[1] == ""),
            min_size=1,
            max_size=6,
            unique=True,
        )
    )
    values = [
        [draw(st.text(alphabet=VALUE_ALPHABET, max_size=8)) for _ in columns] for _ in replicates
    ]
    return columns, replicates, values


def render(header, rows, fmt, line_end="\n"):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter="\t" if fmt == "tsv" else ",", lineterminator=line_end)
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def parse(data, fmt):
    text = data.decode("utf-8")
    return list(csv.reader(io.StringIO(text, newline=""), delimiter="\t" if fmt == "tsv" else ","))


EXTENSIONS = st.sampled_from([".raw", ".mzML", ".d", ".d.zip"])
FORMATS = st.sampled_from(["csv", "tsv"])


@relaxed
@given(
    table=tables(),
    fmt=FORMATS,
    extension=EXTENSIONS,
    defects=st.sets(
        st.sampled_from(
            [
                "bom",
                "crlf",
                "leading-blank-lines",
                "blank-rows",
                "empty-columns",
                "header-spaces",
                "replicate-spaces",
                "extension-on-replicates",
            ]
        )
    ),
    data=st.data(),
)
def test_repairable_defects_are_repaired_back_to_the_table(table, fmt, extension, defects, data):
    columns, replicates, values = table
    ms_files = {None: [name + extension for name in replicates]}

    header = ["Replicate", *columns]
    written = list(replicates)
    if "extension-on-replicates" in defects:
        written = [name + extension for name in written]
    if "replicate-spaces" in defects:
        written = [f" {name}  " for name in written]
    if "header-spaces" in defects:
        header = [f"  {name} " for name in header]
    rows = [[name, *row] for name, row in zip(written, values, strict=True)]
    if "empty-columns" in defects:
        for position in sorted(
            data.draw(st.lists(st.integers(1, len(header)), min_size=1, max_size=3)), reverse=True
        ):
            header.insert(position, data.draw(st.sampled_from(["", " "])))
            for row in rows:
                row.insert(position, data.draw(st.sampled_from(["", "", "  "])))
    if "blank-rows" in defects:
        for position in sorted(
            data.draw(st.lists(st.integers(0, len(rows)), min_size=1, max_size=3)), reverse=True
        ):
            rows.insert(position, [""] * len(header))
    text = render(header, rows, fmt, "\r\n" if "crlf" in defects else "\n")
    if "leading-blank-lines" in defects:
        text = ("\r\n" if "crlf" in defects else "\n") * 2 + text
    if "bom" in defects:
        text = BOM + text
    raw = text.encode("utf-8")

    result = validate(raw, f"m.{fmt}", ms_files)
    assert result.accepted, [f.message for f in result.of(Level.ERROR)]
    assert codes(result, Level.WARNING) == []

    cleaned = parse(result.output, fmt)
    assert cleaned[0] == ["Replicate", *columns]
    assert [row[1:] for row in cleaned[1:]] == values
    # What the conversion step will read back from each name is the replicate name.
    assert [os.path.splitext(row[0])[0] for row in cleaned[1:]] == replicates

    if not defects and not any(os.path.splitext(name)[0] != name for name in replicates):
        assert result.output == raw
    assert_fixed_point(result, f"m.{fmt}", ms_files)


@relaxed
@given(
    table=tables(),
    fmt=FORMATS,
    defect=st.sampled_from(
        [
            ("duplicate-column", "duplicate-column"),
            ("short-row", "row-length"),
            ("long-row", "row-length"),
            ("unnamed-column", "unnamed-column"),
            ("duplicate-replicate", "duplicate-replicate"),
            ("missing-replicate", "missing-replicate"),
            ("empty-replicate", "empty-replicate"),
            ("quote-in-value", "value-characters"),
            ("line-break-in-value", "value-characters"),
            ("quote-in-name", "column-name-characters"),
            ("no-columns", "no-columns"),
        ]
    ),
    data=st.data(),
)
def test_one_unrepairable_defect_is_refused_for_that_reason(table, fmt, defect, data):
    columns, replicates, values = table
    ms_files = {None: [name + ".raw" for name in replicates]}
    header = ["Replicate", *columns]
    rows = [[name, *row] for name, row in zip(replicates, values, strict=True)]
    which, expected = defect
    target = data.draw(st.integers(0, len(rows) - 1))
    column = data.draw(st.integers(1, len(columns)))

    if which == "duplicate-column":
        header.append(header[column])
        for row in rows:
            row.append("x")
    elif which == "short-row":
        rows[target] = rows[target][:-1]
    elif which == "long-row":
        rows[target].append("x")
    elif which == "unnamed-column":
        header.append("")
        for row in rows:
            row.append("")
        rows[target][-1] = "x"
    elif which == "duplicate-replicate":
        rows.append(list(rows[target]))
    elif which == "missing-replicate":
        del rows[target]
        assume(rows)  # a file with no rows at all is another case
    elif which == "empty-replicate":
        rows[target][0] = ""
        rows[target][column] = "x"
    elif which == "quote-in-value":
        rows[target][column] = 'a"b'
    elif which == "line-break-in-value":
        rows[target][column] = "a\nb"
    elif which == "quote-in-name":
        header[column] = header[column] + '"'
    elif which == "no-columns":
        header = header[:1]
        rows = [row[:1] for row in rows]

    result = validate(render(header, rows, fmt).encode("utf-8"), f"m.{fmt}", ms_files)
    assert not result.accepted
    assert result.output is None
    assert expected in codes(result, Level.ERROR)


@relaxed
@given(table=tables(), extension=EXTENSIONS)
def test_json_round_trip(table, extension):
    columns, replicates, values = table
    ms_files = {None: [name + extension for name in replicates]}
    # Values without the two characters JSON metadata may not carry further.
    document = {
        f" {name}": dict(zip(columns, row, strict=True))
        for name, row in zip(replicates, values, strict=True)
    }
    raw = json.dumps(document, ensure_ascii=False).encode("utf-8")
    result = validate(raw, "m.json", ms_files)
    assert result.accepted, [f.message for f in result.of(Level.ERROR)]
    cleaned = json.loads(result.output)
    assert [os.path.splitext(name)[0] for name in cleaned] == replicates
    assert list(cleaned.values()) == list(document.values())
    assert_fixed_point(result, "m.json", ms_files)


@relaxed
@given(table=tables(), extension=EXTENSIONS)
def test_skyline_annotations_round_trip(table, extension):
    columns, replicates, values = table
    # A column called 'annotation_x' would lose its prefix twice; Skyline never writes one.
    assume(not any(name.startswith("annotation_") for name in columns))
    ms_files = {None: [name + extension for name in replicates]}
    header = ["ElementLocator", *(f"annotation_{name}" for name in columns)]
    rows = [[f"Replicate:/{name}", *row] for name, row in zip(replicates, values, strict=True)]
    rows.append(["MoleculeGroup:/kept as it is", *[""] * len(columns)])
    raw = render(header, rows, "csv").encode("utf-8")
    result = validate(raw, "m.csv", ms_files)
    assert result.accepted, [f.message for f in result.of(Level.ERROR)]
    cleaned = parse(result.output, "csv")
    assert cleaned[0] == header
    assert cleaned[-1] == rows[-1]
    names = [row[0].removeprefix("Replicate:/") for row in cleaned[1:-1]]
    assert [os.path.splitext(name)[0] for name in names] == replicates
    assert [row[1:] for row in cleaned[1:-1]] == values
    assert_fixed_point(result, "m.csv", ms_files)
