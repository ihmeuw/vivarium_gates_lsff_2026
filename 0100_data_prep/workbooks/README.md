# Workbooks

Download the Gates Foundation background data workbook here as
`Nutrition PST Background Data.xlsx`.

The first step of the ETL pipeline (`snakemake -c1 etl`) extracts the workbook when its SHA-256
differs from the one recorded in `../extracts/sources.csv`. It writes the snapshot
`../extracts/gates_foundation_long.csv` and records the workbook's name, saved date and SHA-256
in `sources.csv`. A workbook already recorded is skipped. Commit the changed files in
`../extracts/`.

Everything in this folder except this README is gitignored.
