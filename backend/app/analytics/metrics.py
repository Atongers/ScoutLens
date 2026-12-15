"""Role-specific metric definitions mapped to NormalizedPlayerSeason fields."""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.player import PositionGroup


@dataclass(frozen=True)
class MetricDefinition:
    """Metadata describing a football performance metric and its normalization rule."""

    key: str
    label: str
    short_label: str
    category: str
    unit: str
    is_rate: bool = False
    lower_is_better: bool = False
    in_wheel: bool = True


_GOALS = MetricDefinition(
    key="goals_total",
    label="Goals",
    short_label="Goals\n/90",
    category="Attacking",
    unit="/90",
)
_ASSISTS = MetricDefinition(
    key="assists",
    label="Assists",
    short_label="Assists\n/90",
    category="Creation",
    unit="/90",
)
_SHOTS_TOTAL = MetricDefinition(
    key="shots_total",
    label="Shots",
    short_label="Shots\n/90",
    category="Attacking",
    unit="/90",
)
_SHOTS_ON = MetricDefinition(
    key="shots_on",
    label="Shots on Target",
    short_label="Shots On\n/90",
    category="Attacking",
    unit="/90",
)
_PASSES_KEY = MetricDefinition(
    key="passes_key",
    label="Key Passes",
    short_label="Key Pass\n/90",
    category="Creation",
    unit="/90",
)
_PASSES_TOTAL = MetricDefinition(
    key="passes_total",
    label="Passes",
    short_label="Passes\n/90",
    category="Passing",
    unit="/90",
)
_PASSES_ACCURACY = MetricDefinition(
    key="passes_accuracy",
    label="Pass Accuracy",
    short_label="Pass\nAcc %",
    category="Passing",
    unit="%",
    is_rate=True,
)
_DRIBBLES_SUCCESS = MetricDefinition(
    key="dribbles_success",
    label="Successful Dribbles",
    short_label="Dribbles\n/90",
    category="Progression",
    unit="/90",
)
_DRIBBLES_PAST = MetricDefinition(
    key="dribbles_past",
    label="Dribbled Past",
    short_label="Dribbled\nPast /90",
    category="Defending",
    unit="/90",
    lower_is_better=True,
)
_TACKLES_TOTAL = MetricDefinition(
    key="tackles_total",
    label="Tackles",
    short_label="Tackles\n/90",
    category="Defending",
    unit="/90",
)
_TACKLES_INTERCEPTIONS = MetricDefinition(
    key="tackles_interceptions",
    label="Interceptions",
    short_label="Intercept\n/90",
    category="Defending",
    unit="/90",
)
_TACKLES_BLOCKS = MetricDefinition(
    key="tackles_blocks",
    label="Blocks",
    short_label="Blocks\n/90",
    category="Defending",
    unit="/90",
)
_DUELS_WON = MetricDefinition(
    key="duels_won",
    label="Duels Won",
    short_label="Duels Won\n/90",
    category="Defending",
    unit="/90",
)
_FOULS_DRAWN = MetricDefinition(
    key="fouls_drawn",
    label="Fouls Drawn",
    short_label="Fouls Drawn\n/90",
    category="Progression",
    unit="/90",
)
_FOULS_COMMITTED = MetricDefinition(
    key="fouls_committed",
    label="Fouls Committed",
    short_label="Fouls\n/90",
    category="Discipline",
    unit="/90",
    lower_is_better=True,
)
_CARDS_YELLOW = MetricDefinition(
    key="cards_yellow",
    label="Yellow Cards",
    short_label="Yellows\n/90",
    category="Discipline",
    unit="/90",
    lower_is_better=True,
    in_wheel=False,
)
_RATING = MetricDefinition(
    key="rating",
    label="Match Rating",
    short_label="Rating",
    category="Overall",
    unit="rating",
    is_rate=True,
)
_SAVES = MetricDefinition(
    key="saves",
    label="Saves",
    short_label="Saves\n/90",
    category="Goalkeeping",
    unit="/90",
)
_GOALS_CONCEDED = MetricDefinition(
    key="goals_conceded",
    label="Goals Conceded",
    short_label="Conceded\n/90",
    category="Goalkeeping",
    unit="/90",
    lower_is_better=True,
)
_PENALTY_SAVED = MetricDefinition(
    key="penalty_saved",
    label="Penalties Saved",
    short_label="Pen Saved\n/90",
    category="Goalkeeping",
    unit="/90",
)
_XG = MetricDefinition(
    key="xg",
    label="Expected Goals (xG)",
    short_label="xG\n/90",
    category="Attacking",
    unit="/90",
    in_wheel=False,
)
_NPXG = MetricDefinition(
    key="npxg",
    label="Non-Penalty xG (npxG)",
    short_label="npxG\n/90",
    category="Attacking",
    unit="/90",
    in_wheel=False,
)
_XA = MetricDefinition(
    key="xa",
    label="Expected Assists (xA)",
    short_label="xA\n/90",
    category="Creation",
    unit="/90",
    in_wheel=False,
)


