"""Shared by the tests: turning a corpus case into library calls, command lines and files."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from corpus import SAME, Case

from metadata_validate.checks import Settings, parse_ms_files
from metadata_validate.model import Level
from metadata_validate.validate import Result, validate

# The image of the tool this program replaces, and of the conversion step that stays.
OLD_IMAGE = os.environ.get("DIA_QC_IMAGE", "quay.io/mauraisa/dia_qc_report:2.7.0")

# Command-line option of this program -> option of `dia_qc validate params`.
OLD_OPTIONS = {
    "batch1": "--batch1",
    "batch2": "--batch2",
    "color-var": "--addColorVar",
    "covariate-var": "--addCovariate",
    "control-key": "--controlKey",
    "control-value": "--addControlValue",
}


def settings_of(case: Case) -> Settings:
    s = case.settings
    return Settings(
        batch1=s.get("batch1"),
        batch2=s.get("batch2"),
        color_vars=tuple(s.get("color-var", ())),
        covariate_vars=tuple(s.get("covariate-var", ())),
        control_key=s.get("control-key"),
        control_values=tuple(s.get("control-value", ())),
    )


def run_library(case: Case) -> Result:
    return validate(
        case.data,
        case.file_name,
        parse_ms_files(case.ms_files),
        parse_ms_files(case.chrom_lib) if case.chrom_lib is not None else None,
        settings_of(case),
    )


def codes(result: Result, level: Level) -> tuple[str, ...]:
    return tuple(f.code for f in result.of(level))


def expected_output(case: Case) -> bytes:
    return case.data if case.output is SAME else case.output


def _flags(settings: dict, names: dict[str, str]) -> list[str]:
    flags: list[str] = []
    for key, value in settings.items():
        for item in value if isinstance(value, list) else [value]:
            flags += [names[key], item]
    return flags


def write_inputs(case: Case, directory: Path) -> None:
    """Write a case's metadata file and MS file lists into a directory."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / case.file_name).write_bytes(case.data)
    (directory / "quant_files.json").write_text(json.dumps(case.ms_files), encoding="utf-8")
    if case.chrom_lib is not None:
        (directory / "chrom_lib_files.json").write_text(
            json.dumps(case.chrom_lib), encoding="utf-8"
        )


def new_tool_args(case: Case, output_dir: str = "validated") -> list[str]:
    """Arguments of this program for a case whose inputs are in the current directory."""
    args = ["--metadata", case.file_name, "--quant-spectra-json", "quant_files.json"]
    if case.chrom_lib is not None:
        args += ["--chrom-lib-spectra-json", "chrom_lib_files.json"]
    args += _flags(case.settings, {key: f"--{key}" for key in OLD_OPTIONS})
    return [*args, "--output-dir", output_dir]


def old_tool_args(case: Case) -> list[str]:
    """Arguments of `dia_qc validate params` for the same case."""
    args = ["--metadata", case.file_name, "--quant-spectra-json", "quant_files.json"]
    if case.chrom_lib is not None:
        args += ["--chrom-lib-spectra-json", "chrom_lib_files.json"]
    return args + _flags(case.settings, OLD_OPTIONS)


def run_command_line(case: Case, directory: Path) -> subprocess.CompletedProcess:
    write_inputs(case, directory)
    return subprocess.run(
        [sys.executable, "-m", "metadata_validate", *new_tool_args(case)],
        cwd=directory,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        return (
            subprocess.run(
                ["docker", "image", "inspect", OLD_IMAGE], capture_output=True, timeout=60
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def docker_run(
    image: str, mount: Path, script: str, timeout: int = 1800
) -> subprocess.CompletedProcess:
    """Run a bash script in a container with `mount` at /work, as the current user."""
    return subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-u",
            f"{os.getuid()}:{os.getgid()}",
            "-e",
            "HOME=/tmp",
            "-v",
            f"{mount}:/work",
            "-w",
            "/work",
            image,
            "bash",
            "-c",
            script,
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
