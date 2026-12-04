"""The data the program passes between its steps: a parsed table and a list of findings."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any


class Level(str, enum.Enum):
    REPAIR = "repair"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class Finding:
    """One thing the program repaired, warns about, or refuses.

    `message` is a complete sentence about the whole file. `items` holds one line per
    occurrence (a line number, a name), so a caller can show a few and count the rest.
    """

    level: Level
    code: str
    message: str
    items: tuple[str, ...] = ()


class Findings:
    """Collects findings in the order they are made."""

    def __init__(self) -> None:
        self._findings: list[Finding] = []

    def _add(self, level: Level, code: str, message: str, items: Any) -> None:
        self._findings.append(Finding(level, code, message, tuple(str(i) for i in items)))

    def repair(self, code: str, message: str, items: Any = ()) -> None:
        self._add(Level.REPAIR, code, message, items)

    def warning(self, code: str, message: str, items: Any = ()) -> None:
        self._add(Level.WARNING, code, message, items)

    def error(self, code: str, message: str, items: Any = ()) -> None:
        self._add(Level.ERROR, code, message, items)

    def of(self, level: Level) -> list[Finding]:
        return [f for f in self._findings if f.level is level]

    @property
    def all(self) -> list[Finding]:
        return list(self._findings)

    @property
    def has_errors(self) -> bool:
        return any(f.level is Level.ERROR for f in self._findings)

    def codes(self, level: Level | None = None) -> list[str]:
        return [f.code for f in self._findings if level is None or f.level is level]


class Format(str, enum.Enum):
    TSV = "tsv"
    CSV = "csv"
    JSON = "json"
    SKYLINE = "skyline"  # a Skyline annotations CSV: first header is ElementLocator


class _Missing:
    """Marks a JSON replicate that lacks a key other replicates have."""

    def __repr__(self) -> str:
        return "MISSING"


MISSING = _Missing()

SKYLINE_LOCATOR_HEADER = "ElementLocator"
SKYLINE_REPLICATE_PREFIX = "Replicate:/"
SKYLINE_ANNOTATION_PREFIX = "annotation_"


@dataclass
class Row:
    """One data row. `cells[0]` is the replicate name (or the Skyline element locator).

    Cells are strings for the delimited formats. For JSON they are the JSON values
    (None, bool, int, float, str) or MISSING.
    """

    cells: list[Any]
    line: int | None = None
    # A Skyline annotations row that is not about a replicate. Kept as it is.
    passthrough: bool = False

    @property
    def where(self) -> str:
        return f"line {self.line}" if self.line is not None else f"replicate {self.cells[0]!r}"


@dataclass
class Table:
    fmt: Format
    header: list[str]
    rows: list[Row] = field(default_factory=list)

    def column_name(self, index: int) -> str:
        """The name of a column as later steps know it."""
        name = self.header[index]
        if self.fmt is Format.SKYLINE and name.startswith(SKYLINE_ANNOTATION_PREFIX):
            return name[len(SKYLINE_ANNOTATION_PREFIX) :]
        return name

    @property
    def annotation_names(self) -> list[str]:
        return [self.column_name(i) for i in range(1, len(self.header))]

    @property
    def replicate_rows(self) -> list[Row]:
        return [r for r in self.rows if not r.passthrough]

    def replicate(self, row: Row) -> str:
        value = row.cells[0]
        if self.fmt is Format.SKYLINE and value.startswith(SKYLINE_REPLICATE_PREFIX):
            return value[len(SKYLINE_REPLICATE_PREFIX) :]
        return value

    def set_replicate(self, row: Row, value: str) -> None:
        if self.fmt is Format.SKYLINE:
            row.cells[0] = SKYLINE_REPLICATE_PREFIX + value
        else:
            row.cells[0] = value


def is_blank(cell: Any) -> bool:
    """True for a cell that holds nothing: empty or whitespace text, or a JSON null."""
    if cell is None:
        return True
    return isinstance(cell, str) and cell.strip() == ""


def cell_text(cell: Any) -> str:
    """A cell as the text later steps compare against."""
    if cell is None or cell is MISSING:
        return ""
    if isinstance(cell, bool):
        return "True" if cell else "False"
    return str(cell)
