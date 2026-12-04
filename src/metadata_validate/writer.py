"""Write a repaired table back in the format it came in."""

from __future__ import annotations

import csv
import io
import json

from .model import Format, Table


def serialize(table: Table) -> bytes:
    """The cleaned file as bytes: UTF-8, no byte-order mark, LF line endings."""
    if table.fmt is Format.JSON:
        names = table.header[1:]
        data = {row.cells[0]: dict(zip(names, row.cells[1:], strict=True)) for row in table.rows}
        return (json.dumps(data, indent=4, ensure_ascii=False) + "\n").encode("utf-8")

    buffer = io.StringIO(newline="")
    writer = csv.writer(
        buffer,
        delimiter="\t" if table.fmt is Format.TSV else ",",
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writerow(table.header)
    for row in table.rows:
        writer.writerow(row.cells)
    return buffer.getvalue().encode("utf-8")
