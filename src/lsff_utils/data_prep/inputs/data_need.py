"""Data needs: their kinds, and each form a data need takes.

A `DataNeedKind` gives the rules that a data need follows. A `DataNeed` is one data need
as written in the YAML. The resolve stage adds its parameters, ready for its compute
strategy.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from lsff_utils.data_prep.inputs import reader
from lsff_utils.data_prep.inputs.fields import LOOKUP_SOURCES
from lsff_utils.data_prep.inputs.layout import Scope

if TYPE_CHECKING:
    import datetime
    from collections.abc import Mapping
    from typing import Any, Callable

    from lsff_utils.data_prep.inputs.arms import Arm
    from lsff_utils.data_prep.strategies import Parameter


def _is_any_arm(arm: Arm) -> bool:
    """Every arm requires the data need."""
    return True


@dataclasses.dataclass(frozen=True, kw_only=True)
class DataNeedKind:
    """A kind of data need, before any arm fills in its name.

    Each data need in an inputs file is an example of one kind, and follows its rules.

    For example, `{fortificant}_baseline_coverage` is held in each arm file, has one
    `value` in `proportion` that does not vary by scenario, and every arm requires it. For
    an arm with folate and iron, it matches two keys: `folate_baseline_coverage` and
    `iron_baseline_coverage`.
    """

    name: str
    """The name, such as `consumption` or `{fortificant}_baseline_coverage`."""
    scope: Scope = Scope.ARM
    """Which file holds it: `arm` (`nigeria/wheat.yaml`), `location` or `global`."""
    units: dict[str, str]
    """The unit of each value by value name, such as `{"mean": "g/day", "sd": "g/day"}`."""
    varies_by_scenario: bool = False
    """Whether the values may vary by `scenario`. They may vary by any other dimension."""
    required: Callable[[Arm], bool] = _is_any_arm
    """Whether an arm requires this data need, such as only arms that fortify with iron."""

    @property
    def value_names(self) -> list[str]:
        """The names of the data need's values, such as `["mean", "sd"]`."""
        return list(self.units)


def _is_nigeria_arm(arm: Arm) -> bool:
    """Only Nigeria arms require the data need."""
    return arm.location == "nigeria"


def _is_iron_arm(arm: Arm) -> bool:
    """Only arms that fortify with iron require the data need."""
    return "iron" in arm.fortificants


DATA_NEED_KINDS: list[DataNeedKind] = [
    DataNeedKind(
        name="consumption",
        units={"share": "proportion", "mean": "g/day", "sd": "g/day"},
    ),
    DataNeedKind(
        name="u5_consumption",
        units={"mean": "g/day", "sd": "g/day"},
        required=_is_nigeria_arm,
    ),
    DataNeedKind(name="fortifiability", units={"value": "proportion"}),
    DataNeedKind(name="{fortificant}_baseline_coverage", units={"value": "proportion"}),
    DataNeedKind(name="{fortificant}_baseline_effectiveness", units={"value": "proportion"}),
    DataNeedKind(name="{fortificant}_baseline_concentration", units={"value": "mcg/g"}),
    DataNeedKind(
        name="{fortificant}_intervention_coverage",
        units={"value": "proportion"},
        varies_by_scenario=True,
    ),
    DataNeedKind(
        name="{fortificant}_intervention_effectiveness",
        units={"value": "proportion"},
        varies_by_scenario=True,
    ),
    DataNeedKind(
        name="{fortificant}_intervention_concentration",
        units={"value": "mcg/g"},
        varies_by_scenario=True,
    ),
    DataNeedKind(
        name="{vehicle}_hb_effect",
        scope=Scope.GLOBAL,
        units={"value": "g/L"},
        required=_is_iron_arm,
    ),
    DataNeedKind(
        name="bw_effect",
        scope=Scope.GLOBAL,
        units={"value": "g/(mg/person-day)"},
        required=_is_iron_arm,
    ),
]


@dataclasses.dataclass(frozen=True)
class SourceValue:
    """One value of a source: a number, a file that holds a table, or a lookup, and its unit.

    The parse stage builds it from fields that it has checked.
    """

    value: float | None
    """What `value` gives: one number. None if the value comes from a file."""
    file: str | None
    """What `file` gives: the path of a CSV, relative to the data directory. None if the
    value is a number."""
    unit: str
    """What `units` gives: the unit of the value."""
    line: int
    """The 1-based line of the source's key or, for a named value, of the value's key."""

    @classmethod
    def from_fields(cls, fields: Mapping[Any, Any], line: int) -> SourceValue:
        """Build one value of a source from fields that give `value` or `file`.

        `fields` is the mapping of a source or of a named value, as loaded. The parse
        stage must have checked it.
        """
        return cls(
            value=fields.get("value"),
            file=fields.get("file"),
            unit=fields["units"],
            line=line,
        )


