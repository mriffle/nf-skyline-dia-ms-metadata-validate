"""Fixtures for the tests that run the old tool in its container.

Both fixtures run every corpus case in one container, because starting the container and
importing the old tool takes far longer than any one case.
"""

from __future__ import annotations

import os
import shlex

import pytest
from corpus import ACCEPTED, CASES
from helpers import (
    OLD_IMAGE,
    docker_available,
    docker_run,
    old_tool_args,
    run_library,
    write_inputs,
)


def _need_docker() -> None:
    if docker_available():
        return
    message = f"needs Docker and the image {OLD_IMAGE}"
    if os.environ.get("REQUIRE_DOCKER"):
        pytest.fail(message)
    pytest.skip(message)


_LOOP = r"""
for d in */; do
    d="${d%/}"
    ( cd "$d" && bash command.sh > command.log 2>&1; echo $? > command.exit )
done
"""


def _collect(root, names):
    results = {}
    for name in names:
        directory = root / name
        exit_file = directory / "command.exit"
        status = int(exit_file.read_text().strip()) if exit_file.exists() else None
        log = (directory / "command.log").read_text(encoding="utf-8", errors="replace")
        results[name] = (status, log, directory)
    return results


@pytest.fixture(scope="session")
def old_tool_runs(tmp_path_factory):
    """`dia_qc validate params` on every case: name -> (exit status, log, directory)."""
    _need_docker()
    root = tmp_path_factory.mktemp("old-tool")
    for case in CASES:
        write_inputs(case, root / case.name)
        command = shlex.join(["dia_qc", "validate", "params", *old_tool_args(case)])
        (root / case.name / "command.sh").write_text(command + "\n", encoding="utf-8")
    done = docker_run(OLD_IMAGE, root, _LOOP)
    assert done.returncode == 0, done.stderr
    return _collect(root, [case.name for case in CASES])


@pytest.fixture(scope="session")
def conversions(tmp_path_factory):
    """`dia_qc metadata_convert -o skyline` on the cleaned file of every accepted case."""
    _need_docker()
    root = tmp_path_factory.mktemp("conversion")
    for case in ACCEPTED:
        directory = root / case.name
        directory.mkdir()
        result = run_library(case)
        assert result.output is not None, case.name
        (directory / case.file_name).write_bytes(result.output)
        command = shlex.join(["dia_qc", "metadata_convert", "-o", "skyline", case.file_name])
        (directory / "command.sh").write_text(command + "\n", encoding="utf-8")
    done = docker_run(OLD_IMAGE, root, _LOOP)
    assert done.returncode == 0, done.stderr
    return _collect(root, [case.name for case in ACCEPTED])
