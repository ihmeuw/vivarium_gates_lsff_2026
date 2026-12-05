"""Compute strategies that turn a data need's sources into its values.

To add one, write a method on ``ComputeStrategies`` and decorate it:

    @compute_strategy(units={"compliance": "proportion"})
    def gf_target(self, compliance: float) -> dict[str, float]:
        \"\"\"GF compliance split equally between coverage and effectiveness.\"\"\"
        split = round(sqrt(compliance), 2)
        return {"coverage": split, "effectiveness": split}

Then name it in a data need's ``compute_strategy`` in the YAML. The parameter names are the
keys under that data need's ``parameters``.

Rules:

* Give every parameter a unit in ``units=``. Known units are listed in
  ``lsff_utils.data_prep.strategies.UNITS``. Each value in the YAML gives its own unit, and
  ``call`` converts it to the unit in ``units=`` before calling the strategy, so a strategy
  never converts units. The conversions are in ``strategies.CONVERSIONS``.
* Give it a docstring whose first line is a one-line summary, and type hints.
* Name every parameter: no ``*args`` or ``**kwargs``.
* Return a dict with every value of the data need. A data need with a single value named
  ``value`` can return a bare number instead, or a bare Series with ``whole_mapping=True``.
* Never read files. Sources do that.
* By default it is called once per wealth quintile, sex or scenario entry, with floats.
  With ``whole_mapping=True`` it is called once, with each parameter as a pandas Series
  indexed by those dimensions, and returns a dict of Series.
"""

from lsff_utils.data_prep.strategies import compute_strategy  # noqa: F401


class ComputeStrategies:
    """Every compute strategy. A data need's ``compute_strategy`` names a method here."""

    def identity(self, **values: float) -> dict[str, float]:
        """Return each parameter unchanged as the data need's value of the same name."""
        return dict(values)
