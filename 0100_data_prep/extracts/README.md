# Extracts

The ETL pipeline (`snakemake -c1 etl`) writes the files in this folder. Commit them when they
change.

- `gates_foundation_long.csv` and `sources.csv` are the Gates Foundation workbook snapshot and
  its record. See `../workbooks/README.md`. The snapshot has the same columns as the microdata
  extracts, plus `year` and the sheet, cell and raw text of each value. It holds only the
  national values (wealth quintile `total`) and the wealth quintile values. The subnational,
  zone, region, division and urban/rural values are left out. A row whose cell has no number
  is kept with an empty `value`, and a lookup that selects it fails and names the cell. Taking
  the snapshot logs a warning when the mean of a series' five quintiles is more than 10% from
  its total.
- `dhs_long.csv` and `hces_long.csv` are the DHS and HCES microdata extracts, one value per row.
  `microdata_sources.csv` records the settings that each extract came from. They are in the
  `microdata` section of each `../inputs/<location>/location.yaml`.

A survey is extracted, for all of its locations, when its settings in the `location.yaml`
files differ from the ones recorded in `microdata_sources.csv`. A change to the extraction
code alone does not trigger a new extract. To force one, delete that survey's rows from
`microdata_sources.csv`. The survey files are on `/snfs1`, so the extraction runs only on the
cluster.
