"""Checks of the table against the run: the MS files and the report settings."""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass
from typing import Any

from .model import Findings, Table, cell_text, is_blank

# The MS file types the workflow reads, longest first so that '.d.zip' wins over '.zip'.
# Matched without regard to case.
MS_EXTENSIONS = (".d.zip", ".mzml", ".raw", ".d")

# How many MS files without a row get a "closest name in the metadata" hint. Finding one
# compares the name with every unmatched row, so a run of thousands of files in which
# nothing matches would otherwise take minutes to say so. The first few show the pattern.
CLOSE_NAME_HINTS = 20

# Values the tools downstream treat as "no value".
_NA = re.compile(r"^(NA|NULL|#N/A|NaN)$")


@dataclass(frozen=True)
class Settings:
    """The workflow parameters that name metadata columns or values."""

    batch1: str | None = None
    batch2: str | None = None
    color_vars: tuple[str, ...] = ()
    covariate_vars: tuple[str, ...] = ()
    control_key: str | None = None
    control_values: tuple[str, ...] = ()


class MsFileListError(ValueError):
    """The MS file list handed over by the workflow is not in the expected shape."""


def parse_ms_files(data: Any) -> dict[str | None, list[str]]:
    """Normalise the workflow's MS file JSON to a map of batch name to file names.

    The workflow writes a list of names for a single batch, or a map of batch name to a
    list of names for several.
    """
    if isinstance(data, list):
        if not all(isinstance(name, str) for name in data):
            raise MsFileListError("the MS file list must hold only file names")
        return {None: list(data)}
    if isinstance(data, dict):
        batches: dict[str | None, list[str]] = {}
        for batch, files in data.items():
            if not isinstance(files, list) or not all(isinstance(n, str) for n in files):
                raise MsFileListError(f"batch {batch!r} must hold a list of file names")
            batches[batch] = list(files)
        return batches
    raise MsFileListError("the MS file list must be a list or a map of batch to list")


def split_ms_extension(name: str) -> tuple[str, str]:
    """Split a name into (stem, extension) if it ends in an MS file extension."""
    lowered = name.lower()
    for extension in MS_EXTENSIONS:
        if lowered.endswith(extension) and len(name) > len(extension):
            return name[: -len(extension)], name[-len(extension) :]
    return name, ""


def ms_replicate_name(file_name: str) -> str:
    """The replicate name Skyline gives an MS file: its name without the extension."""
    stem, extension = split_ms_extension(file_name)
    if extension:
        return stem
    return os.path.splitext(file_name)[0]


def _converter_safe(value: str, replicate: str, ms_file: str) -> str:
    """How to write a replicate name so that the conversion step reads it back correctly.

    That step (dia_qc metadata_convert) drops whatever follows the last dot of the name,
    whether or not it is a file extension. A name is safe as written when dropping that
    leaves the replicate name. Otherwise it is written without an extension if the
    replicate name has no dot, and with the MS file's extension if it has.
    """
    if os.path.splitext(value)[0] == replicate:
        return value
    if os.path.splitext(replicate)[0] == replicate:
        return replicate
    extension = split_ms_extension(ms_file)[1] or os.path.splitext(ms_file)[1] or ".raw"
    if extension.lower() == ".d.zip":
        extension = extension[: -len(".zip")]
    return replicate + extension


def check_ms_files(ms_files: dict[str | None, list[str]], findings: Findings) -> dict[str, str]:
    """Check the MS file list itself. Returns a map of replicate name to MS file name."""
    counts: dict[str, list[str | None]] = {}
    for batch, files in ms_files.items():
        for name in files:
            counts.setdefault(name, []).append(batch)
    repeated = [
        f"{name!r}: {len(batches)} times"
        + (
            ""
            if set(batches) == {None}
            else f" (batches {', '.join(sorted({str(b) for b in batches}))})"
        )
        for name, batches in counts.items()
        if len(batches) > 1
    ]
    if repeated:
        findings.error(
            "duplicate-ms-file",
            "The same MS file name is in the run more than once. Each file may be in one "
            "batch only.",
            repeated,
        )

    by_replicate: dict[str, str] = {}
    clashes = []
    for name in counts:
        replicate = ms_replicate_name(name)
        if replicate in by_replicate:
            clashes.append(f"{by_replicate[replicate]!r} and {name!r} are both {replicate!r}")
        else:
            by_replicate[replicate] = name
    if clashes:
        findings.error(
            "duplicate-ms-replicate",
            "Two MS files would get the same replicate name in the Skyline document.",
            clashes,
        )
    return by_replicate


