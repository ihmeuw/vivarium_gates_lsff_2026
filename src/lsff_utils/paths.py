"""
=====
Paths
=====

Filesystem locations for the LSFF modeling pipeline.

Each output has an in-repo root, beside the package that produces it::

    0200_pregnancy_sim/mean_draw_artifacts/<vehicle>/<location>.hdf
    0200_pregnancy_sim/sim_results/<vehicle>/<location>/<run>/
    0300_child_sim/mean_draw_artifacts/<vehicle>/<location>.hdf
    0300_child_sim/sim_results/<vehicle>/<location>/<run>/
    0300_child_sim/lbwsg_paf_mean_draw_artifacts/<location>.hdf
    0300_child_sim/lbwsg_pafs/<location>/<run>/
    0400_non_pregnant_anemia_model/results/<vehicle>/<location>/
    5000_analyze_results/results/rescaled_{pregnancy,child}_results/<vehicle>/<location>/

All of them are gitignored: they hold large binaries and psimulate's per-run
metadata, none of which belongs in version control.

Nothing here carries a model iteration number. On the team drive, the same
outputs are grouped by kind under :data:`MODEL_NUMBER`, and that is the
versioned record::

    /mnt/team/simulation_science/pub/models/vivarium_gates_lsff_2026/
    |-- artifacts/<MODEL_NUMBER>/{maternal,child}/<vehicle>/<location>.hdf
    |-- data/<MODEL_NUMBER>/{lbwsg_paf_artifacts,lbwsg_pafs}/
    `-- results/<MODEL_NUMBER>/
        |-- {maternal,child}/<vehicle>/<location>/<run>/
        `-- {non_pregnant_anemia,rescaled_pregnancy,rescaled_child}/<vehicle>/<location>/

:func:`archive_root` maps an in-repo root to its archived counterpart, so a
reader of a published iteration -- the V&V notebooks -- names the root it wants
and lets :data:`MODEL_NUMBER` supply the rest::

    results = latest_results(archive_root(CHILD_RESULTS_ROOT), location, vehicle)

By default ``snakemake`` writes these outputs straight to the team drive under
:data:`MODEL_NUMBER`, through :func:`output_root`, so a new number starts from
nothing and rebuilds every stage. ``--config write_local=true`` writes them to
the in-repo roots instead, and ``archive_last_run.sh`` publishes them later. The
in-repo roots do not move between iterations, so there Snakemake reruns only on
changed inputs or recipe code. Data prep, the NTD model, the summary CSVs and
the executed notebooks stay in the repository either way.

These constants live in ``lsff_utils`` rather than in either simulation package
because the two packages have to agree on them. The child model's population
comes from the maternal model's birth records, so the child artifact build reads
out of the same ``results/`` directory the maternal simulation wrote to.
"""

import fnmatch
import os
from pathlib import Path

#: Repository root, derived from this file's location: <repo>/src/lsff_utils/paths.py.
REPO_ROOT = Path(__file__).resolve().parents[2]

#: The YAML files that data prep reads, and the extracts that their lookup sources read.
DATA_PREP_INPUTS_ROOT = REPO_ROOT / "0100_data_prep" / "inputs"
DATA_PREP_EXTRACTS_ROOT = REPO_ROOT / "0100_data_prep" / "extracts"

#: The CSVs that data prep writes. They are committed. See lsff_utils.models.data_need_loader.
DATA_PREP_RESULTS_ROOT = REPO_ROOT / "0100_data_prep" / "results"

MATERNAL_PKG_ROOT = REPO_ROOT / "0200_pregnancy_sim"
CHILD_PKG_ROOT = REPO_ROOT / "0300_child_sim"

MATERNAL_ARTIFACT_ROOT = MATERNAL_PKG_ROOT / "mean_draw_artifacts"
CHILD_ARTIFACT_ROOT = CHILD_PKG_ROOT / "mean_draw_artifacts"

MATERNAL_RESULTS_ROOT = MATERNAL_PKG_ROOT / "sim_results"
CHILD_RESULTS_ROOT = CHILD_PKG_ROOT / "sim_results"

# The PAF calculation runs as its own simulation between the two artifact builds.
# Its cut-down artifact omits the PAF that the calculation produces, so it must
# never share a path with the full child artifact.
LBWSG_PAF_ARTIFACT_ROOT = CHILD_PKG_ROOT / "lbwsg_paf_mean_draw_artifacts"
LBWSG_PAF_RESULTS_ROOT = CHILD_PKG_ROOT / "lbwsg_pafs"

NON_PREGNANT_ANEMIA_RESULTS_ROOT = REPO_ROOT / "0400_non_pregnant_anemia_model" / "results"

RESCALED_PREGNANCY_RESULTS_ROOT = (
    REPO_ROOT / "5000_analyze_results" / "results" / "rescaled_pregnancy_results"
)
RESCALED_CHILD_RESULTS_ROOT = (
    REPO_ROOT / "5000_analyze_results" / "results" / "rescaled_child_results"
)


