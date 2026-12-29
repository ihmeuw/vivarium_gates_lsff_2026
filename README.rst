===============================
vivarium_gates_lsff_2026
===============================

Vivarium model for large-scale food fortification: data prep, a maternal
simulation, a child simulation, and results processing. Snakemake runs every
stage in order and skips the ones that are already up to date.

It only runs inside the IHME network.

.. contents::
   :depth: 1

Setup
-----

::

  curl -LsSf https://astral.sh/uv/install.sh | sh   # install uv, once
  git clone https://github.com/ihmeuw/vivarium_gates_lsff_2026.git
  cd vivarium_gates_lsff_2026
  make build-env                       # build .venv from uv.lock
  source .venv/bin/activate
  snakemake --version                  # check it works

* The environment is a ``.venv`` directory in your checkout, built by
  `uv <https://docs.astral.sh/uv/>`_ from the committed ``uv.lock``. It includes the
  maternal (``0200_pregnancy_sim``) and child (``0300_child_sim``) packages from this
  checkout. Every checkout and worktree gets its own ``.venv``.
* Run ``make build-env`` again whenever you switch branches or pull. Pass
  ``force=yes`` to reinstall every package. Pass ``extras=<extra,...>`` to install
  only those extras of this package from ``pyproject.toml``, for example
  ``extras=test,lint``. A plain ``make build-env`` goes back to the full
  environment. To deactivate, run ``deactivate``.
* ``make build-env`` installs packages from the IHME artifactory, so it needs the
  IHME network.
* This repo does not use conda. ``make build-env`` stops if a named conda environment
  is active, and warns if conda's ``base`` environment is active. Run
  ``conda deactivate`` before you activate ``.venv``.
* We do not support ``uv run`` for this repository. A plain ``uv run`` updates
  ``uv.lock`` when it does not match ``pyproject.toml``, where ``make build-env`` stops.
* To change dependencies, edit ``pyproject.toml``, run ``make lock-versions``, and
  commit ``uv.lock``. ``make upgrade-versions`` moves every locked version to the
  newest that fits, and ``make upgrade-versions package=<name>`` moves one.
* To test an unreleased framework change, point the package at a git commit in the
  ``[tool.uv.sources]`` table of ``pyproject.toml`` and run ``make lock-versions``.
  Such a source must never reach main, and a check fails any pull request into main
  that has a git or path source.
* Older checkouts have a ``.venv`` directory that holds the shared-environment
  overlays. ``make build-env`` stops and prints the command to remove it. The old
  conda environment, ``vivarium_gates_lsff_2026``, is no longer used. Remove it with
  ``conda env remove -n vivarium_gates_lsff_2026``.

Running the model
-----------------

1. Set ``MODEL_NUMBER`` in ``src/lsff_utils/paths.py``. The run is written to the
   team drive under this label.
2. Start ``tmux`` and an ``srun`` with archive access. Request enough time for the
   whole run, because the simulations stop early without an error if the ``srun``
   runs out of time::

     srun -A proj_simscience --mem 100G -c 1 -t 8:00:00 -p all.q -C archive --pty bash

3. Dry run, and check the job table::

     snakemake -n --quiet rules -c1 --config full_scale=true skip_data_prep=true

4. Real run::

     snakemake -c1 -k --config full_scale=true skip_data_prep=true

Where a run writes
~~~~~~~~~~~~~~~~~~

The artifacts, the simulation runs, the LBWSG PAFs, the non-pregnant anemia results
and the rescaled results go to the team drive under ``MODEL_NUMBER``, in the same
layout ``archive_last_run.sh`` produces. Data prep, the NTD model, the per-location
CSVs, the spreadsheet and the executed notebooks stay in your working tree.

* A new ``MODEL_NUMBER`` starts empty, so every stage is rebuilt, the LBWSG PAFs
  included. To keep the PAFs, copy them from the previous iteration with ``cp -a``
  before you run.
* If ``MODEL_NUMBER`` already has output, a real run shows who wrote it last and
  asks before it does anything. Answer ``y`` to resume or rerun into it. Bump
  ``MODEL_NUMBER`` to start a new iteration instead. Without a terminal to answer
  from, as in a batch job, add ``reuse_model_number=true`` to ``--config``.
* Snakemake stops with an error if ``archive_last_run.sh`` has already published
  ``MODEL_NUMBER``.
* Each run appends who started it, from which commit, and with what command to
  ``pipeline_run_info.txt`` under each ``MODEL_NUMBER`` directory.
