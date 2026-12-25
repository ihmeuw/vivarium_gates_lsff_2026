"""The compute strategies the sample inputs use."""

from lsff_utils.data_prep.compute.strategies import compute_strategy


def identity(**values: float) -> dict[str, float]:
    """Return each parameter unchanged."""
    return dict(values)


@compute_strategy(units={"share": "proportion"})
def consumer_share(share: float) -> float:
    """Return the share of women who consume the vehicle, as a proportion.

    The sample inputs give the share in `%`. The unit of the parameter makes `call`
    convert it. `identity` does not convert units.
    """
    return share


@compute_strategy(units={"share": "proportion", "mean": "g/day", "survey_sd": "g/day"})
def consumer_sd(share: float, mean: float, survey_sd: float) -> float:
    """Give consumers the survey CV, then return the SD over all women."""
    cv = survey_sd / mean
    consumer_mean = mean / share
    return (
        share * (cv * consumer_mean) ** 2 + share * (1 - share) * consumer_mean**2
    ) ** 0.5


@compute_strategy(units={"mean": "g/day", "sd": "g/day"})
def u5_sd(mean: float, sd: float) -> float:
    """Return the SD for each entry of the mean.

    The sample inputs give one SD for each sex, and one mean for each sex and age group.
    """
    return sd
