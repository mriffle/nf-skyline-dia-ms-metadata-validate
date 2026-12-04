"""The whole check of one metadata file, from bytes to a verdict and a cleaned file."""

from __future__ import annotations

from dataclasses import dataclass, field

from .checks import Settings, check_ms_files, check_settings, match_replicates
from .model import Finding, Findings, Format, Level
from .reader import UTF8_BOM, read_table
from .repair import structure
from .writer import serialize


@dataclass
class Result:
    file_name: str
    findings: list[Finding]
    # The cleaned file. None when the file is refused.
    output: bytes | None
    fmt: Format | None = None
    replicate_rows: int = 0
    annotation_columns: int = 0
    ms_files: int = 0
    batches: int = 0
    names: list[str] = field(default_factory=list)

    def of(self, level: Level) -> list[Finding]:
        return [f for f in self.findings if f.level is level]

    @property
    def accepted(self) -> bool:
        return self.output is not None

    @property
    def repaired(self) -> bool:
        return self.accepted and bool(self.of(Level.REPAIR))


def validate(
    data: bytes,
    file_name: str,
    quant_files: dict[str | None, list[str]],
    chrom_lib_files: dict[str | None, list[str]] | None = None,
    settings: Settings | None = None,
) -> Result:
    """Check and repair one metadata file.

    `data` is the file's content and `file_name` its name (the extension decides the
    format). `quant_files` maps batch name (None for a single batch) to the names of the
    MS files to be quantified. The result holds every finding and, when the file is
    usable, the bytes of the cleaned file: the input itself when nothing was repaired.
    """
    settings = settings or Settings()
    findings = Findings()
    by_replicate = check_ms_files(quant_files, findings)
    if chrom_lib_files is not None and set(chrom_lib_files) != {None}:
        findings.error(
            "chrom-lib-batches",
            "The chromatogram library MS files cannot be divided into batches.",
        )

    result = Result(
        file_name,
        [],
        None,
        ms_files=sum(len(files) for files in quant_files.values()),
        batches=len(quant_files),
    )
    table = read_table(data, file_name, findings)
    if table is not None:
        result.fmt = table.fmt
        if structure(table, findings):
            match_replicates(table, by_replicate, findings)
            check_settings(table, settings, findings)
        result.replicate_rows = len(table.replicate_rows)
        result.annotation_columns = len(table.header) - 1
        result.names = table.annotation_names

    if not findings.has_errors and table is not None:
        repairs = findings.codes(Level.REPAIR)
        if not repairs:
            result.output = data
        elif repairs == ["byte-order-mark"]:
            result.output = data[len(UTF8_BOM) :]
        else:
            result.output = serialize(table)
    result.findings = findings.all
    return result
