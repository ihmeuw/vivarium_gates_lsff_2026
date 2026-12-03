"""Compute strategies that turn a data need's sources into its values.

To add one, write a function here and decorate it:

    @compute_strategy(units={"compliance": "proportion"})
    def gf_target(compliance: float) -> dict[str, float]:
        \"\"\"GF compliance split equally between coverage and effectiveness.\"\"\"
        split = round(sqrt(compliance), 2)
        return {"coverage": split, "effectiveness": split}

Then name it in a data need's ``compute_strategy`` in the YAML. The parameter names are the
keys under that data need's ``parameters``.

Rules:

* Every parameter has a type hint and a unit in ``units=``. Known units are listed in
  ``lsff_utils.data_prep.strategies.UNITS``. The loader converts source values to these
  units before calling the strategy, so a strategy never converts units.
* The function has a docstring whose first line is a one-line summary. More lines below it,
  such as a citation, are fine.
* It never takes ``*args`` or ``**kwargs``: every parameter is named.
* It returns a dict with every value of its data need.
* It never reads files. Sources do that.
* By default it is called once per wealth quintile, sex or scenario entry, with floats.
  With ``whole_mapping=True`` it is called once, with each parameter as a pandas Series
  indexed by those dimensions, and returns a dict of Series.

``identity`` is built in: it returns each parameter unchanged.
"""

from lsff_utils.data_prep.strategies import compute_strategy  # noqa: F401