# ---------------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------------

#: Label the archive files this iteration under. Bump it to start a new one.
MODEL_NUMBER = "model2.6.4"

#: Team-drive root that ``archive_last_run.sh`` publishes to.
TEAM_ARCHIVE_ROOT = Path("/mnt/team/simulation_science/pub/models/vivarium_gates_lsff_2026")

#: Records the commit a run was produced on. Written into each run directory by
#: the simulation rules, so it travels with the run when it is archived.
GIT_COMMIT_FILE_NAME = "git_commit.txt"

# Where each in-repo root lands in the archive. The repository groups outputs by
# the package that produced them; the archive groups them by kind and iteration,
# so the two layouts do not correspond and the mapping has to be written down.
# Destination is <team>/<kind>/<MODEL_NUMBER>/<subpath>/<the rest of the path>.
ARCHIVE_DESTINATIONS = {
    MATERNAL_ARTIFACT_ROOT: ("artifacts", "maternal"),
    CHILD_ARTIFACT_ROOT: ("artifacts", "child"),
    LBWSG_PAF_ARTIFACT_ROOT: ("data", "lbwsg_paf_artifacts"),
    LBWSG_PAF_RESULTS_ROOT: ("data", "lbwsg_pafs"),
    MATERNAL_RESULTS_ROOT: ("results", "maternal"),
    CHILD_RESULTS_ROOT: ("results", "child"),
    NON_PREGNANT_ANEMIA_RESULTS_ROOT: ("results", "non_pregnant_anemia"),
    RESCALED_PREGNANCY_RESULTS_ROOT: ("results", "rescaled_pregnancy"),
    RESCALED_CHILD_RESULTS_ROOT: ("results", "rescaled_child"),
}

#: Roots holding timestamped simulation runs, archived one run at a time.
RUN_ROOTS = (MATERNAL_RESULTS_ROOT, CHILD_RESULTS_ROOT, LBWSG_PAF_RESULTS_ROOT)


def archive_root(in_repo_root: Path, model_number: str = MODEL_NUMBER) -> Path:
    """Where ``archive_last_run.sh`` publishes what ``in_repo_root`` holds.

    The inverse of the copy the archive script performs, so anything reading a
    published iteration -- the V&V notebooks -- names the in-repo root it wants
    and gets the archived counterpart, rather than restating the archive layout.
    Everything below the root keeps its shape, so :func:`artifact_path`,
    :func:`latest_run` and :func:`latest_results` work against either side.
    """
    try:
        kind, subpath = ARCHIVE_DESTINATIONS[in_repo_root]
    except KeyError:
        raise KeyError(
            f"'{in_repo_root}' is not archived. Pass one of the roots in "
            f"ARCHIVE_DESTINATIONS: {[str(root) for root in ARCHIVE_DESTINATIONS]}."
        ) from None
    return TEAM_ARCHIVE_ROOT / kind / model_number / subpath


#: Environment variable choosing where the 5000 notebooks read pipeline output from.
DATA_SOURCE_ENV_VAR = "LSFF_DATA_SOURCE"

#: Environment variable naming where the pipeline writes: ``"local"`` or a model
#: number. The root Snakefile sets it from ``--config write_local``, so the
#: notebooks and ``make_artifacts`` it starts write where the rules expect.
OUTPUT_TARGET_ENV_VAR = "LSFF_OUTPUT_TARGET"

#: The :func:`source_root` and :func:`output_root` value meaning this working tree.
LOCAL_SOURCE = "local"


def data_source(default: str) -> str:
    """``LSFF_DATA_SOURCE`` if set, else ``default``.

    ``default`` is ``"local"`` for the notebooks Snakemake runs and
    :data:`MODEL_NUMBER` for the validation notebooks.
    """
    return os.environ.get(DATA_SOURCE_ENV_VAR) or default


def output_target() -> str:
    """``LSFF_OUTPUT_TARGET`` if set, else ``"local"``."""
    return os.environ.get(OUTPUT_TARGET_ENV_VAR) or LOCAL_SOURCE


def output_root(in_repo_root: Path, target: str | None = None) -> Path:
    """Where the pipeline writes what ``in_repo_root`` holds.

    ``in_repo_root`` for ``"local"``, otherwise its archive under model number
    ``target``. ``target`` defaults to :func:`output_target`.
    """
    target = target or output_target()
    if target == LOCAL_SOURCE:
        return in_repo_root
    return archive_root(in_repo_root, target)


def source_root(in_repo_root: Path, source: str) -> Path:
    """``in_repo_root`` for ``"local"``, otherwise its archive under model number ``source``.

    An archive the current run is writing to may not exist yet, so it is not
    checked for.
    """
    root = output_root(in_repo_root, source)
    if source in (LOCAL_SOURCE, output_target()):
        return root
    if not root.is_dir():
        raise FileNotFoundError(
            f"'{root}' does not exist. Check that {DATA_SOURCE_ENV_VAR}='{source}' is "
            f"a published model number (published: {archived_model_numbers()}), "
            f"and that it was archived after this output was added to "
            f"ARCHIVE_DESTINATIONS."
        )
    return root


