"""The sources of the data needs in the YAML, and the references to their values.

A `Source` is one source as written in the YAML. It has either one `SourceValue` or named
values, each a `SourceValue`. A `ParameterReference` is what a parameter of a data need
gives: the name of a source and, for a source with named values, the name of one value.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from lsff_utils.data_prep.inputs import reader
from lsff_utils.data_prep.inputs.fields import LOOKUP_FILTER_DEFAULTS, LOOKUP_SOURCES

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any


@dataclasses.dataclass(frozen=True)
class SourceValue:
    """One value of a source: a number, a file that holds a table, or a lookup, and its unit.

    Exactly one of `value`, `file` and `filters` is set. The parse stage builds it from
    fields that it has checked.
    """

    value: float | None
    """What `value` gives: one number. None if the value comes from a file or a lookup."""
    file: str | None
    """What `file` gives: the path of a CSV, relative to the data directory. None if the
    value is a number or a lookup."""
    unit: str
    """What `units` gives: the unit of the value."""
    line: int
    """The 1-based line of the source's key or, for a named value, of the value's key."""
    filters: dict[str, Any] | None = None
    """For a lookup, the value of each extract column that it selects rows by, such as
    `{"metric": "coverage", "wealth_quintile": "total"}`. None if the value is not a
    lookup. A dimension column of the extract, such as `sex`, that no filter selects stays
    a dimension of the value's table, unless it is blank in every row. `pregnant` is never
    a dimension."""

    @classmethod
    def from_fields(
        cls, source_name: str, fields: Mapping[Any, Any], line: int
    ) -> SourceValue:
        """Build one value of a source from its fields: a `value` or `file` and its units,
        or, for a lookup source, its filters and units.

        For a lookup source, every field but `units` is a filter, and the source's
        defaults in `LOOKUP_FILTER_DEFAULTS` fill the filters that are not given. `fields`
        is the mapping of a source or of a named value, as loaded. The parse stage must
        have checked it.
        """
        if source_name not in LOOKUP_SOURCES:
            return cls(
                value=fields.get("value"),
                file=fields.get("file"),
                unit=fields["units"],
                line=line,
            )
        given = {column: value for column, value in fields.items() if column != "units"}
        return cls(
            value=None,
            file=None,
            unit=fields["units"],
            line=line,
            filters={**LOOKUP_FILTER_DEFAULTS.get(source_name, {}), **given},
        )


@dataclasses.dataclass(frozen=True)
class Source:
    """One source of a data need: where its values come from, and the values.

    The parse stage builds it from a source in the YAML that it has checked. A source has
    either one value or named values. Use `value_names` and `get_value` to read them.
    """

    name: str
    """The source's key under `sources`, such as `nfcms_2021`."""
    citation: str | None
    """What `citation` gives: where the values come from. None for a lookup with no
    `citation`."""
    year: int | float | str | None
    """What `year` gives, or None if the source has no `year`."""
    line: int
    """The 1-based line of the source's key."""
    _value: SourceValue | dict[str, SourceValue]
    """The source's one value, or the values under `values` by name."""

    @classmethod
    def from_fields(cls, name: str, fields: Mapping[Any, Any], line: int) -> Source:
        """Build a source from its mapping in the YAML.

        `fields` is the source's mapping as loaded, and `line` is the line of the source's
        key. The parse stage must have checked the mapping.
        """
        value: SourceValue | dict[str, SourceValue]
        if "values" in fields:
            named_fields = fields["values"]
            value = {}
            for value_name, value_fields in named_fields.items():
                value_line = reader.get_key_line(named_fields, value_name, line)
                value[str(value_name)] = SourceValue.from_fields(
                    name, value_fields, value_line
                )
        else:
            value = SourceValue.from_fields(name, fields, line)
        return cls(
            name=name,
            citation=fields.get("citation"),
            year=fields.get("year"),
            line=line,
            _value=value,
        )

    @property
    def value_names(self) -> list[str]:
        """The names of the source's named values. Empty for a source that has one value."""
        return list(self._value) if isinstance(self._value, dict) else []

    def get_value(self, value_name: str | None = None) -> SourceValue:
        """Return the named value, or the source's one value if no name is given.

        Raises
        ------
        RuntimeError
            If a name is given and the source has one value, or if no name is given and
            the source has named values. The parse stage reports both as problems.
        """
        if isinstance(self._value, dict):
            if value_name is None:
                raise RuntimeError(f"source '{self.name}' has named values; name one")
            return self._value[value_name]
        if value_name is not None:
            raise RuntimeError(f"source '{self.name}' has no named values")
        return self._value


@dataclasses.dataclass(frozen=True)
class ParameterReference:
    """What one parameter of a data need gives: a reference to a value of a source.

    The reference `nfcms_2021` names a source that has one value. The reference
    `nfcms_2021.mean` names the value `mean` of a source that has named values.
    """

    source_name: str
    """The name of the source: the reference up to its first dot."""
    value_name: str | None
    """The name of one value of the source: the reference after its first dot. None for a
    reference with no dot."""
    line: int
    """The 1-based line of the parameter under `parameters`."""

    @classmethod
    def from_text(cls, text: str, line: int) -> ParameterReference:
        """Build a reference from its text in the YAML, such as `nfcms_2021.mean`."""
        source_name, dot, value_name = text.partition(".")
        return cls(source_name, value_name if dot else None, line)

    def __str__(self) -> str:
        """The reference as written in the YAML."""
        if self.value_name is None:
            return self.source_name
        return f"{self.source_name}.{self.value_name}"
