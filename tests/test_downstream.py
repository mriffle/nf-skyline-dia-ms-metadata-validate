"""What the conversion step makes of every cleaned file.

The workflow hands the cleaned file to `dia_qc metadata_convert -o skyline`, which writes
the two files SkylineCmd reads. A cleaned file is only as good as what comes out there.
"""

from __future__ import annotations

import csv

import pytest
from corpus import ACCEPTED
from helpers import run_library

from metadata_validate.model import Format

pytestmark = pytest.mark.docker


def _base(file_name: str) -> str:
    return file_name.rsplit(".", 1)[0]


@pytest.mark.parametrize("case", ACCEPTED, ids=lambda case: case.name)
def test_conversion_of_the_cleaned_file(case, conversions):
    if case.skip_downstream:
        pytest.skip(case.skip_downstream)
    status, log, directory = conversions[case.name]
    assert status == 0, log

    definitions = (directory / f"{_base(case.file_name)}.definitions.bat").read_text(
        encoding="utf-8"
    )
    defined = []
    for line in definitions.splitlines():
        assert line.startswith('--annotation-name="'), line
        name = line[len('--annotation-name="') :].split('" --annotation-targets=', 1)[0]
        assert name != "", "an annotation without a name reached the Skyline command file"
        defined.append(name)

    with open(
        directory / f"{_base(case.file_name)}.annotations.csv", encoding="utf-8", newline=""
    ) as handle:
        rows = list(csv.reader(handle))
    header, body = rows[0], rows[1:]
    assert header[0] == "ElementLocator"
    assert sorted(header[1:]) == sorted(f"annotation_{name}" for name in defined)

    # The replicate names are the ones in the Skyline document: this is what catches a
    # name cut at its last dot.
    assert sorted(row[0] for row in body) == sorted(f"Replicate:/{r}" for r in case.replicates)
    for row in body:
        assert len(row) == len(header)
        assert "nan" not in row[1:], row

    result = run_library(case)
    if result.fmt in (Format.CSV, Format.TSV):
        # Every column arrives, under its own name. (For the other two formats the
        # conversion step leaves out columns that are empty throughout.)
        assert sorted(defined) == sorted(result.names)