* Every run directory that a rerun or a failure leaves behind stays on the team
  drive. The ``latest_run.txt`` files name the runs the results came from.
* ``debug=true`` always writes to the working tree.

To write to your working tree instead, add ``write_local=true`` to ``--config``.
Nothing then leaves your clone until you archive it::

     ./archive_last_run.sh -n    # show what would be copied
     ./archive_last_run.sh

Use ``write_local=true`` on a machine that cannot reach ``/mnt/team``. Without it,
Snakemake stops with an error there.

Reading someone else's run
~~~~~~~~~~~~~~~~~~~~~~~~~~

The pipeline notebooks in ``5000_analyze_results`` read wherever the run writes,
and the validation notebooks read the team drive under ``MODEL_NUMBER``. To point
all of them at another iteration, set this before starting Jupyter or Snakemake,
and check out the commit recorded in that iteration's ``pipeline_run_info.txt``
(``archive_info.txt`` if it was archived)::

    export LSFF_DATA_SOURCE=model2.5.0

What to delete
~~~~~~~~~~~~~~

Snakemake only rebuilds what is missing, so deleting output is how you ask for
a stage to be redone. The paths below are for ``write_local=true``. On the team
drive, bump ``MODEL_NUMBER`` instead, or delete the matching directories under it
if nobody else is reading that iteration.

========================================  =======================================================
To redo                                   Delete
========================================  =======================================================
Both simulations (usual rerun)            ``0200_pregnancy_sim/sim_results``
                                          ``0300_child_sim/sim_results``
                                          ``0300_child_sim/mean_draw_artifacts``
                                          ``0400_non_pregnant_anemia_model/results``
Maternal artifact                         ``0200_pregnancy_sim/mean_draw_artifacts``
(GBD data or maternal loader changed)
LBWSG PAFs (takes hours; rarely needed)   ``0300_child_sim/lbwsg_paf*``
Hemoglobin PAF cache                      Its entry in the GBD cache (see below)
(hemoglobin PAF loader changed)
Analysis only                             Nothing. Add ``--forcerun dalys_by_scenario cases_by_scenario``
========================================  =======================================================

* Deleting an artifact does not clear the GBD cache. ``vivarium.gbd_access`` keys
  its cache on function name and arguments, so a changed hemoglobin PAF loader
  still returns the old cached value. Clear only that function, because the cache
  is shared with other model repos::

    find /share/scratch/users/$USER/cache/joblib -type d \
      -name generate_hemoglobin_maternal_disorders_paf -exec rm -rf {} +

* Always delete the two ``sim_results`` directories together. If they don't
  match, the child results come out empty with no error.
* Archive the last run before deleting it, because these directories are the only
  copy.
* In the dry run, ``lbwsg_pafs`` and ``pregnancy_artifacts`` should appear only if
  you deleted their outputs.

Which arms run
~~~~~~~~~~~~~~

``0050_config/location_fortificant_vehicles.csv`` lists the arms (location,
fortificant, vehicle). Its ``run_through`` column says how far the pipeline takes
each one:

==============  ==============================================================
``run_through`` Effect
==============  ==============================================================
``none``        Listed, but nothing runs it.
``data_prep``   ``0100_data_prep`` computes its data needs. No simulations,
                models or results.
``results``     The whole pipeline. A blank value means the same.
==============  ==============================================================

All rows of a (location, vehicle) pair must have the same value. Comparisons in
``location_vehicle_scenario_comparisons.csv`` for arms that don't reach ``results``
stay in the file and are skipped.

Data prep ends with ``check_data_prep_results``, which checks every data prep results
file of the arms that run (finite, non-negative values, shares in [0, 1], all five
wealth quintiles) and stops the run if one fails.

Data prep reads the YAML files in ``0100_data_prep/inputs`` (one for each location and
one for each arm) and writes one CSV per data need to ``0100_data_prep/results``. The
simulations and the notebooks read those CSVs through
``lsff_utils.models.data_need_loader``. If you change the scenarios in ``config.yaml``,
the arms in ``location_fortificant_vehicles.csv`` or a YAML file, run without
``skip_data_prep=true`` and commit the CSVs that change. A test fails if the committed
CSVs do not match the inputs.

Data prep commands
~~~~~~~~~~~~~~~~~~

After you edit the data prep inputs, use the ``lsff`` commands to check them and to run
only data prep. They work from any directory.

