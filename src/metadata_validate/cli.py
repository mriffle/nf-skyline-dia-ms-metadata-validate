"""Command line of the metadata validator.

Exit status: 0 the file is usable (the cleaned copy was written); 1 the file or the
settings need fixing; 2 the program was called wrongly or failed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

from . import __version__
from .checks import MsFileListError, Settings, parse_ms_files
from .model import Level
from .report import render_console, render_report, verdict
from .validate import validate

EXIT_OK = 0
EXIT_REJECTED = 1
EXIT_FAILED = 2


class _CallError(Exception):
    """The program cannot do what it was asked; nothing is wrong with the metadata."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="metadata-validate",
        description=(
            "Check the replicate metadata file of an nf-skyline-dia-ms run against the "
            "run's MS files, repair what is safe to repair, and write the cleaned file "
            "and a report."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--metadata", required=True, help="the metadata file (.tsv, .csv or .json)")
    parser.add_argument(
        "--quant-spectra-json",
        required=True,
        help="JSON file listing the MS files to be quantified: a list of names, or a "
        "map of batch name to list of names",
    )
    parser.add_argument(
        "--chrom-lib-spectra-json",
        help="JSON file listing the chromatogram library MS files (a list of names)",
    )
    parser.add_argument(
        "--output-dir",
        default=".",
        help="directory for the cleaned file (same name as the input) and the report "
        "(default: the current directory)",
    )
    variables = parser.add_argument_group(
        "report settings", "workflow parameters that name metadata columns or values"
    )
    variables.add_argument("--batch1", help="batch_report.batch1")
    variables.add_argument("--batch2", help="batch_report.batch2")
    variables.add_argument(
        "--color-var", action="append", default=[], help="qc_report.color_vars (repeatable)"
    )
    variables.add_argument(
        "--covariate-var",
        action="append",
        default=[],
        help="batch_report.covariate_vars (repeatable)",
    )
    variables.add_argument("--control-key", help="batch_report.control_key")
    variables.add_argument(
        "--control-value",
        action="append",
        default=[],
        help="batch_report.control_values (repeatable)",
    )
    return parser


def _read_ms_files(path: str, what: str) -> dict[str | None, list[str]]:
    try:
        with open(path, encoding="utf-8") as handle:
            return parse_ms_files(json.load(handle))
    except OSError as error:
        raise _CallError(f"cannot read the {what} file list {path!r}: {error}") from error
    except (json.JSONDecodeError, MsFileListError) as error:
        raise _CallError(f"the {what} file list {path!r} is not usable: {error}") from error


def _run(args: argparse.Namespace) -> int:
    quant_files = _read_ms_files(args.quant_spectra_json, "MS")
    chrom_lib_files = (
        _read_ms_files(args.chrom_lib_spectra_json, "chromatogram library")
        if args.chrom_lib_spectra_json
        else None
    )
    try:
        with open(args.metadata, "rb") as handle:
            data = handle.read()
    except OSError as error:
        raise _CallError(f"cannot read the metadata file {args.metadata!r}: {error}") from error

    file_name = os.path.basename(args.metadata)
    output_path = os.path.join(args.output_dir, file_name)
    report_path = os.path.join(
        args.output_dir, os.path.splitext(file_name)[0] + ".validation_report.txt"
    )
    try:
        os.makedirs(args.output_dir, exist_ok=True)
        if os.path.exists(output_path) and os.path.samefile(output_path, args.metadata):
            raise _CallError(
                "the output directory holds the metadata file itself; the cleaned copy "
                "would overwrite it. Give another --output-dir."
            )
    except OSError as error:
        raise _CallError(f"cannot use the output directory {args.output_dir!r}: {error}") from error

    result = validate(
        data,
        file_name,
        quant_files,
        chrom_lib_files,
        Settings(
            batch1=args.batch1,
            batch2=args.batch2,
            color_vars=tuple(args.color_var),
            covariate_vars=tuple(args.covariate_var),
            control_key=args.control_key,
            control_values=tuple(args.control_value),
        ),
    )

    try:
        with open(report_path, "w", encoding="utf-8") as handle:
            handle.write(render_report(result))
        if result.output is not None:
            with open(output_path, "wb") as handle:
                handle.write(result.output)
    except OSError as error:
        raise _CallError(f"cannot write to {args.output_dir!r}: {error}") from error

    print(f"Replicate metadata {file_name}: {verdict(result)}")
    for level in (Level.REPAIR,):
        text = render_console(result, level)
        if text:
            print(text)
    for level in (Level.WARNING, Level.ERROR):
        text = render_console(result, level)
        if text:
            print(text, file=sys.stderr)
    if not result.accepted:
        print(
            f"The replicate metadata file {file_name} was rejected. Fix the problems "
            "listed above in the file that replicate_metadata points to, then start the "
            "workflow again with -resume.",
            file=sys.stderr,
        )
        return EXIT_REJECTED
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    # A console that cannot show a character in a name gets an escape, not a crash.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    args = build_parser().parse_args(argv)
    try:
        return _run(args)
    except _CallError as error:
        print(f"metadata-validate: {error}", file=sys.stderr)
        return EXIT_FAILED
    except Exception:
        traceback.print_exc()
        print(
            "metadata-validate: internal error. This is a bug in the validator, not a "
            "problem with the metadata file.",
            file=sys.stderr,
        )
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
