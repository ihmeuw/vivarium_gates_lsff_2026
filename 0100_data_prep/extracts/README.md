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
- `<location>/<survey>_long.csv`, such as `nigeria/dhs_long.csv`, is the microdata extract of
  one survey (`dhs` or `hces`) and one location, with one value per row.
- `<location>/<survey>_sources.json`, such as `nigeria/dhs_sources.json`, is the record of the
  settings that the extract came from. The settings are in the
  `microdata` section of `../inputs/<location>/location.yaml`.

The Gates Foundation snapshot holds every location. Each microdata extract holds one location.

Each survey and location is extracted alone, when its settings in `location.yaml` differ from
its record or it has no record. The extraction skips a location whose arms are all
`run_through: none`. The survey files are on `/snfs1`, so the extraction runs only on the
cluster.

Only the settings are compared, not the survey files. A survey file that is replaced under the
same name does not trigger an extract.

To force a new extract, delete its `<survey>_sources.json`. A change to the extraction code does
not trigger an extract, but it needs a new extract for every location. After such a change,
delete the record of every extract that the code writes.
