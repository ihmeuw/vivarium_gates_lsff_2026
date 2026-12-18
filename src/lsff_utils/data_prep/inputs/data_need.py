"""Data needs: their kinds, and each form a data need takes.

A `DataNeedKind` gives the rules that a data need follows. A `DataNeed` is one data need
as written in the YAML. The resolve stage adds its parameters, ready for its compute
strategy.

The name of a kind can have the placeholders `{fortificant}` and `{vehicle}`, such as
`{fortificant}_baseline_coverage`. A `DataNeed` holds the fortificant and the vehicle
that fill the placeholders, and its name is the kind's name with them filled in, such as
`iron_baseline_coverage`.

A group holds related data needs that share one set of sources. In the YAML, a
group is a top-level key that holds `sources` and `data_needs`. A `DataNeedGroup` is one
group as written in the YAML. Each data need in a group has its own compute strategy
and parameters, and holds its `DataNeedGroup`. Its name is the group's name, a dot
and its key under `data_needs`, such as `consumption.share`.

A `DataNeedGroupKind` gives the rules that a group follows: its name and its scope. A
kind of data need in a group holds its `DataNeedGroupKind`.

Each data need resolves to one value. A data need takes several source values only when
its compute strategy takes several parameters. Related values, such as the mean and the
standard deviation of one survey, are separate data needs of one group.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from lsff_utils.data_prep.inputs import fields, reader
from lsff_utils.data_prep.inputs.fields import LOOKUP_SOURCES
from lsff_utils.data_prep.inputs.layout import Scope

if TYPE_CHECKING:
    import datetime
    from collections.abc import Mapping, Sequence
    from typing import Any, Callable

    from lsff_utils.data_prep.inputs.arms import Arm
    from lsff_utils.data_prep.strategies import Parameter


NAME_PLACEHOLDERS = ("fortificant", "vehicle")
"""The placeholders that the name of a kind can have, without braces."""


def fill_name(name: str, fortificant: str | None, vehicle: str | None) -> str:
    """Return a name with `{fortificant}` and `{vehicle}` filled in.

    `name` is the name of a kind or of a group kind, or a short name. A value is None
    if the name does not have that placeholder.
    """
    # `format` ignores a value that the name has no placeholder for, so None never fills
    # a name
    return name.format(fortificant=fortificant, vehicle=vehicle)


def _is_any_arm(arm: Arm) -> bool:
    """Every arm requires the data need."""
    return True


@dataclasses.dataclass(frozen=True, kw_only=True)
class DataNeedKind:
    """A kind of data need, before any arm fills in its name.

    Each data need in an inputs file is an example of one kind, and follows its rules.

    For example, `{fortificant}_baseline_coverage` is held in each arm file, has a value
    in `proportion` that does not vary by scenario, and every arm requires it. For
    an arm with folate and iron, it matches two keys: `folate_baseline_coverage` and
    `iron_baseline_coverage`.
    """

    short_name: str
    """The name without the group kind's name. For a kind in a group, it is the key under
    `data_needs`, such as `share`. For a kind that is not in a group, it is the whole
    name, such as `fortifiability` or `{fortificant}_baseline_coverage`."""
    unit: str
    """The unit of the data need's value, such as `g/day`."""
    varies_by_scenario: bool = False
    """Whether the value may vary by `scenario`. It may vary by any other dimension."""
    required: Callable[[Arm], bool] = _is_any_arm
    """Whether an arm requires this data need, such as only arms that fortify with iron."""
    group_kind: DataNeedGroupKind | None = None
    """The kind of the group that the data need is in. None for a kind that is not in a
    group."""
    _scope: Scope | None = None
    """The scope that the kind gives. None for a kind in a group, and for a kind that
    takes the `arm` scope."""

    def __post_init__(self) -> None:
        """Check the short name and the scope.

        Raises
        ------
        ValueError
            If the short name has a dot, or if a kind in a group gives a scope.
        """
        _check_no_dot(self.short_name, "data need kind")
        if self.group_kind is not None and self._scope is not None:
            raise ValueError(
                f"data need kind '{self.name}' gives a scope. A kind in a group has the "
                "scope of its group kind."
            )

    @property
    def scope(self) -> Scope:
        """Which file holds it: `arm` (`nigeria/wheat.yaml`), `location` or `global`. A kind
        in a group has the scope of its group kind."""
        if self.group_kind is not None:
            return self.group_kind.scope
        return Scope.ARM if self._scope is None else self._scope

    @property
    def name(self) -> str:
        """The name, such as `fortifiability`. For a kind in a group, it is the full
        name, such as `consumption.share`: the group kind's name, a dot and the short
        name."""
        if self.group_kind is None:
            return self.short_name
        return f"{self.group_kind.name}.{self.short_name}"

    @property
    def placeholders(self) -> frozenset[str]:
        """The placeholders in the name, without braces: `fortificant`, `vehicle`, both or
        neither. For a kind in a group, these include the placeholders of the group
        kind's name."""
        return frozenset(
            placeholder
            for placeholder in NAME_PLACEHOLDERS
            if f"{{{placeholder}}}" in self.name
        )


