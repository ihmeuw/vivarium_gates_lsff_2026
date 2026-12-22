"""A data need: a value that the downstream models need.

A `DataNeed` holds its table and writes it to a CSV. Some data needs come from the YAML
inputs, as an `inputs.input_data_need.InputDataNeed`. The others, such as effective coverage,
are calculated from the data needs of an arm.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from lsff_utils.data_prep import layout

if TYPE_CHECKING:
    from pathlib import Path

    import pandas as pd


class DataNeed:
    """A value that the downstream models need, for one arm, one location or every arm.

    Attributes
    ----------
    name
        The data need's name, such as `fortifiability`. For a data need in a group, it
        is the full name, such as `consumption.share`.
    path
        The inputs file that gives the value, relative to the inputs directory, such as
        `nigeria/wheat.yaml`.
    """

    def __init__(self, name: str, path: str, table: pd.DataFrame | None = None) -> None:
        """Make a data need. `table` is its table, or None if it is not computed yet."""
        self.name = name
        self.path = path
        self._table = table

    def __repr__(self) -> str:
        return f"{type(self).__name__}(name={self.name!r}, path={self.path!r})"

    @property
    def table(self) -> pd.DataFrame:
        """The value: the dimensions that it varies by and `value`, sorted by the dimensions.

        Raises
        ------
        RuntimeError
            If the data need is not computed yet.
        """
        if self._table is None:
            raise RuntimeError(f"data need '{self.name}' in {self.path} is not computed yet")
        return self._table

    def to_csv(self, outputs_dir: Path) -> None:
        """Write the table to the data need's own path in the outputs directory.

        `layout.get_output_file` gives the path. Missing directories are made.
        """
        table = self.table
        path = outputs_dir / layout.get_output_file(self.name, self.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        table.to_csv(path, index=False)


def check_no_dot(name: str, owner: str) -> None:
    """Raise ValueError if a name has a dot. `owner` says what the name is of."""
    # A dot separates a group name from a short name, so no name can have one
    if "." in name:
        raise ValueError(
            f"{owner} '{name}' has a dot. A name cannot have a dot, because a dot "
            "separates a group name from a short name."
        )