* ``lsff validate`` checks the YAML files of every arm that runs. It prints each problem
  with its file and line. Run it again after you fix them, because some checks start only
  after others pass. It takes a few seconds and does not need the cluster.
* ``lsff run`` takes any new extracts, checks the YAML files, and then runs data prep and
  its results check. It stops after the extracts if a YAML file has a problem. Snakemake
  skips the steps that are up to date.
* ``lsff strategies`` lists the compute strategies that a YAML file can name, with their
  parameters and units.

``lsff run`` passes its options to Snakemake, so ``lsff run -n`` is a dry run. It uses
``-c1`` unless you give another value. Data prep writes only to your working tree, so
``lsff run`` does not accept ``write_local``. See "Snakemake flags" for the other options.
``lsff run`` sets its own targets, so a file path does not limit what it runs. It
reads relative paths in the options from the repository root.

Snakemake flags
~~~~~~~~~~~~~~~

Put ``--config`` settings last. Everything after ``--config`` is read as a setting.

==============================================  ==========================================================
Flag                                            Effect
==============================================  ==========================================================
``--config full_scale=true``                    Real run with 200 seeds. Without it you get 10 seeds.
``--config skip_data_prep=true``                Use the committed data prep CSVs as they are. Leave it off
                                                only if you changed the data prep inputs or code.
``--config debug=true``                         One draw and one seed, in the foreground, with a debugger.
``--config write_local=true``                   Write the run to the working tree instead of the team
                                                drive. See "Where a run writes".
``--config reuse_model_number=true``            Write into a ``MODEL_NUMBER`` that already has output
                                                without being asked.
``-c1`` (short for ``--cores 1``)               Run one Snakemake job at a time. Include it in every command.
                                                The simulations still run in parallel on the cluster through
                                                ``psimulate``.
``-n``                                          Dry run: show what would run.
``--quiet rules``                               Only print the job table (use with ``-n``).
``-k``                                          Keep going when one job fails.
``--rerun-triggers mtime``                      Decide what to rerun from file timestamps only. Use it when
                                                the dry run lists data prep jobs, such as
                                                ``compute_*``, after a combination was added to the config.
``--forcerun <rule>``                           Redo one stage, e.g. ``--forcerun dalys_by_scenario``.
``--forceall``                                  Redo everything, data prep included.
``--until <rule>``                              Stop after one stage, e.g. ``--until pregnancy_simulations``.
``<file path>``                                 Build one output and what it needs, e.g.
                                                ``0200_pregnancy_sim/mean_draw_artifacts/rice/nigeria.hdf``.
``--unlock``                                    Clear the lock left by a crashed or killed run.
==============================================  ==========================================================

``true`` can also be written ``t``, ``yes`` or ``y``. ``full_scale=1`` gives you the
small run.

Example commands
~~~~~~~~~~~~~~~~

When you are ready to run, do a dry run first. It prints a table of how many jobs
each stage will run, and nothing is run::

  snakemake -n --quiet rules -c1 --config full_scale=true skip_data_prep=true

Check that the stages you deleted appear in the table and that nothing you meant to
keep does. If the table looks right, run the same command without ``-n --quiet
rules``::

  snakemake -c1 -k --config full_scale=true skip_data_prep=true

To test one arm before a full run, give the file you want built, for example::

  snakemake -c1 --config skip_data_prep=true -- 0200_pregnancy_sim/mean_draw_artifacts/wheat/nigeria.hdf

If something goes wrong
-----------------------

* **A stage failed.** Read the log path Snakemake prints, fix the problem, and run
  the same command again. Finished stages are not redone.
* **Some simulation jobs failed.** Run ``psimulate restart <run directory>``. The
  run directory is the timestamped one under ``sim_results/``.
* **Checking a simulation run finished.** Run
  ``grep -hE "Workflow finished with status|failed job" <run directory>/logs/*/main.log``.
  A full-scale run should report 600 of 600 jobs.
* **Results are empty or all zero.** The maternal and child runs don't match.
  Delete both ``sim_results`` directories and rerun.
* **"Directory is locked".** Run ``snakemake --unlock``, then your command again.
* **It wants to rerun something you expected it to keep.** Add
  ``--config skip_data_prep=true``. If the dry run still lists data prep jobs, also
  add ``--rerun-triggers mtime``. If that doesn't fix it, ask an engineer before
  starting a long run.

Tests
-----

::

  pytest --runslow

Supported Python versions: 3.11, 3.12