@dataclasses.dataclass(frozen=True, kw_only=True)
class DataNeedGroupKind:
    """A kind of group, before any arm fills in its name.

    Each group in an inputs file is an example of one group kind. For example,
    `consumption` is held in each arm file.
    """

    name: str
    """The name, such as `consumption` or `{fortificant}_intervention`."""
    scope: Scope = Scope.ARM
    """Which file holds the group: `arm` (`nigeria/wheat.yaml`), `location` or `global`."""

    def __post_init__(self) -> None:
        """Check the name.

        Raises
        ------
        ValueError
            If the name has a dot.
        """
        _check_no_dot(self.name, "data need group kind")


def _check_no_dot(name: str, owner: str) -> None:
    """Raise ValueError if a name has a dot. `owner` says what the name is of."""
    # A dot separates a group name from a short name, so no name can have one
    if "." in name:
        raise ValueError(
            f"{owner} '{name}' has a dot. A name cannot have a dot, because a dot "
            "separates a group name from a short name."
        )


def check_kinds(kinds: Sequence[DataNeedKind]) -> None:
    """Check that the data need kinds fit together.

    A top-level key of an inputs file is the name of one data need or of one group, and
    one file holds a group.

    Raises
    ------
    ValueError
        If two kinds have the same name, if two group kinds that are not equal have the
        same name, or if a kind that is not in a group has the name of a group kind.
    """
    names: set[str] = set()
    group_kind_by_name: dict[str, DataNeedGroupKind] = {}
    for need_kind in kinds:
        if need_kind.name in names:
            raise ValueError(f"more than one data need kind is named '{need_kind.name}'")
        names.add(need_kind.name)
        group_kind = need_kind.group_kind
        if group_kind is None:
            continue
        if group_kind.name not in group_kind_by_name:
            group_kind_by_name[group_kind.name] = group_kind
        elif group_kind != group_kind_by_name[group_kind.name]:
            raise ValueError(
                f"two data need group kinds are named '{group_kind.name}': "
                f"{group_kind_by_name[group_kind.name]} and {group_kind}"
            )
    for need_kind in kinds:
        if need_kind.group_kind is None and need_kind.name in group_kind_by_name:
            raise ValueError(
                f"'{need_kind.name}' is both a data need kind that is not in a group and "
                "a data need group kind"
            )


def _is_nigeria_arm(arm: Arm) -> bool:
    """Only Nigeria arms require the data need."""
    return arm.location == "nigeria"


def _is_iron_arm(arm: Arm) -> bool:
    """Only arms that fortify with iron require the data need."""
    return "iron" in arm.fortificants


_CONSUMPTION = DataNeedGroupKind(name="consumption")
_U5_CONSUMPTION = DataNeedGroupKind(name="u5_consumption")

