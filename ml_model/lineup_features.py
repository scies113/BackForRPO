"""Historical player features for a supplied starting XI."""

from datetime import timedelta
from math import nan
from statistics import mean

if __package__:
    from .team_features import COMBINED_COLUMNS, SIDES, average
else:
    from team_features import COMBINED_COLUMNS, SIDES, average


PLAYER_FIELDS = ("goals_scored", "assists", "expected_goals", "expected_assists", "saves")
XI_CONTEXT = (
    "history_share", "minutes_last10_mean", "minutes_last28_days_mean", "recent_xi_overlap",
    *(f"{field}_per90_mean" for field in PLAYER_FIELDS),
)
LINEUP_COLUMNS = (*COMBINED_COLUMNS, *(f"{side}_{key}" for side in SIDES for key in XI_CONTEXT))


def lineup_context(players, player_history, recent_xis, league_minutes, league_totals, cutoff):
    minutes_last10 = []
    minutes_last28 = []
    rates = [[] for _ in PLAYER_FIELDS]
    boundary = cutoff - timedelta(days=28)
    priors = [total / league_minutes if league_minutes else nan for total in league_totals]
    # Use the same aggregation order for archived and user-supplied lineups.
    for player in sorted(players):
        history = player_history.get(player, ())
        recent = history[-10:]
        minutes = sum(row.minutes for _, row in recent)
        minutes_last10.append(minutes)
        minutes_last28.append(sum(row.minutes for kickoff, row in history if kickoff >= boundary))
        for i, prior in enumerate(priors):
            recorded = sum(row.stats[i] for _, row in recent)
            rates[i].append(90 * (recorded + 270 * prior) / (minutes + 270))
    return {
        "history_share": sum(minutes > 0 for minutes in minutes_last10) / 11,
        "minutes_last10_mean": mean(minutes_last10),
        "minutes_last28_days_mean": mean(minutes_last28),
        "recent_xi_overlap": average(len(previous & players) / 11 for previous in recent_xis),
        **{f"{name}_per90_mean": mean(values) for name, values in zip(PLAYER_FIELDS, rates)},
    }