def match_replicates(table: Table, by_replicate: dict[str, str], findings: Findings) -> None:
    """Match metadata rows to MS files; rewrite names the conversion step would misread."""
    by_file = {ms_file: replicate for replicate, ms_file in by_replicate.items()}

    def resolve(value: str) -> str | None:
        if value in by_replicate:
            return value
        if value in by_file:
            return by_file[value]
        stem, extension = split_ms_extension(value)
        if extension and stem in by_replicate:
            return stem
        return None

    seen: dict[str, list[str]] = {}
    matched: set[str] = set()
    unmatched: list[str] = []
    rewritten: list[str] = []
    for row in table.replicate_rows:
        value = table.replicate(row)
        if value == "":
            continue  # already reported
        replicate = resolve(value)
        if replicate is None:
            canonical = split_ms_extension(value)[0]
            unmatched.append(canonical)
        else:
            canonical = replicate
            matched.add(replicate)
            safe = _converter_safe(value, replicate, by_replicate[replicate])
            if safe != value:
                table.set_replicate(row, safe)
                rewritten.append(f"{row.where}: {value!r} written as {safe!r}")
        seen.setdefault(canonical, []).append(f"{row.where} ({value!r})")

    duplicated = [f"{name!r}: {', '.join(rows)}" for name, rows in seen.items() if len(rows) > 1]
    if duplicated:
        findings.error(
            "duplicate-replicate",
            "A replicate is on more than one row. Each replicate needs exactly one row.",
            duplicated,
        )

    missing = [replicate for replicate in by_replicate if replicate not in matched]
    if missing:
        lowered = {name.lower(): name for name in unmatched}
        items = []
        for replicate in missing:
            hint = ""
            if replicate.lower() in lowered:
                hint = (
                    f" (the metadata has {lowered[replicate.lower()]!r}, which differs only "
                    "in upper and lower case)"
                )
            elif len(items) < CLOSE_NAME_HINTS:
                close = difflib.get_close_matches(replicate, unmatched, n=1, cutoff=0.6)
                if close:
                    hint = f" (closest name in the metadata: {close[0]!r})"
            items.append(f"{by_replicate[replicate]}{hint}")
        findings.error(
            "missing-replicate",
            f"{len(missing)} MS file(s) have no row in the metadata. The Replicate column "
            "must hold the name of each MS file, with or without its extension.",
            items,
        )

    if unmatched:
        findings.warning(
            "unmatched-row",
            f"{len(unmatched)} metadata row(s) match no MS file of this run and will not "
            "annotate anything.",
            [repr(name) for name in unmatched],
        )

    if rewritten:
        findings.repair(
            "replicate-extension",
            "Rewrote replicate names so that the step that converts this file for "
            "Skyline reads them correctly (it drops whatever follows the last dot of a "
            "name).",
            rewritten,
        )


def _is_empty_value(cell: Any) -> bool:
    return is_blank(cell) or (isinstance(cell, str) and _NA.match(cell.strip()) is not None)


def check_settings(table: Table, settings: Settings, findings: Findings) -> None:
    """Check that every metadata column or value a workflow parameter names exists."""
    if (settings.control_key is None) != (not settings.control_values):
        findings.error(
            "control-settings",
            "batch_report.control_key and batch_report.control_values must be set "
            "together or both left unset.",
        )

    named: list[tuple[str, str]] = []
    named += [(var, "qc_report.color_vars") for var in settings.color_vars]
    named += [(var, "batch_report.covariate_vars") for var in settings.covariate_vars]
    for var, parameter in (
        (settings.batch1, "batch_report.batch1"),
        (settings.batch2, "batch_report.batch2"),
        (settings.control_key, "batch_report.control_key"),
    ):
        if var is not None:
            named.append((var, parameter))

    names = table.annotation_names
    absent = []
    for var, parameter in named:
        if var in names:
            continue
        close = difflib.get_close_matches(var, names, n=1, cutoff=0.5)
        hint = f" Did you mean {close[0]!r}?" if close else ""
        absent.append(f"{parameter} = {var!r} is not a column of the metadata.{hint}")
    if absent:
        findings.error(
            "unknown-variable",
            "A workflow parameter names a metadata column that does not exist. The "
            f"columns are: {', '.join(repr(n) for n in names) or '(none)'}.",
            absent,
        )

    rows = table.replicate_rows
    if settings.control_key in names and settings.control_values:
        column = names.index(settings.control_key) + 1
        present = {cell_text(row.cells[column]) for row in rows}
        absent_values = [
            f"{value!r} does not occur in column {settings.control_key!r}"
            for value in settings.control_values
            if value not in present
        ]
        if absent_values:
            findings.error(
                "unknown-control-value",
                "batch_report.control_values names a value that no replicate has.",
                absent_values,
            )

    incomplete = []
    for var, parameter in dict.fromkeys(named):
        if var not in names:
            continue
        column = names.index(var) + 1
        empty = sum(1 for row in rows if _is_empty_value(row.cells[column]))
        if empty:
            what = "every" if empty == len(rows) else f"{empty} of {len(rows)}"
            incomplete.append(f"{var!r} ({parameter}) is empty for {what} replicate(s)")
    if incomplete:
        findings.warning(
            "empty-variable",
            "A metadata column used by the QC or batch report has empty values.",
            incomplete,
        )
