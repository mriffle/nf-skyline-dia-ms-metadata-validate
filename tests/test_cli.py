"""The command line beyond what the corpus covers: wrong calls, messages, console limits."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from corpus import BY_NAME, text
from helpers import new_tool_args, write_inputs

from metadata_validate import __version__
from metadata_validate.cli import main


def run(args, cwd, **env):
    return subprocess.run(
        [sys.executable, "-m", "metadata_validate", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, **env},
        timeout=60,
    )


def write(directory, metadata: bytes, ms_files, name="meta.csv"):
    (directory / name).write_bytes(metadata)
    (directory / "quant_files.json").write_text(json.dumps(ms_files), encoding="utf-8")
    return ["--metadata", name, "--quant-spectra-json", "quant_files.json", "--output-dir", "out"]


CLEAN = text("Replicate,Group", "rep1,a", "rep2,b")
MS = ["rep1.raw", "rep2.raw"]


def test_version(tmp_path):
    done = run(["--version"], tmp_path)
    assert done.returncode == 0
    assert done.stdout.strip() == f"metadata-validate {__version__}"


def test_missing_arguments_is_a_usage_error(tmp_path):
    done = run([], tmp_path)
    assert done.returncode == 2
    assert "--metadata" in done.stderr


@pytest.mark.parametrize(
    ("break_it", "expected"),
    [
        (lambda d: (d / "meta.csv").unlink(), "cannot read the metadata file"),
        (lambda d: (d / "quant_files.json").unlink(), "cannot read the MS file list"),
        (lambda d: (d / "quant_files.json").write_text("[oops"), "is not usable"),
        (lambda d: (d / "quant_files.json").write_text('"rep1.raw"'), "is not usable"),
        (lambda d: (d / "quant_files.json").write_text('{"b1": "rep1.raw"}'), "is not usable"),
        (lambda d: (d / "quant_files.json").write_text("[1, 2]"), "is not usable"),
    ],
)
def test_a_call_that_cannot_be_carried_out_exits_2(tmp_path, break_it, expected):
    """Exit 2 says the program could not do its work; it says nothing about the metadata."""
    args = write(tmp_path, CLEAN, MS)
    break_it(tmp_path)
    done = run(args, tmp_path)
    assert done.returncode == 2
    assert expected in done.stderr
    assert "Traceback" not in done.stderr
    assert not (tmp_path / "out" / "meta.csv").exists()


def test_refuses_to_overwrite_its_input(tmp_path):
    args = write(tmp_path, CLEAN, MS)
    args[-1] = "."
    done = run(args, tmp_path)
    assert done.returncode == 2
    assert "would overwrite" in done.stderr
    assert (tmp_path / "meta.csv").read_bytes() == CLEAN


def test_input_is_never_modified(tmp_path):
    case = BY_NAME["all_repairs_together"]
    write_inputs(case, tmp_path)
    done = run(new_tool_args(case), tmp_path)
    assert done.returncode == 0
    assert (tmp_path / case.file_name).read_bytes() == case.data
    assert (tmp_path / "validated" / case.file_name).read_bytes() == case.output


def test_cleaned_file_and_report_names(tmp_path):
    case = BY_NAME["clean_file_name_with_spaces"]
    write_inputs(case, tmp_path)
    assert run(new_tool_args(case), tmp_path).returncode == 0
    assert sorted(p.name for p in (tmp_path / "validated").iterdir()) == [
        "my replicate metadata.tsv",
        "my replicate metadata.validation_report.txt",
    ]


def test_metadata_given_by_path_in_another_directory(tmp_path):
    (tmp_path / "input").mkdir()
    write(tmp_path / "input", CLEAN, MS)
    done = run(
        ["--metadata", "input/meta.csv", "--quant-spectra-json", "input/quant_files.json"],
        tmp_path,
    )
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "meta.csv").read_bytes() == CLEAN


def test_console_shows_a_few_items_and_the_report_all(tmp_path):
    ms_files = [f"sample_{i:03}.raw" for i in range(40)]
    args = write(tmp_path, text("Replicate,Group", "other,a"), ms_files)
    done = run(args, tmp_path)
    assert done.returncode == 1
    assert "40 MS file(s) have no row" in done.stderr
    assert "sample_009.raw" in done.stderr
    assert "sample_010.raw" not in done.stderr
    assert "... and 30 more" in done.stderr
    report = (tmp_path / "out" / "meta.validation_report.txt").read_text(encoding="utf-8")
    assert all(name in report for name in ms_files)


def test_the_incident_is_explained(tmp_path):
    case = BY_NAME["incident_empty_trailing_columns"]
    write_inputs(case, tmp_path)
    done = run(new_tool_args(case), tmp_path)
    assert done.returncode == 0
    assert "Dropped 2 column(s) that had no name and no values" in done.stdout
    assert "column 11" in done.stdout and "column 12" in done.stdout


@pytest.mark.parametrize(
    ("metadata", "ms_files", "said"),
    [
        (
            text("Replicate,Group", "rep1,a", "rep_2,b"),
            MS,
            "closest name in the metadata: 'rep_2'",
        ),
        (text("Replicate,Group", "REP1,a", "rep2,b"), MS, "differs only in upper and lower case"),
        (text("Replicate,Group", "rep1,a", "rep2,b,c"), MS, "line 3: 3 cell(s)"),
        (text("Replicate,Group,Group", "rep1,a,b", "rep2,b,c"), MS, "'Group': columns 2, 3"),
        (text("Replicate,Group,", "rep1,a,", "rep2,b,x"), MS, "column 3: first value 'x' (line 3)"),
        (text("Replicate,Group", "rep1,a", "rep2,b", "rep1.raw,c"), MS, "line 2 ('rep1'), line 4"),
        (text("Sample,Group", "rep1,a", "rep2,b"), MS, "It is 'Sample'."),
        (text("Group,Replicate", "a,rep1", "b,rep2"), MS, "'Replicate' is column 2"),
    ],
)
def test_messages_say_where_and_what(tmp_path, metadata, ms_files, said):
    done = run(write(tmp_path, metadata, ms_files), tmp_path)
    assert done.returncode == 1
    assert said in done.stderr


def test_did_you_mean(tmp_path):
    args = write(tmp_path, text("Replicate,Plate", "rep1,p1", "rep2,p2"), MS)
    done = run([*args, "--batch1", "Plat"], tmp_path)
    assert done.returncode == 1
    assert (
        "batch_report.batch1 = 'Plat' is not a column of the metadata. Did you mean 'Plate'?"
        in (done.stderr)
    )


def test_console_that_cannot_show_a_character(tmp_path):
    """An ASCII-only console gets escapes, not a crash."""
    args = write(tmp_path, text("Replicate,Größe ", "rep1,1", "rep2,2"), MS)
    done = run(args, tmp_path, PYTHONIOENCODING="ascii")
    assert done.returncode == 0, done.stderr
    assert "Traceback" not in done.stderr
    assert "\\xf6" in done.stdout or "Gr" in done.stdout


def test_main_returns_the_exit_status(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(write(tmp_path, CLEAN, MS)) == 0
    assert "accepted, unchanged" in capsys.readouterr().out
    assert main(write(tmp_path, text("Replicate,Group", "rep1,a"), MS)) == 1


def test_an_internal_error_exits_2_and_says_so(tmp_path, capsys, monkeypatch):
    import metadata_validate.cli as cli

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "validate", boom)
    assert cli.main(write(tmp_path, CLEAN, MS)) == 2
    err = capsys.readouterr().err
    assert "internal error" in err and "not a problem with the metadata file" in err
