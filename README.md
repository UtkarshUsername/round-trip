# Round Trip

Round Trip runs repeatable experiments on file conversion. It generates synthetic
files from a seed, sends the same input through multiple conversion routes, and
reports what changed at each step in the terminal.

## Install

Use Python 3.13 or later. In PowerShell, from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

On macOS or Linux, activate with `source .venv/bin/activate`. You can also call
the Python executable in the virtual environment directly with
`-m roundtrip`.

## Run an experiment

```text
roundtrip run --seed 42 --cases 20 --output runs/baseline
roundtrip show runs/baseline tables-0002 --route "xlsx>csv>xlsx"
roundtrip replay runs/baseline tables-0002 --output runs/replay
roundtrip run --seed 42 --cases 20 --route "png>webp>jpeg>png"
```

`--cases` applies to each selected family. Cases alternate between ordinary
inputs and edge cases. Select one family with `--family tables` or
`--family images`. Supply one or more quoted `--route` arguments to replace the
default routes. Omit `--output` to use a timestamped directory under `runs/`.
Each run writes to a new directory, so an earlier result stays available for
inspection.

| Family | Default routes | Checks |
| --- | --- | --- |
| Tables | XLSX to XLSX, and XLSX through CSV or JSON back to XLSX | Sheet names and order, cell presence, values, types, formulas, bold, and number formats |
| Images | PNG to PNG, and PNG through JPEG or WebP back to PNG | Dimensions, alpha, RGB pixel changes, mean absolute RGB error, and the PNG description |

The report counts routes with final content changes and routes with different
final file bytes separately. An archive can change bytes when a writer updates
timestamps. The unexpected and uncertain columns count completed routes with at
least one matching step finding. Source generation has a separate count, so a
precision change while writing the original XLSX is visible before conversions.

Use `show` for per-step findings and paths to the actual files. The run directory
contains the generated originals, all intermediate outputs, and `results.json`
with the input recipe, seeds, converter versions and settings, and file hashes.
`replay` regenerates a single case in a new directory and warns if the recorded
environment differs. File hashes can vary between runs even when content
matches.

## Conversion policies

- CSV exports the first sheet. Values become text, including formula expressions,
  because the experiment does not calculate formulas. CSV imports use a sheet
  called `Table`.
- JSON uses a workbook structure defined by this project. It preserves the cell
  features tracked by the experiment.
- JPEG uses quality 80, 4:2:0 chroma subsampling, and a white background for
  transparency. WebP uses lossless encoding with transparent RGB values retained.
  The adapters carry the PNG description within PNG, and omit it for JPEG and
  WebP. That metadata loss reflects the adapter policy.
- Results describe these conversion settings and the generated cases. Other
  converters, format features, and application behavior need their own checks.

The project uses synthetic data, standard-library modules, and installed
dependencies. Run outputs and local environments are ignored by Git.

## Tests

```text
python -m pip install -e ".[test]"
python -m pytest
```
