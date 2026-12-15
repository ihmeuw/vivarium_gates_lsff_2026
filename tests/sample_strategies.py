"""The compute strategies the sample inputs use."""

from lsff_utils.data_prep.strategies import compute_strategy


def identity(**values: float) -> dict[str, float]:
    """Return each parameter unchanged."""
    return dict(values)


@compute_strategy(units={"share": "proportion", "mean": "g/day", "survey_sd": "g/day"})
def consumer_cv(share: float, mean: float, survey_sd: float) -> dict[str, float]:
    """Give consumers the survey CV, then return share, mean and the SD over all women."""
    cv = survey_sd / mean
    consumer_mean = mean / share
    sd = (share * (cv * consumer_mean) ** 2 + share * (1 - share) * consumer_mean**2) ** 0.5
    return {"share": share, "mean": mean, "sd": sd}
