# Extraction data

The extraction tables hold the inputs the data prep notebooks read: consumption,
fortifiability, baseline and intervention fortification, and effect sizes. One CSV per table,
one data point per row, all in `generated/`.

| File | Read by |
|---|---|
| `generated/country_vehicle.csv` | `prep_extracted.ipynb` |
| `generated/country_vehicle_fortificant.csv` | `prep_extracted.ipynb` |
| `generated/scenario_definition.csv` | `prep_extracted.ipynb` |
| `generated/vehicle.csv` | `prep_vehicle.ipynb` |

On `main`, `integration/build_extraction.py` writes these tables from the literature and GF
snapshots and `integration/decisions.csv`. That build is not on this branch, because the ETL
pipeline replaces it. Until the ETL pipeline writes the model inputs, nothing on this branch
updates the tables.

## Reading the tables

Read tables in code with `lsff_utils.extraction.load_extraction("<table>")`, never
`pd.read_csv` directly. It fixes column types and validates required columns, allowed
`Quintile`/`Sex` values, duplicated data points and stray whitespace in the columns the
notebooks filter on. `pytest tests/test_extraction.py` runs the same checks.

## A workbook for browsing

`python build_workbook.py` writes `extraction_data_view.xlsx` (gitignored) with each
generated table on its own tab, for reading or sending to collaborators. Changes made in that
file are not read by the pipeline.

## AI use

The entire system for combining data sources was developed by Claude under human
direction. As such, the code in the following python files is completely AI-generated and
has not been carefully reviewed by a human:

- `0100_data_prep/extraction/build_workbook.py`
- `src/lsff_utils/extraction.py`
- `src/lsff_utils/data_prep/extract/`: `gates_foundation.py`, `literature.py` and `vocabulary.py`
- `tests/test_extraction.py`

The following related markdown files are also AI-generated. They have been reviewed but not
thoroughly revised, and they may contain errors:

- `0100_data_prep/extraction/README.md`