DATA_NEED_KINDS: list[DataNeedKind] = [
    DataNeedKind(short_name="share", group_kind=_CONSUMPTION, unit="proportion"),
    DataNeedKind(short_name="mean", group_kind=_CONSUMPTION, unit="g/day"),
    DataNeedKind(short_name="sd", group_kind=_CONSUMPTION, unit="g/day"),
    DataNeedKind(
        short_name="mean",
        group_kind=_U5_CONSUMPTION,
        unit="g/day",
        required=_is_nigeria_arm,
    ),
    DataNeedKind(
        short_name="sd",
        group_kind=_U5_CONSUMPTION,
        unit="g/day",
        required=_is_nigeria_arm,
    ),
    DataNeedKind(short_name="fortifiability", unit="proportion"),
    DataNeedKind(short_name="{fortificant}_baseline_coverage", unit="proportion"),
    DataNeedKind(short_name="{fortificant}_baseline_effectiveness", unit="proportion"),
    DataNeedKind(short_name="{fortificant}_baseline_concentration", unit="mcg/g"),
    DataNeedKind(
        short_name="{fortificant}_intervention_coverage",
        unit="proportion",
        varies_by_scenario=True,
    ),
    DataNeedKind(
        short_name="{fortificant}_intervention_effectiveness",
        unit="proportion",
        varies_by_scenario=True,
    ),
    DataNeedKind(
        short_name="{fortificant}_intervention_concentration",
        unit="mcg/g",
        varies_by_scenario=True,
    ),
    DataNeedKind(
        short_name="{vehicle}_hb_effect",
        _scope=Scope.GLOBAL,
        unit="g/L",
        required=_is_iron_arm,
    ),
    DataNeedKind(
        short_name="bw_effect",
        _scope=Scope.GLOBAL,
        unit="g/(mg/person-day)",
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


@dataclasses.dataclass(frozen=True)
class DataNeedGroup:
    """One group: the sources that its data needs share, and their default decision.

    The parse stage builds it from a group in the YAML that it has checked. Each data
    need of the group holds it.
    """

    name: str
    """The group's name, such as `consumption`."""
    reason: str | None
    """What `reason` gives, or None if the group does not give it. It is the `reason` of
    each data need of the group that does not give its own."""
    decider: str | None
    """What `decider` gives, or None if the group does not give it."""
    date_of_decision: datetime.date | str | None
    """What `date_of_decision` gives, or None if the group does not give it."""
    sources: dict[str, Source]
    """The group's sources, by name. The parameters of its data needs reference them."""
    path: str
    """The file, relative to the inputs directory."""
    line: int
    """The 1-based line of the group's key."""

    @classmethod
    def from_fields(
        cls,
        name: str,
        fields: Mapping[Any, Any],
        sources: dict[str, Source],
        path: str,
        line: int,
    ) -> DataNeedGroup:
        """Build a group from its mapping in the YAML and its sources.

        `fields` is the group's mapping as loaded, and `line` is the line of the group's
        key. The parse stage must have checked the mapping.
        """
        return cls(
            name=name,
            reason=fields.get("reason"),
            decider=fields.get("decider"),
            date_of_decision=fields.get("date_of_decision"),
            sources=sources,
            path=path,
            line=line,
        )


@dataclasses.dataclass
class DataNeed:
    """One data need: the decision behind it, its compute strategy and its sources.

    The parse stage builds it from a data need in the YAML that it has checked. The
    resolve stage then sets its parameters, and nothing else changes it.

    A data need in a group holds its group. It reads its sources from the group, and
    each of `reason`, `decider` and `date_of_decision` that it does not give itself.
    """

    kind: DataNeedKind
    """The kind of data need this is an example of."""
    fortificant: str | None
    """The fortificant that fills `{fortificant}` in the kind's name, such as `iron`. None
    if the kind's name does not have that placeholder."""
    vehicle: str | None
    """The vehicle that fills `{vehicle}` in the kind's name, such as `wheat`. None if the
    kind's name does not have that placeholder."""
    _reason: str | None
    """What `reason` of the data need itself gives, or None if its group gives it."""
    _decider: str | None
    """What `decider` of the data need itself gives, or None if its group gives it."""
    _date_of_decision: datetime.date | str | None
    """What `date_of_decision` of the data need itself gives, or None if its group gives
    it."""
    compute_strategy: str
    """What `compute_strategy` gives: the name of the compute strategy."""
    parameter_references: dict[str, ParameterReference]
    """What `parameters` gives: the reference of each parameter, by parameter name."""
    _sources: dict[str, Source] | None
    """What `sources` of the data need itself gives, by name. None for a data need in a
    group, which has no `sources`."""
    path: str
    """The file, relative to the inputs directory."""
    line: int
    """The 1-based line of the data need's key."""
    group: DataNeedGroup | None = None
    """The data need's group, or None for a data need that is not in a group."""
    _parameters: dict[str, Parameter] | None = dataclasses.field(
        default=None, init=False, repr=False, compare=False
    )
    """The resolved parameters, or None before the resolve stage sets them."""

    def __post_init__(self) -> None:
        """Check the fortificant and the vehicle, the decision fields and the sources.

        Raises
        ------
        ValueError
            If the fortificant or the vehicle does not fit the kind: the kind's name has
            the placeholder and the value is None, or the name lacks the placeholder and
            the value is given.
        ValueError
            If neither the data need nor its group gives a decision field or the sources.
            The parse stage checks for this first and reports it as a problem, so it never
            builds such a data need.
        """
        placeholders = self.kind.placeholders
        for placeholder in NAME_PLACEHOLDERS:
            value = getattr(self, placeholder)
            if placeholder in placeholders and value is None:
                raise ValueError(
                    f"data need of the kind '{self.kind.name}' in {self.path} has no "
                    f"{placeholder}. The name of the kind has '{{{placeholder}}}', so the "
                    f"data need must give a {placeholder}."
                )
            if placeholder not in placeholders and value is not None:
                raise ValueError(
                    f"data need of the kind '{self.kind.name}' in {self.path} has the "
                    f"{placeholder} '{value}'. The name of the kind does not have "
                    f"'{{{placeholder}}}', so the data need cannot give a {placeholder}."
                )
        missing = [
            field
            for field in fields.DECISION_FIELDS
            if self._get_decision_field(field) is None
        ]
        if self.group is None and self._sources is None:
            missing.append("sources")
        if missing:
            raise ValueError(
                f"data need '{self.name}' in {self.path} has no {missing}. The data need or "
                "its group must give each of them."
            )

    @classmethod
    def from_fields(
        cls,
        kind: DataNeedKind,
        fields: Mapping[Any, Any],
        sources: dict[str, Source] | None,
        path: str,
        line: int,
        group: DataNeedGroup | None = None,
        fortificant: str | None = None,
        vehicle: str | None = None,
    ) -> DataNeed:
        """Build a data need from its mapping in the YAML, and its sources or its group.

        `fields` is the data need's mapping as loaded, and `line` is the line of the data
        need's key. The parse stage must have checked the mapping.

        For a data need that is not in a group, `sources` is its sources and `group` is
        None. For a data need in a group, `sources` is None and `group` is its group.

        `fortificant` and `vehicle` fill the placeholders in the kind's name. Each is None
        if the name does not have that placeholder.

        Raises
        ------
        ValueError
            If the fortificant or the vehicle does not fit the kind, or if neither the
            data need nor its group gives `reason`, `decider`, `date_of_decision` or the
            sources.
        """
        parameters = fields["parameters"]
        parameters_line = reader.get_key_line(fields, "parameters", line)
        return cls(
            kind=kind,
            fortificant=fortificant,
            vehicle=vehicle,
            _reason=fields.get("reason"),
            _decider=fields.get("decider"),
            _date_of_decision=fields.get("date_of_decision"),
            compute_strategy=fields["compute_strategy"],
            parameter_references={
                str(parameter): ParameterReference.from_text(
                    str(text), reader.get_key_line(parameters, parameter, parameters_line)
                )
                for parameter, text in parameters.items()
            },
            _sources=sources,
            path=path,
            line=line,
            group=group,
        )

    @property
    def name(self) -> str:
        """The data need's name: the kind's name with the fortificant and the vehicle
        filled in, such as `fortifiability` or `iron_baseline_coverage`. For a data need
        in a group, it is the full name, such as `consumption.share`. It equals the key
        that the parse stage returns the data need under."""
        # `__post_init__` has checked that each placeholder of the name has a value
        return fill_name(self.kind.name, self.fortificant, self.vehicle)

    @property
    def reason(self) -> str:
        """Why these sources and this compute strategy were chosen.

        This is the `reason` of the data need itself, or the one of its group.
        """
        return self._get_decision_field("reason")

    @property
    def decider(self) -> str:
        """Who made the decision: the `decider` of the data need itself, or the one of its
        group."""
        return self._get_decision_field("decider")

    @property
    def date_of_decision(self) -> datetime.date | str:
        """When the decision was made: the `date_of_decision` of the data need itself, or
        the one of its group."""
        return self._get_decision_field("date_of_decision")

    def _get_decision_field(self, field: str) -> Any:
        """Return `reason`, `decider` or `date_of_decision`: the data need's own value, or
        the one of its group."""
        own_value = getattr(self, f"_{field}")
        if own_value is not None or self.group is None:
            return own_value
        return getattr(self.group, field)

    @property
    def sources(self) -> dict[str, Source]:
        """The sources that the data need's parameters can reference, by name.

        These are the sources of the data need itself, or the ones of its group.
        """
        if self.group is not None:
            return self.group.sources
        # `__post_init__` has checked that a data need with no group has sources
        assert self._sources is not None
        return self._sources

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
