# nf-skyline-dia-ms-metadata-validate

Checks the replicate metadata file of an
[nf-skyline-dia-ms](https://github.com/mriffle/nf-skyline-dia-ms) run at the start of the
run, repairs what is safe to repair, and stops the run with a specific message otherwise.

The workflow uses the metadata file to annotate the Skyline document, which happens after
the search and the document merge. A file that Skyline cannot use (an Excel export with
empty trailing columns, for example) used to be found out only there, hours in. This
program finds it in the first minute.

It is a single Python package with no dependencies, published as the image
`quay.io/protio/nf-skyline-dia-ms-metadata-validate`.

## Use

```bash
metadata-validate \
    --metadata replicate_metadata.csv \
    --quant-spectra-json quant_files.json \
    --output-dir validated
```

- `--metadata`: the file to check. `.tsv`, `.csv` (a plain table or a Skyline annotations
  CSV) or `.json`.
- `--quant-spectra-json`: the MS files of the run, as the workflow writes them: a JSON
  list of file names, or a JSON map of batch name to list of file names.
- `--output-dir`: where to write the cleaned file (under the input's name) and the report
  (`<name>.validation_report.txt`). The input is never modified.
- `--chrom-lib-spectra-json`: the chromatogram library MS files (a JSON list).
- `--batch1`, `--batch2`, `--color-var`, `--covariate-var`, `--control-key`,
  `--control-value`: the workflow's QC and batch report parameters that name metadata
  columns or values. `--color-var`, `--covariate-var` and `--control-value` may be repeated.

| Exit status | Meaning |
|---|---|
| 0 | The file is usable. The cleaned file was written; it is a byte-for-byte copy of the input when nothing needed repair. |
| 1 | The file or the report settings need fixing. Every problem found is listed on stderr and in the report; no cleaned file is written. |
| 2 | The program was called wrongly or failed. This says nothing about the metadata. |

## What it does to a file

Every finding has a code, shown in brackets on the console and in the report.

**Repaired** (the run goes on; each repair is listed):

| Code | Repair |
|---|---|
| `byte-order-mark` | The UTF-8 byte-order mark is removed (Excel adds one to "CSV UTF-8" files). |
| `leading-blank-lines` | Blank lines above the header are dropped. |
| `blank-rows` | Completely blank rows are dropped. |
| `header-whitespace` | Spaces around column names are removed. |
| `empty-columns` | Columns with no name and no values are dropped. |
| `replicate-whitespace` | Spaces around replicate names are removed. |
| `replicate-extension` | A replicate name is rewritten so that the workflow's conversion step reads it correctly (see "Replicate names"). |

**Stops the run:**

| Code | Problem |
|---|---|
| `row-length` | A row has fewer or more cells than the header. In JSON: a replicate lacks an annotation others have. |
| `duplicate-column` | A column name is used twice. |
| `unnamed-column` | A column has values but no name. |
| `first-column` | The first column is not named `Replicate`. |
| `empty-replicate` | A row has values but no replicate name. |
| `duplicate-replicate` | A replicate is on more than one row. |
| `missing-replicate` | An MS file of the run has no row. |
| `duplicate-ms-file`, `duplicate-ms-replicate` | The run has an MS file twice, or two MS files that would get the same replicate name. |
| `no-rows`, `no-columns`, `empty-file` | Nothing to annotate with. |
| `column-name-characters`, `value-characters` | A double quote or a line break in a column name, a replicate name or a value (see "What later steps cannot carry"). |
| `unknown-extension`, `extension-case`, `encoding`, `malformed` | The file cannot be read: not `.tsv`/`.csv`/`.json`, the extension not in lower case, not UTF-8, or not valid CSV/TSV/JSON. |
| `unknown-variable`, `unknown-control-value`, `control-settings` | A report parameter names a column or value that does not exist, or `control_key` is set without `control_values` (or the reverse). |
| `chrom-lib-batches` | The chromatogram library MS files are divided into batches. |

**Warned about** (the run goes on):

| Code | Warning |
|---|---|
| `unmatched-row` | A metadata row matches no MS file of the run. One metadata file may cover more samples than a run. |
| `empty-variable` | A column a report parameter names has empty values. |
| `skyline-other-objects`, `skyline-unknown-locator` | A Skyline annotations CSV has rows that are not about replicates. They are kept as they are. |

Values are never changed: a value keeps its spaces, and `NA` stays `NA`.

## Replicate names

Skyline names a replicate after its MS file, without the extension: `S 01.raw` becomes
`S 01`. The `Replicate` column may hold that name, the file name, or the name with another
MS file extension (`.raw`, `.mzML`, `.d`, `.d.zip`, in any case). Nothing else is treated
as an extension, so `S_1.5ug` is the replicate of `S_1.5ug.raw` and not of `S_1.raw`.

The workflow's conversion step (`dia_qc metadata_convert`) drops whatever follows the last
dot of a name, extension or not. So the cleaned file is written to survive that:

| MS file | In the metadata | In the cleaned file | Reads back as |
|---|---|---|---|
| `rep1.raw` | `rep1` or `rep1.raw` | unchanged | `rep1` |
| `S_1.5ug.raw` | `S_1.5ug.raw` | unchanged | `S_1.5ug` |
| `S_1.5ug.raw` | `S_1.5ug` | `S_1.5ug.raw` | `S_1.5ug` |
| `x.d.zip` | `x` or `x.d` | unchanged | `x` |
| `x.d.zip` | `x.d.zip` | `x` | `x` |

That a Bruker `x.d.zip` becomes the Skyline replicate `x` follows from how the workflow
imports it (as the directory `x.d`); it has not been confirmed on real Bruker data.

## What later steps cannot carry

Found by running `dia_qc metadata_convert` (image `quay.io/mauraisa/dia_qc_report:2.7.0`)
and then SkylineCmd (image
`quay.io/protio/pwiz-skyline-i-agree-to-the-vendor-licenses:3.0.26120-bb3c999-fixed`) on a
real document, one odd name or value at a time, on 2026-12-04:

| In | Character | What happens |
|---|---|---|
| a column name | double quote | SkylineCmd rejects its command file |
| a column name | line break | SkylineCmd rejects its command file |
| a value | line break | SkylineCmd rejects the annotations file |
| a value | double quote | the conversion step writes it unescaped; the value arrives changed, with no error |
| the header | no annotation columns at all | the conversion step crashes |

These are stop errors. Everything else tried arrived intact: spaces, commas, tabs, single
quotes, semicolons, `%`, `&`, `<`, `>`, `|`, `^`, `=`, `/`, `:`, backslashes, leading
dashes, non-ASCII text, a 300-character name, a 2,000-character value, and column names
that differ only in case.

## How this differs from the tool it replaces

The workflow used `dia_qc validate params` for this step. `tests/corpus.py` records every
case where the two give a different verdict, with the reason, in the `difference` field
of the case; `tests/test_differential.py` fails if they differ anywhere else. In short:
the old tool accepted ragged rows, repeated column names, unnamed columns, repeated
replicates and quotes in values, all of which went wrong later or silently; and it
rejected a byte-order mark, spaces around a replicate name, and replicate names containing
a dot.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e '.[dev]'

.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/pytest -m "not docker and not image"      # seconds; needs nothing else
```

The tests come in layers:

| Tests | What they check | Needs |
|---|---|---|
| `test_cases.py` | Every case of the corpus (`tests/corpus.py`) through the library and the command line: exit status, findings, cleaned file. | |
| `test_properties.py` | Generated inputs: never a crash; the cleaned file validates again unchanged; repairable defects are repaired back to the original table; one unrepairable defect is refused for that reason; an accepted file always has what the later steps need. | |
| `test_units.py`, `test_cli.py` | The pieces on their own; wrong calls, messages, console limits. | |
| `test_differential.py` | The corpus through the old tool: same verdict except where a case says why not. | Docker, the `dia_qc_report:2.7.0` image |
| `test_downstream.py` | The cleaned file of every accepted case through the conversion step: it converts, no annotation is unnamed, the replicate names are right, no value is `nan`. | the same |
| `test_image.py` | The built image: the corpus inside it, run as a user the image does not know, with what Nextflow needs present. | `METADATA_VALIDATE_IMAGE` |

```bash
docker build -t metadata-validate:dev .
METADATA_VALIDATE_IMAGE=metadata-validate:dev .venv/bin/pytest          # everything; about 5 minutes
```

The tests that need Docker are skipped when it is missing. Set `REQUIRE_DOCKER=1` and
`REQUIRE_IMAGE=1` to make that a failure instead, as CI does.

A change in behaviour is a change to the corpus: add or edit the case first, and if the
verdict now differs from the old tool's, say why in its `difference`.

## Releasing

1. Set the new version in `pyproject.toml` and `src/metadata_validate/__init__.py`.
2. Commit, push, and wait for CI.
3. Publish a GitHub release tagged `v<version>`. The release workflow builds the image,
   runs every test against it, and pushes `quay.io/protio/nf-skyline-dia-ms-metadata-validate:<version>`.
4. Point `images.metadata_validate` in the workflow's `container_images.config` (and the
   default in its `nextflow_schema.json`) at the new tag.

The release workflow needs the repository secrets `QUAY_USERNAME` and `QUAY_PASSWORD`.