def _with_wheel(metric: MetricDefinition, in_wheel: bool) -> MetricDefinition:
    if metric.in_wheel == in_wheel:
        return metric
    return MetricDefinition(
        key=metric.key,
        label=metric.label,
        short_label=metric.short_label,
        category=metric.category,
        unit=metric.unit,
        is_rate=metric.is_rate,
        lower_is_better=metric.lower_is_better,
        in_wheel=in_wheel,
    )


ROLE_METRICS: dict[PositionGroup, tuple[MetricDefinition, ...]] = {
    "Attacker": (
        _with_wheel(_GOALS, True),
        _with_wheel(_ASSISTS, True),
        _with_wheel(_SHOTS_TOTAL, True),
        _with_wheel(_SHOTS_ON, True),
        _with_wheel(_PASSES_KEY, True),
        _with_wheel(_DRIBBLES_SUCCESS, True),
        _with_wheel(_PASSES_ACCURACY, True),
        _with_wheel(_FOULS_COMMITTED, True),
        _with_wheel(_FOULS_DRAWN, False),
        _with_wheel(_DUELS_WON, False),
        _with_wheel(_CARDS_YELLOW, False),
        _with_wheel(_RATING, False),
        _with_wheel(_XG, False),
        _with_wheel(_NPXG, False),
        _with_wheel(_XA, False),
    ),
    "Midfielder": (
        _with_wheel(_GOALS, True),
        _with_wheel(_ASSISTS, True),
        _with_wheel(_PASSES_KEY, True),
        _with_wheel(_PASSES_TOTAL, True),
        _with_wheel(_PASSES_ACCURACY, True),
        _with_wheel(_DRIBBLES_SUCCESS, True),
        _with_wheel(_TACKLES_TOTAL, True),
        _with_wheel(_TACKLES_INTERCEPTIONS, True),
        _with_wheel(_DUELS_WON, False),
        _with_wheel(_FOULS_COMMITTED, False),
        _with_wheel(_CARDS_YELLOW, False),
        _with_wheel(_RATING, False),
        _with_wheel(_XG, False),
        _with_wheel(_NPXG, False),
        _with_wheel(_XA, False),
    ),
    "Defender": (
        _with_wheel(_TACKLES_TOTAL, True),
        _with_wheel(_TACKLES_INTERCEPTIONS, True),
        _with_wheel(_TACKLES_BLOCKS, True),
        _with_wheel(_DUELS_WON, True),
        _with_wheel(_DRIBBLES_PAST, True),
        _with_wheel(_PASSES_TOTAL, True),
        _with_wheel(_PASSES_ACCURACY, True),
        _with_wheel(_FOULS_COMMITTED, True),
        _with_wheel(_PASSES_KEY, False),
        _with_wheel(_ASSISTS, False),
        _with_wheel(_CARDS_YELLOW, False),
        _with_wheel(_RATING, False),
        _with_wheel(_XG, False),
        _with_wheel(_NPXG, False),
        _with_wheel(_XA, False),
    ),
    "Goalkeeper": (
        _with_wheel(_SAVES, True),
        _with_wheel(_GOALS_CONCEDED, True),
        _with_wheel(_PENALTY_SAVED, True),
        _with_wheel(_PASSES_TOTAL, True),
        _with_wheel(_PASSES_ACCURACY, True),
        _with_wheel(_DUELS_WON, True),
        _with_wheel(_RATING, True),
        _with_wheel(_FOULS_DRAWN, False),
        _with_wheel(_CARDS_YELLOW, False),
    ),
    "Unknown": (
        _with_wheel(_GOALS, True),
        _with_wheel(_ASSISTS, True),
        _with_wheel(_SHOTS_TOTAL, True),
        _with_wheel(_PASSES_TOTAL, True),
        _with_wheel(_PASSES_ACCURACY, True),
        _with_wheel(_TACKLES_TOTAL, True),
        _with_wheel(_DUELS_WON, True),
        _with_wheel(_FOULS_COMMITTED, True),
        _with_wheel(_CARDS_YELLOW, False),
        _with_wheel(_RATING, False),
        _with_wheel(_XG, False),
        _with_wheel(_NPXG, False),
        _with_wheel(_XA, False),
    ),
}


def get_metrics_for_position(position_group: PositionGroup) -> tuple[MetricDefinition, ...]:
    """Return the ordered metric definitions for a normalized position group."""
    return ROLE_METRICS.get(position_group, ROLE_METRICS["Unknown"])
