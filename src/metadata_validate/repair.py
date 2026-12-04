"""Repairs and structural checks on a parsed table.

Each function changes the table in place where a repair is safe, and records what it did
or what it refuses. `structure` runs them in the order that makes the messages make sense.
It returns False when the table is too broken for the later checks (which need to know
which cell belongs to which column).
"""

from __future__ import annotations

from .model import (
    MISSING,
    SKYLINE_LOCATOR_HEADER,
    Findings,
    Format,
    Table,
    cell_text,
    is_blank,
)

REPLICATE_HEADER = "Replicate"


def _drop_blank_rows(table: Table, findings: Findings) -> None:
    """A row is blank when every cell is empty. JSON has no such thing as a blank row."""
    if table.fmt is Format.JSON:
        return
    blank = [row for row in table.rows if all(is_blank(cell) for cell in row.cells)]
    if blank:
        blank_ids = {id(row) for row in blank}
        table.rows = [row for row in table.rows if id(row) not in blank_ids]
        findings.repair(
            "blank-rows",
            f"Dropped {len(blank)} completely blank row(s).",
            [row.where for row in blank],
        )


def _check_row_lengths(table: Table, findings: Findings) -> bool:
    width = len(table.header)
    if table.fmt is Format.JSON:
        bad = [
            f"replicate {row.cells[0]!r} has no value for: "
            + ", ".join(repr(table.header[i]) for i, c in enumerate(row.cells) if c is MISSING)
            for row in table.rows
            if any(cell is MISSING for cell in row.cells)
        ]
        if bad:
            findings.error(
                "row-length",
                "Every replicate must have every annotation; write null for an empty value.",
                bad,
            )
        return not bad
    bad = [
        f"{row.where}: {len(row.cells)} cell(s)" for row in table.rows if len(row.cells) != width
    ]
    if bad:
        findings.error(
            "row-length",
            f"The header has {width} column(s), but {len(bad)} row(s) have a different "
            "number of cells. Every row must have one cell per column.",
            bad,
        )
    return not bad


def _trim_header(table: Table, findings: Findings) -> None:
    trimmed = [name for name in table.header if name != name.strip()]
    if trimmed:
        table.header = [name.strip() for name in table.header]
        findings.repair(
            "header-whitespace",
            "Removed spaces from the start or end of column names.",
            [repr(name) for name in trimmed],
        )


def _check_first_column(table: Table, findings: Findings) -> bool:
    if table.fmt in (Format.JSON, Format.SKYLINE):
        return True
    first = table.header[0]
    if first == REPLICATE_HEADER:
        return True
    if first.lower() == REPLICATE_HEADER.lower():
        hint = f"It is {first!r}; the capital R and lower-case rest matter."
    elif REPLICATE_HEADER in table.header:
        position = table.header.index(REPLICATE_HEADER) + 1
        hint = f"'Replicate' is column {position}; move it to the front."
    elif first == "":
        hint = "The first column has no name."
    else:
        hint = f"It is {first!r}."
    findings.error("first-column", f"The first column must be named 'Replicate'. {hint}")
    return False


def _unnamed_columns(table: Table, findings: Findings) -> None:
    """Drop columns with no name and no values; refuse those with no name and values."""
    unnamed = [i for i in range(1, len(table.header)) if table.column_name(i) == ""]
    if not unnamed:
        return
    with_values = []
    empty = []
    for i in unnamed:
        holders = [row for row in table.rows if not is_blank(row.cells[i])]
        if holders:
            with_values.append(
                f"column {i + 1}: first value {cell_text(holders[0].cells[i])!r} "
                f"({holders[0].where})"
            )
        else:
            empty.append(i)
    if with_values:
        findings.error(
            "unnamed-column",
            "A column has values but no name in the header. Give it a name or remove it.",
            with_values,
        )
    if empty:
        keep = [i for i in range(len(table.header)) if i not in empty]
        table.header = [table.header[i] for i in keep]
        for row in table.rows:
            row.cells = [row.cells[i] for i in keep]
        findings.repair(
            "empty-columns",
            f"Dropped {len(empty)} column(s) that had no name and no values (Excel "
            "exports often end with such columns).",
            [f"column {i + 1}" for i in empty],
        )


