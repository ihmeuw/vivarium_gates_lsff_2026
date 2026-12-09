# Workbooks

Download the GF and literature workbooks here under these names:

- `Nutrition PST Background Data.xlsx`: the GF background data workbook.
- `LSFF_model_inputs.xlsx`: the literature extraction workbook.

The first step of the ETL pipeline (`snakemake -c1 etl`) extracts each workbook whose SHA-256
differs from the one recorded in `../extracts/sources.csv`. It writes the workbook's snapshot
in `../extracts/` and records the workbook's name, saved date and SHA-256 in `sources.csv`.
Workbooks already recorded are skipped. Commit the changed files in `../extracts/`.

Everything in this folder except this README is gitignored.