@dataclasses.dataclass(frozen=True)
class GatesSourceValue(SourceValue):
    """One value of a `gates_foundation` source, looked up in the GF snapshot by its filters.

    It gives no `value` or `file`: both are None.
    """

    metric: str
    """What `metric` gives: the GF metric to select, such as `compliance`."""
    year: int | float | str | None
    """What `year` gives: the year to select, such as 2035. None selects `current`."""
    wealth_quintile: int | float | str | None
    """What `wealth_quintile` gives: the wealth quintile to select, such as `total`. None
    selects quintiles 1 to 5."""

    @property
    def filters(self) -> dict[str, Any]:
        """The value of each snapshot column that the lookup selects rows by, leaving out
        the filters that are not given."""
        given = {
            "metric": self.metric,
            "year": self.year,
            "wealth_quintile": self.wealth_quintile,
        }
        return {column: value for column, value in given.items() if value is not None}

    @classmethod
    def from_fields(cls, fields: Mapping[Any, Any], line: int) -> GatesSourceValue:
        """Build one value of a `gates_foundation` source from its filters and units.

        `fields` is the mapping of a named value, as loaded. The parse stage must have
        checked it.
        """
        return cls(
            value=None,
            file=None,
            unit=fields["units"],
            line=line,
            metric=fields["metric"],
            year=fields.get("year"),
            wealth_quintile=fields.get("wealth_quintile"),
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
            value_class = GatesSourceValue if name in LOOKUP_SOURCES else SourceValue
            value = {}
            for value_name, value_fields in named_fields.items():
                value_line = reader.get_key_line(named_fields, value_name, line)
                value[str(value_name)] = value_class.from_fields(value_fields, value_line)
        else:
            value = SourceValue.from_fields(fields, line)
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


@dataclasses.dataclass
class DataNeed:
    """One data need: the decision behind it, its compute strategy and its sources.

    The parse stage builds it from a data need in the YAML that it has checked. The
    resolve stage then sets its parameters, and nothing else changes it.
    """

    name: str
    """The data need's top-level key, such as `consumption`."""
    kind: DataNeedKind
    """The kind of data need this is an example of."""
    reason: str
    """What `reason` gives: why these sources and this compute strategy were chosen."""
    decider: str
    """What `decider` gives: who made the decision."""
    date_of_decision: datetime.date | str
    """What `date_of_decision` gives."""
    compute_strategy: str
    """What `compute_strategy` gives: the name of the compute strategy."""
    parameter_references: dict[str, ParameterReference]
    """What `parameters` gives: the reference of each parameter, by parameter name."""
    sources: dict[str, Source]
    """The data need's sources, by name."""
    path: str
    """The file, relative to the inputs directory."""
    line: int
    """The 1-based line of the data need's key."""
    _parameters: dict[str, Parameter] | None = dataclasses.field(
        default=None, init=False, repr=False, compare=False
    )
    """The resolved parameters, or None before the resolve stage sets them."""

    @classmethod
    def from_fields(
        cls,
        name: str,
        kind: DataNeedKind,
        fields: Mapping[Any, Any],
        sources: dict[str, Source],
        path: str,
        line: int,
    ) -> DataNeed:
        """Build a data need from its mapping in the YAML and its sources.

        `fields` is the data need's mapping as loaded, and `line` is the line of the data
        need's key. The parse stage must have checked the mapping.
        """
        parameters = fields["parameters"]
        parameters_line = reader.get_key_line(fields, "parameters", line)
        return cls(
            name=name,
            kind=kind,
            reason=fields["reason"],
            decider=fields["decider"],
            date_of_decision=fields["date_of_decision"],
            compute_strategy=fields["compute_strategy"],
            parameter_references={
                str(parameter): ParameterReference.from_text(
                    str(text), reader.get_key_line(parameters, parameter, parameters_line)
                )
                for parameter, text in parameters.items()
            },
            sources=sources,
            path=path,
            line=line,
        )

    @property
    def parameters(self) -> dict[str, Parameter]:
        """Each parameter's broadcast table, and its unit from the YAML. `call` converts them.

        Raises
        ------
        RuntimeError
            If the resolve stage has not set the parameters yet.
        """
        if self._parameters is None:
            raise RuntimeError(f"data need '{self.name}' in {self.path} is not resolved yet")
        return self._parameters

    @parameters.setter
    def parameters(self, parameters: dict[str, Parameter]) -> None:
        """Set the resolved parameters. Only the resolve stage does this."""
        self._parameters = parameters

    def get_source_value(self, reference: ParameterReference) -> SourceValue:
        """Return the value of a source that a parameter's reference points to.

        The parse stage has checked that the reference fits the source.
        """
        return self.sources[reference.source_name].get_value(reference.value_name)