def _check_duplicate_columns(table: Table, findings: Findings) -> None:
    positions: dict[str, list[int]] = {}
    for i in range(len(table.header)):
        positions.setdefault(table.column_name(i), []).append(i + 1)
    duplicated = [
        f"{name!r}: columns {', '.join(map(str, where))}"
        for name, where in positions.items()
        if len(where) > 1 and name != ""
    ]
    if duplicated:
        findings.error(
            "duplicate-column",
            "A column name is used more than once. Each column needs its own name.",
            duplicated,
        )


def _trim_replicates(table: Table, findings: Findings) -> None:
    trimmed = []
    empty = []
    for row in table.replicate_rows:
        raw = row.cells[0]
        # Outer spaces first, so that a Skyline locator is recognised, then the name's own.
        row.cells[0] = raw.strip()
        if row.cells[0] != "":
            table.set_replicate(row, table.replicate(row).strip())
        if row.cells[0] != raw:
            trimmed.append(f"{row.where}: {table.replicate(row)!r}")
        if table.replicate(row) == "":
            empty.append(row.where)
    if trimmed:
        findings.repair(
            "replicate-whitespace",
            "Removed spaces from the start or end of replicate names.",
            trimmed,
        )
    if empty:
        findings.error(
            "empty-replicate",
            "A row has values but no replicate name.",
            empty,
        )


def _check_carriable(table: Table, findings: Findings) -> None:
    """Refuse what the conversion step or Skyline is known to mishandle.

    Found by experiment with dia_qc 2.7.0 and SkylineCmd (see the README): a double quote
    or a line break in a column name makes SkylineCmd reject its command file; a line
    break in a value makes it reject the annotations file; a double quote in a value is
    written unescaped by the conversion step and silently changes the value.
    """

    def offending(text: str) -> str | None:
        if '"' in text:
            return "a double quote"
        if "\n" in text or "\r" in text:
            return "a line break"
        return None

    names = []
    for i in range(1, len(table.header)):
        name = table.column_name(i)
        what = offending(name)
        if what:
            names.append(f"column {i + 1} ({name!r}) contains {what}")
    if names:
        findings.error(
            "column-name-characters",
            "A column name contains a double quote or a line break, which Skyline does "
            "not accept in an annotation name.",
            names,
        )

    values = []
    for row in table.replicate_rows:
        for i, cell in enumerate(row.cells):
            what = offending(cell) if isinstance(cell, str) else None
            if what:
                column = "the replicate name" if i == 0 else f"column {table.column_name(i)!r}"
                values.append(f"{row.where}, {column}: contains {what}")
    if values:
        findings.error(
            "value-characters",
            "A value contains a double quote or a line break. The steps that write the "
            "annotations into the Skyline document cannot carry either. Remove them.",
            values,
        )


def structure(table: Table, findings: Findings) -> bool:
    """Run the structural repairs and checks. False if the later checks cannot run."""
    _drop_blank_rows(table, findings)
    lengths_ok = _check_row_lengths(table, findings)
    _trim_header(table, findings)
    first_ok = _check_first_column(table, findings)
    if table.fmt is Format.SKYLINE and table.header[0] != SKYLINE_LOCATOR_HEADER:
        # Only reachable through a header such as ' ElementLocator', now trimmed.
        table.header[0] = SKYLINE_LOCATOR_HEADER
    if not lengths_ok:
        # Without one cell per column nothing below can tell which cell is which.
        _check_duplicate_columns(table, findings)
        return False
    _unnamed_columns(table, findings)
    _check_duplicate_columns(table, findings)
    if not first_ok:
        return False
    _trim_replicates(table, findings)
    if not table.replicate_rows:
        findings.error("no-rows", "The file has a header but no replicate rows.")
    if len(table.header) < 2:
        findings.error(
            "no-columns",
            "The file has no annotation columns: there is nothing besides the replicate names.",
        )
    _check_carriable(table, findings)
    return True
