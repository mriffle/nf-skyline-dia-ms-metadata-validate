"""The built image: the program as the workflow will run it.

Set METADATA_VALIDATE_IMAGE to the image to test, for example

    docker build -t metadata-validate:dev .
    METADATA_VALIDATE_IMAGE=metadata-validate:dev pytest -m image
"""

from __future__ import annotations

import os
import shlex
import subprocess

import pytest
from corpus import CASES
from helpers import docker_run, expected_output, new_tool_args, write_inputs

from metadata_validate import __version__

pytestmark = pytest.mark.image

IMAGE = os.environ.get("METADATA_VALIDATE_IMAGE")


@pytest.fixture(scope="session")
def image():
    if IMAGE:
        return IMAGE
    message = "set METADATA_VALIDATE_IMAGE to the image to test"
    if os.environ.get("REQUIRE_IMAGE"):
        pytest.fail(message)
    pytest.skip(message)


def in_image(image, *command, user=None):
    args = ["docker", "run", "--rm"]
    if user:
        args += ["-u", user]
    return subprocess.run([*args, image, *command], capture_output=True, text=True, timeout=300)


def test_version_is_the_package_version(image):
    """Run through the entrypoint, with no shell: the way `docker run IMAGE COMMAND` does."""
    done = in_image(image, "metadata-validate", "--version")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == f"metadata-validate {__version__}"


def test_what_nextflow_needs_is_there(image):
    """Nextflow runs a task script with bash and measures the task with ps."""
    done = in_image(image, "bash", "-c", "ps -o pid= -p $$ && command -v metadata-validate")
    assert done.returncode == 0, done.stderr


def test_runs_as_a_user_the_image_has_never_heard_of(image):
    """Nextflow runs the container as the launching user, who has no account inside it."""
    script = (
        "cd /tmp && printf 'Replicate,Group,\\nrep1,a,\\n' > m.csv && "
        "printf '[\"rep1.raw\"]' > q.json && "
        "metadata-validate --metadata m.csv --quant-spectra-json q.json --output-dir out && "
        "cat out/m.csv"
    )
    done = in_image(image, "bash", "-c", script, user="12345:54321")
    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith("Replicate,Group\nrep1,a\n")


@pytest.fixture(scope="session")
def corpus_in_image(image, tmp_path_factory):
    """Every corpus case run by the image, in one container."""
    root = tmp_path_factory.mktemp("image")
    for case in CASES:
        write_inputs(case, root / case.name)
        command = shlex.join(["metadata-validate", *new_tool_args(case)])
        (root / case.name / "command.sh").write_text(command + "\n", encoding="utf-8")
    loop = (
        'for d in */; do d="${d%/}"; '
        '( cd "$d" && bash command.sh > command.log 2>&1; echo $? > command.exit ); done'
    )
    done = docker_run(image, root, loop)
    assert done.returncode == 0, done.stderr
    return root


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_corpus_case_in_the_image(case, corpus_in_image):
    directory = corpus_in_image / case.name
    log = (directory / "command.log").read_text(encoding="utf-8", errors="replace")
    assert int((directory / "command.exit").read_text()) == case.exit, log
    assert "Traceback" not in log
    cleaned = directory / "validated" / case.file_name
    if case.exit == 0:
        assert cleaned.read_bytes() == expected_output(case)
    else:
        assert not cleaned.exists()
