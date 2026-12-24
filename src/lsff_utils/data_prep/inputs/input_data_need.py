"""Data needs that are written in the YAML: their kinds, groups and sources.

A `DataNeedKind` gives the rules that a data need in the YAML follows. An `InputDataNeed` is
one data need as written in the YAML. The resolve stage adds its parameters, and then its
compute strategy gives its table.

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

from lsff_utils.data_prep import data_need, strategies
from lsff_utils.data_prep.data_need import DataNeed
from lsff_utils.data_prep.inputs import reader
from lsff_utils.data_prep.inputs.fields import (
    LOOKUP_FILTER_DEFAULTS,
    LOOKUP_SOURCES,
    MICRODATA_KEY,
)
from lsff_utils.data_prep.layout import Scope
from lsff_utils.data_prep.strategies import ComputeStrategyError

if TYPE_CHECKING:
    import datetime
    from collections.abc import Mapping, Sequence
    from typing import Any, Callable

    from lsff_utils.data_prep.arms import Arm
    from lsff_utils.data_prep.strategies import Parameter, Strategy


def _is_any_arm(arm: Arm) -> bool:
    """Every arm requires the data need."""
    return True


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
        data_need.check_no_dot(self.name, "data need group kind")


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
        data_need.check_no_dot(self.short_name, "data need kind")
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

    def get_names_for_arm(self, arm: Arm) -> list[tuple[str | None, str]]:
        """Return the filled-in names that this kind gives for one arm.

        Each name is a pair: the name of the group, and the name without the group name.
        For example, `("consumption", "share")` and `(None, "iron_baseline_coverage")`. A
        placeholder in the name of the group kind and the same placeholder in the name of
        this kind get the same value.
        """
        group_kind = self.group_kind
        # A kind with no `{fortificant}` gives one name for the arm. `format` ignores the
        # fortificant for such a kind, so any one value works
        fortificants = arm.fortificants if "{fortificant}" in self.name else ("",)
        names = []
        for fortificant in fortificants:
            values = {"fortificant": fortificant, "vehicle": arm.vehicle}
            group_name = None if group_kind is None else group_kind.name.format(**values)
            names.append((group_name, self.short_name.format(**values)))
        return names


def check_kinds(kinds: Sequence[DataNeedKind]) -> None:
    """Check that the data need kinds fit together.

    A top-level key of an inputs file is the name of one data need or of one group, and
    one file holds a group. The key `microdata` is reserved: a location file holds the
    settings of its surveys there.

    Raises
    ------
    ValueError
        If two kinds have the same name, if two group kinds that are not equal have the
        same name, if a kind that is not in a group has the name of a group kind, or if a
        kind that is not in a group or a group kind is named `microdata`.
    """
    names: set[str] = set()
    group_kind_by_name: dict[str, DataNeedGroupKind] = {}
    for need_kind in kinds:
        if need_kind.name in names:
            raise ValueError(f"more than one data need kind is named '{need_kind.name}'")
        names.add(need_kind.name)
        group_kind = need_kind.group_kind
        top_level_name = need_kind.name if group_kind is None else group_kind.name
        if top_level_name == MICRODATA_KEY:
            raise ValueError(
                f"'{MICRODATA_KEY}' is reserved for the survey settings of a location file, "
                "so no data need kind or data need group kind can have this name"
            )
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


def _is_india_rice_arm(arm: Arm) -> bool:
    """Only the India rice arm requires the data need."""
    return (arm.location, arm.vehicle) == ("india", "rice")


def _is_folate_arm(arm: Arm) -> bool:
    """Only arms that fortify with folate require the data need."""
    return "folate" in arm.fortificants


def _is_ethiopia_arm(arm: Arm) -> bool:
    """Only Ethiopia arms require the data need."""
    return arm.location == "ethiopia"


_CONSUMPTION = DataNeedGroupKind(name="consumption")
_U5_CONSUMPTION = DataNeedGroupKind(name="u5_consumption")
_PARTIAL_COVERAGE_AMOUNT = DataNeedGroupKind(name="partial_coverage_amount")
_HEMOGLOBIN_PREGNANT = DataNeedGroupKind(name="hemoglobin_pregnant", scope=Scope.LOCATION)
_HEMOGLOBIN_NOT_PREGNANT = DataNeedGroupKind(
    name="hemoglobin_not_pregnant", scope=Scope.LOCATION
)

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
    DataNeedKind(
        short_name="mean",
        group_kind=_PARTIAL_COVERAGE_AMOUNT,
        unit="proportion",
        required=_is_india_rice_arm,
    ),
    DataNeedKind(
        short_name="sd",
        group_kind=_PARTIAL_COVERAGE_AMOUNT,
        unit="proportion",
        required=_is_india_rice_arm,
    ),
    DataNeedKind(short_name="fortifiability", unit="proportion"),
    DataNeedKind(short_name="{fortificant}_baseline_coverage", unit="proportion"),
    DataNeedKind(
        short_name="{fortificant}_baseline_full_coverage",
        unit="proportion",
        required=_is_india_rice_arm,
    ),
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
    DataNeedKind(
        short_name="wealth_quintile_probabilities_pregnant",
        _scope=Scope.LOCATION,
        unit="proportion",
    ),
    DataNeedKind(
        short_name="wealth_quintile_probabilities_not_pregnant",
        _scope=Scope.LOCATION,
        unit="proportion",
    ),
    DataNeedKind(short_name="mean", group_kind=_HEMOGLOBIN_PREGNANT, unit="g/L"),
    DataNeedKind(short_name="sd", group_kind=_HEMOGLOBIN_PREGNANT, unit="g/L"),
    DataNeedKind(short_name="mean", group_kind=_HEMOGLOBIN_NOT_PREGNANT, unit="g/L"),
    DataNeedKind(short_name="sd", group_kind=_HEMOGLOBIN_NOT_PREGNANT, unit="g/L"),
    DataNeedKind(
        short_name="maternal_disorders_incidence_disparities",
        _scope=Scope.LOCATION,
        unit="proportion",
        required=_is_iron_arm,
    ),
    DataNeedKind(short_name="birth_weight_disparities", _scope=Scope.LOCATION, unit="g"),
    # The dietary folate equivalents (DFE) in 1 mcg of folic acid
    DataNeedKind(
        short_name="folic_acid_to_dfe",
        _scope=Scope.GLOBAL,
        unit="mcg DFE/mcg",
        required=_is_folate_arm,
    ),
    # Only the Ethiopia intake is used in more than one notebook. The NTD notebook holds the
    # intake of the other locations.
    DataNeedKind(
        short_name="folate_intake",
        _scope=Scope.LOCATION,
        unit="mcg/day",
        required=_is_ethiopia_arm,
    ),
]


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


class InputDataNeed(DataNeed):
    """A data need from the YAML: its decision, its compute strategy and its sources.

    The parse stage builds it from a data need in the YAML that it has checked. The
    resolve stage then sets its parameters, and `compute` sets its table. Nothing else
    changes it.

    A data need in a group holds its group. It takes its sources from the group, and
    each of `reason`, `decider` and `date_of_decision` that it does not give itself.

    Attributes
    ----------
    name
        The data need's name, such as `fortifiability`. For a data need in a group, it
        is the full name, such as `consumption.share`.
    kind
        The kind of data need this is an example of.
    reason
        Why these sources and this compute strategy were chosen.
    decider
        Who made the decision.
    date_of_decision
        When the decision was made.
    compute_strategy
        The compute strategy that `compute_strategy` names. It gives the table.
    parameter_references
        What `parameters` gives: the reference of each parameter, by parameter name.
    sources
        The sources that the data need's parameters can reference, by name.
    path
        The file, relative to the inputs directory.
    line
        The 1-based line of the data need's key.
    group
        The data need's group, or None for a data need that is not in a group.
    """

    def __init__(
        self,
        name: str,
        kind: DataNeedKind,
        compute_strategy: Strategy,
        parameter_references: dict[str, ParameterReference],
        path: str,
        line: int,
        reason: str | None = None,
        decider: str | None = None,
        date_of_decision: datetime.date | str | None = None,
        sources: dict[str, Source] | None = None,
        group: DataNeedGroup | None = None,
    ) -> None:
        """Make a data need from what it gives itself and from its group.

        `reason`, `decider` and `date_of_decision` are what the data need itself gives.
        Each is None if the data need does not give it. `sources` is the sources of a
        data need that is not in a group, and None for a data need in a group.

        Raises
        ------
        ValueError
            If neither the data need nor its group gives `reason`, `decider`,
            `date_of_decision` or the sources. The parse stage checks for this first
            and reports it as a problem, so it never builds such a data need.
        """
        # A group is frozen, so a value taken from it stays the value of the group
        if group is not None:
            if reason is None:
                reason = group.reason
            if decider is None:
                decider = group.decider
            if date_of_decision is None:
                date_of_decision = group.date_of_decision
            sources = group.sources
        if reason is None or decider is None or date_of_decision is None or sources is None:
            values = {
                "reason": reason,
                "decider": decider,
                "date_of_decision": date_of_decision,
                "sources": sources,
            }
            missing = [field for field, value in values.items() if value is None]
            raise ValueError(
                f"data need '{name}' in {path} has no {missing}. The data need or its "
                "group must give each of them."
            )
        super().__init__(name, path)
        self.kind = kind
        self.reason = reason
        self.decider = decider
        self.date_of_decision = date_of_decision
        self.compute_strategy = compute_strategy
        self.parameter_references = parameter_references
        self.sources = sources
        self.line = line
        self.group = group
        # The resolved parameters, or None before the resolve stage sets them
        self._parameters: dict[str, Parameter] | None = None

    def __repr__(self) -> str:
        return f"InputDataNeed(name={self.name!r}, path={self.path!r}, line={self.line})"

    @classmethod
    def from_fields(
        cls,
        name: str,
        kind: DataNeedKind,
        fields: Mapping[Any, Any],
        compute_strategy: Strategy,
        sources: dict[str, Source] | None,
        path: str,
        line: int,
        group: DataNeedGroup | None = None,
    ) -> InputDataNeed:
        """Build a data need from its mapping in the YAML, and its sources or its group.

        `fields` is the data need's mapping as loaded, and `line` is the line of the data
        need's key. The parse stage must have checked the mapping. `compute_strategy` is the
        compute strategy that the mapping names.

        For a data need that is not in a group, `sources` is its sources and `group` is
        None. For a data need in a group, `name` is the full name, such as
        `consumption.share`, `sources` is None and `group` is its group.

        Raises
        ------
        ValueError
            If neither the data need nor its group gives `reason`, `decider`,
            `date_of_decision` or the sources.
        """
        parameters = fields["parameters"]
        parameters_line = reader.get_key_line(fields, "parameters", line)
        return cls(
            name=name,
            kind=kind,
            compute_strategy=compute_strategy,
            parameter_references={
                str(parameter): ParameterReference.from_text(
                    str(text), reader.get_key_line(parameters, parameter, parameters_line)
                )
                for parameter, text in parameters.items()
            },
            path=path,
            line=line,
            reason=fields.get("reason"),
            decider=fields.get("decider"),
            date_of_decision=fields.get("date_of_decision"),
            sources=sources,
            group=group,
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

    def compute(self) -> None:
        """Run the compute strategy on the parameters, and set the table from its result.

        Raises
        ------
        ComputeStrategyError
            If the compute strategy fails, or gives anything but one value named `value`.
            The message names the data need and its inputs file.
        RuntimeError
            If the resolve stage has not set the parameters yet.
        """
        where = f"data need '{self.name}' in {self.path}"
        parameters = self.parameters
        try:
            table = self.compute_strategy.call(parameters)
        # A strategy's own arithmetic can also fail, such as a division by a share of 0
        except (ValueError, ArithmeticError) as error:
            raise ComputeStrategyError(f"{where}: {error}") from error
        value_names = list(table[strategies.VALUE_NAME].unique())
        if value_names != [strategies.VALUE]:
            raise ComputeStrategyError(
                f"{where}: compute strategy '{self.compute_strategy.name}' gives values {value_names}. "
                f"It must give one value named '{strategies.VALUE}'."
            )
        table = table.drop(columns=strategies.VALUE_NAME)
        dimensions = [column for column in table.columns if column != strategies.VALUE]
        # A strategy that takes whole mappings can return its rows in any order
        if dimensions:
            table = table.sort_values(dimensions, ignore_index=True)
        self._table = table

    def get_source_value(self, reference: ParameterReference) -> SourceValue:
        """Return the value of a source that a parameter's reference points to.

        The parse stage has checked that the reference fits the source.
        """
        return self.sources[reference.source_name].get_value(reference.value_name)
