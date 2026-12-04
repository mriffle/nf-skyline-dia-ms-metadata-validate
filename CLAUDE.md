# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

The replicate metadata validator of the `nf-skyline-dia-ms` workflow: a dependency-free
Python package, published as a container image, that the workflow runs once at the start
of a run (process `VALIDATE_REPLICATE_METADATA`). It reads the metadata file and the list
of the run's MS files, repairs what is safe, refuses the rest, and writes a cleaned file
and a report. `README.md` is the reference for its behaviour; read it first.

It sits in an umbrella directory beside the workflow (`../nf-skyline-dia-ms`) and its
config GUI (`../nf-skyline-dia-ms-config-gui`). Each is its own git repository.

## The contract with the workflow

The workflow depends on exactly these things. Changing any of them is a two-repository
change (the process is in the workflow's `modules/metadata.nf`):

- the command line: option names, and the JSON shape of the MS file lists;
- the exit status: 0 usable, 1 the metadata needs fixing, 2 the call failed;
- the output: `<output-dir>/<input file name>` and
  `<output-dir>/<input name without extension>.validation_report.txt`;
- that the cleaned file can be read by `dia_qc metadata_convert` and by the QC report,
  which is why a replicate name is written so that dropping what follows its last dot
  gives the replicate name.

The workflow pins an image tag. Nothing here reaches users until a release is published
and the workflow's `container_images.config` is pointed at the new tag.

## Layout

```
src/metadata_validate/
  model.py     Table, Row, Finding, Findings
  reader.py    bytes -> Table (TSV, CSV, Skyline annotations CSV, JSON)
  repair.py    structural repairs and checks on the table
  checks.py    the table against the MS files and the report settings
  writer.py    Table -> bytes, in the format it came in
  validate.py  the whole run: validate(data, file_name, quant_files, ...) -> Result
  report.py    the report file and the console text
  cli.py       arguments and exit status
tests/
  corpus.py    every behaviour as a case: input bytes, expected findings, expected output
  ...          see the table in README.md
```

## Rules

- **No runtime dependencies.** The standard library only. Development tools go in the
  `dev` extra.
- **The corpus comes first.** A change in behaviour starts with a case in
  `tests/corpus.py`. If the new verdict differs from the old tool's
  (`dia_qc validate params`), the case's `difference` says why; the differential test
  fails on a difference nobody listed, and on a listed one that no longer exists.
- **A repair must be unambiguous and must lose nothing.** Anything else is a stop error
  with a message that says where (line, column) and what to do. Values are never changed.
- **Unchanged means byte for byte.** A file that needs no repair is copied, not rewritten.
- **The cleaned file is a fixed point.** Validating it again makes no repair and returns
  the same bytes. The property tests check this on generated inputs.
- **What the later steps cannot carry is decided by experiment**, not by guess: the table
  in README.md records what was run and when. Re-run it when the workflow moves to another
  `dia_qc` or Skyline version.
- Messages are for a scientist reading a Nextflow error: no jargon from this code base,
  and a way out. The console shows ten items per finding; the report shows all.

## Commands

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/pytest -m "not docker and not image"                       # seconds
docker build -t metadata-validate:dev .
METADATA_VALIDATE_IMAGE=metadata-validate:dev .venv/bin/pytest       # everything, ~5 min
```

The differential and downstream tests start one container for the whole corpus and take
about four minutes, nearly all of it the old tool's start-up time per case.

## Releasing

See "Releasing" in README.md. The version is in two places (`pyproject.toml` and
`src/metadata_validate/__init__.py`); a unit test and the release workflow both check that
they agree, and the release workflow checks the tag against them.