def archived_model_numbers(kind: str = "results") -> list[str]:
    """Iterations published under one archive kind, oldest label first."""
    root = TEAM_ARCHIVE_ROOT / kind
    return sorted(p.name for p in root.glob("*") if p.is_dir())


def artifact_path(artifact_root: Path, location: str, vehicle: str | None = None) -> Path:
    """The artifact for one location (and vehicle, if the root is keyed by one)."""
    root = artifact_root if vehicle is None else artifact_root / vehicle
    return root / f"{location.lower().replace(' ', '_')}.hdf"


# ---------------------------------------------------------------------------
# Run directories
# ---------------------------------------------------------------------------
#
# vivarium names each simulation run after the artifact it ran against and the
# moment it was launched: `<results_dir>/<artifact stem>/<timestamp>/results/`.
# Because artifacts are named `<location>.hdf` and are passed with `-o` pointed
# at the vehicle directory, a run lands at
#
#     <root>/<vehicle>/<location>/<timestamp>/results/
#
# Snakemake cannot name that timestamp in advance, and a rule needs an output
# path it can name. Each simulation rule therefore writes RUN_MARKER_NAME next
# to the run directories once the run succeeds, holding the name of the run it
# just produced. The marker is what Snakemake tracks, what `latest_run` reads,
# and what the archive script uses to pick the run to publish.

RUN_MARKER_NAME = "latest_run.txt"

#: Shell/fnmatch pattern for a psimulate run directory, `YYYY_MM_DD_HH_MM_SS`.
#: "Newest run sorts last" only holds among names of this shape: anything else
#: sharing the run root -- an old flat results folder like `ylls/`, a hand-made
#: `old/` -- sorts after every digit-led timestamp and would be taken as the
#: latest run. Every lookup of the newest run filters on this first; it is a
#: glob rather than a regex so the shell recipe in snakemake_utils can use it too.
RUN_DIR_GLOB = "[0-9][0-9][0-9][0-9]" + "_[0-9][0-9]" * 5


def is_run_dir(path: Path) -> bool:
    """Whether `path` is a timestamp-named psimulate run directory."""
    return path.is_dir() and fnmatch.fnmatchcase(path.name, RUN_DIR_GLOB)


def run_dirs(root: Path) -> list[Path]:
    """Timestamped run directories directly under `root`, oldest first."""
    return sorted(p for p in root.glob("*") if is_run_dir(p))


def run_root(results_root: Path, location: str, vehicle: str | None = None) -> Path:
    """The directory holding every run for one location (and vehicle, if any)."""
    root = results_root if vehicle is None else results_root / vehicle
    return root / location.lower().replace(" ", "_")


def run_marker(results_root: Path, location: str, vehicle: str | None = None) -> Path:
    """Path of the marker naming the most recent successful run."""
    return run_root(results_root, location, vehicle) / RUN_MARKER_NAME


def latest_run(results_root: Path, location: str, vehicle: str | None = None) -> Path:
    """The run directory named by the marker, falling back to the newest run.

    The fallback matters because runs launched by hand -- outside Snakemake, which
    is how a single location usually gets rerun -- leave no marker. Run
    directories are timestamp-named, so the newest sorts last -- among the
    directories that match :data:`RUN_DIR_GLOB`; anything else is ignored.
    """
    root = run_root(results_root, location, vehicle)
    marker = root / RUN_MARKER_NAME
    if marker.exists():
        run = root / marker.read_text().strip()
        if run.exists():
            return run

    runs = run_dirs(root)
    if not runs:
        raise FileNotFoundError(
            f"No simulation runs found under '{root}'. Expected at least one "
            f"timestamped run directory, produced by 'psimulate run -o "
            f"{root.parent}' -- or, under the archive, published there by "
            f"archive_last_run.sh."
        )
    return runs[-1]


def latest_results(results_root: Path, location: str, vehicle: str | None = None) -> Path:
    """The ``results`` directory of the run :func:`latest_run` resolves to."""
    return latest_run(results_root, location, vehicle) / "results"


def measure_path(results_dir: Path, measure: str) -> Path:
    """Locate one observer's output within a run's ``results`` directory.

    Two layouts are in circulation and both are readable by ``pd.read_parquet``:
    ``simulate run`` writes a single ``<measure>.parquet``, while ``psimulate``
    writes a ``<measure>/`` directory of one parquet file per task. Which one a
    given set of results uses depends on how it was produced, so callers ask for
    the measure by name and let this sort it out.
    """
    flat = results_dir / f"{measure}.parquet"
    if flat.exists():
        return flat

    sharded = results_dir / measure
    if sharded.is_dir():
        return sharded

    raise FileNotFoundError(
        f"No '{measure}' output under '{results_dir}'. Expected either "
        f"'{measure}.parquet' or a '{measure}/' directory of parquet files."
    )
