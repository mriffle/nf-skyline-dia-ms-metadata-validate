"""Turn the bytes of a metadata file into a Table.

Reading reports what it cannot read as error findings and returns None. It repairs only
what must be repaired before the text can be parsed at all (the byte-order mark); every
other repair is made later, on the parsed table.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from typing import Any

from .model import (
    MISSING,
    SKYLINE_LOCATOR_HEADER,
    SKYLINE_REPLICATE_PREFIX,
    Findings,
    Format,
    Row,
    Table,
)

UTF8_BOM = b"\xef\xbb\xbf"
UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")

EXTENSIONS = {".tsv": Format.TSV, ".csv": Format.CSV, ".json": Format.JSON}

# What a Skyline element locator looks like, as the tool this program feeds reads it.
_LOCATOR = re.compile(r"^([A-Z][A-Za-z]+):/")


def format_from_name(file_name: str, findings: Findings) -> Format | None:
    """The format a file name promises. A CSV may turn out to be a Skyline annotations CSV."""
    extension = os.path.splitext(file_name)[1]
    fmt = EXTENSIONS.get(extension)
    if fmt is not None:
        return fmt
    if extension.lower() in EXTENSIONS:
        findings.error(
            "extension-case",
            f"The file extension {extension!r} must be written in lower case "
            f"({extension.lower()!r}): the step that reads this file next does not "
            "recognise it otherwise. Rename the file.",
        )
        return None
    findings.error(
        "unknown-extension",
        f"The file name ends in {extension!r}. The metadata file must be a .tsv, .csv or "
        ".json file."
        if extension
        else "The file name has no extension. The metadata file must be a .tsv, .csv or "
        ".json file.",
    )
    return None


def decode(data: bytes, findings: Findings) -> str | None:
    if data.startswith(UTF16_BOMS):
        findings.error(
            "encoding",
            "The file is saved as UTF-16 (Excel calls this 'Unicode Text'). Save it as "
            "UTF-8, for example with Excel's 'CSV UTF-8' file type.",
        )
        return None
    if data.startswith(UTF8_BOM):
        data = data[len(UTF8_BOM) :]
        findings.repair(
            "byte-order-mark",
            "Removed the byte-order mark at the start of the file (Excel adds one when "
            "saving as 'CSV UTF-8').",
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        line = data[: error.start].count(b"\n") + 1
        findings.error(
            "encoding",
            f"The file is not valid UTF-8 text (first problem on line {line}). Save it as "
            "UTF-8, for example with Excel's 'CSV UTF-8' file type.",
        )
        return None
    if "\x00" in text:
        findings.error(
            "encoding",
            "The file contains NUL characters, so it is not a plain text file (it may be "
            "UTF-16 or a spreadsheet file). Save it as UTF-8 text.",
        )
        return None
    if text.strip() == "":
        findings.error("empty-file", "The file is empty.")
        return None
    return text


def _read_delimited(text: str, delimiter: str, findings: Findings) -> list[Row] | None:
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    rows: list[Row] = []
    previous_line = 0
    try:
        for cells in reader:
            rows.append(Row(cells, line=previous_line + 1))
            previous_line = reader.line_num
    except csv.Error as error:
        findings.error(
            "malformed",
            f"The file cannot be read as {'tab' if delimiter == chr(9) else 'comma'}-separated "
            f"text: {error} (near line {reader.line_num}). The usual cause is a "
            'double quote (") that is not closed.',
        )
        return None
    return rows


def _mark_skyline_rows(table: Table, findings: Findings) -> None:
    """Find the rows of a Skyline annotations CSV that are about replicates."""
    other_objects: dict[str, int] = {}
    unknown: list[str] = []
    for row in table.rows:
        locator = row.cells[0].strip() if row.cells else ""
        if locator == "":
            continue  # a blank row, or one without a locator; the table checks deal with it
        if locator.startswith(SKYLINE_REPLICATE_PREFIX):
            continue
        row.passthrough = True
        match = _LOCATOR.match(locator)
        if match is None:
            unknown.append(f"{row.where}: {locator}")
        else:
            other_objects[match.group(1)] = other_objects.get(match.group(1), 0) + 1
    if unknown:
        findings.warning(
            "skyline-unknown-locator",
            f"{len(unknown)} row(s) do not start with a Skyline element locator such as "
            "'Replicate:/name'. They are kept as they are and not checked.",
            unknown,
        )
    if other_objects:
        findings.warning(
            "skyline-other-objects",
            "The file has annotations for things other than replicates. They are kept as "
            "they are and not checked.",
            [f"{name}: {count} row(s)" for name, count in sorted(other_objects.items())],
        )


class _JsonProblem(ValueError):
    pass


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _JsonProblem(f"the key {key!r} appears twice in one object")
        result[key] = value
    return result


def _reject_constant(name: str) -> Any:
    raise _JsonProblem(f"{name} is not a JSON value")


def _read_json(text: str, findings: Findings) -> Table | None:
    try:
        data = json.loads(
            text, object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_constant
        )
    except (json.JSONDecodeError, _JsonProblem, RecursionError) as error:
        findings.error("malformed", f"The file cannot be read as JSON: {error}.")
        return None

    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in json.dumps(data, ensure_ascii=False)):
        findings.error(
            "malformed",
            "The file cannot be read as JSON: a text holds half of a surrogate pair "
            "(a \\uD800 to \\uDFFF escape without its other half).",
        )
        return None

    shape = (
        "The JSON file must be an object of replicates, each an object of annotations: "
        '{"replicate name": {"annotation name": value, ...}, ...}.'
    )
    if not isinstance(data, dict) or not data:
        findings.error("malformed", shape)
        return None

    header = ["Replicate"]
    positions: dict[str, int] = {}
    trimmed: list[str] = []
    problems: list[str] = []
    objects: list[tuple[str, dict[str, Any]]] = []
    for replicate, entries in data.items():
        if not isinstance(entries, dict):
            problems.append(f"replicate {replicate!r}: its value is not an object")
            continue
        named: dict[str, Any] = {}
        for key, value in entries.items():
            if value is not None and not isinstance(value, (bool, int, float, str)):
                problems.append(
                    f"replicate {replicate!r}, {key!r}: the value is a list or an object"
                )
                continue
            name = key.strip()
            if name != key and key not in trimmed:
                trimmed.append(key)
            if name in named:
                problems.append(
                    f"replicate {replicate!r}: the annotation name {name!r} appears twice "
                    "once surrounding spaces are removed"
                )
                continue
            named[name] = value
            if name not in positions:
                positions[name] = len(header)
                header.append(name)
        objects.append((replicate, named))
    if problems:
        findings.error("malformed", shape, problems)
        return None
    if trimmed:
        findings.repair(
            "header-whitespace",
            "Removed spaces from the start or end of annotation names.",
            [repr(name) for name in trimmed],
        )

    table = Table(Format.JSON, header)
    for replicate, named in objects:
        cells: list[Any] = [replicate] + [MISSING] * (len(header) - 1)
        for name, value in named.items():
            cells[positions[name]] = value
        table.rows.append(Row(cells))
    return table


def read_table(data: bytes, file_name: str, findings: Findings) -> Table | None:
    """Parse a metadata file. Returns None, with error findings, if it cannot be parsed."""
    fmt = format_from_name(file_name, findings)
    if fmt is None:
        return None  # not a text format we know; its content says nothing more
    text = decode(data, findings)
    if text is None:
        return None

    if fmt is Format.JSON:
        return _read_json(text, findings)

    rows = _read_delimited(text, "\t" if fmt is Format.TSV else ",", findings)
    if rows is None:
        return None
    # Blank lines above the header are not the header.
    leading = []
    while rows and all(cell.strip() == "" for cell in rows[0].cells):
        leading.append(rows.pop(0))
    if not rows:
        findings.error("empty-file", "The file is empty.")
        return None
    if leading:
        findings.repair(
            "leading-blank-lines",
            f"Dropped {len(leading)} blank line(s) above the header.",
            [row.where for row in leading],
        )
    header_row = rows.pop(0)
    table = Table(fmt, header_row.cells, rows)
    if fmt is Format.CSV and table.header[0].strip() == SKYLINE_LOCATOR_HEADER:
        table.fmt = Format.SKYLINE
        _mark_skyline_rows(table, findings)
    return table
