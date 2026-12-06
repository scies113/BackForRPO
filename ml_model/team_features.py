"""Shared team feature calculations for training and serving."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import nan
from statistics import mean


TEAM_FORM = ("goals_for", "goals_against", "yellows", "reds")
TEAM_CONTEXT = (
    "elo", "points_last5", "venue_points_last5", "venue_goals_for_last5",
    "venue_goals_against_last5", "rest_epl_days", "matches_at_venue_seen",
)
SIDES = ("home", "away")
PREDICTION_LEAD = timedelta(minutes=30)
COMBINED_COLUMNS = (
    *(f"{side}_{key}" for side in SIDES for key in (*TEAM_FORM[:2], *TEAM_CONTEXT)),
    "elo_diff", "points_form_diff",
)


@dataclass(frozen=True)
class TeamMatch:
    kickoff: datetime
    home: bool
    goals_for: int
    goals_against: int
    yellows: int
    reds: int

    @property
    def points(self):
        return 3 if self.goals_for > self.goals_against else int(self.goals_for == self.goals_against)


def average(values):
    samples = list(values)
    return mean(samples) if samples else nan


def team_context(club, history, elo, home, kickoff):
    recent = history[-5:]
    venue_matches = [match for match in history if match.home == home]
    venue_recent = venue_matches[-5:]
    return {
        "club_code": int(club),
        **{field: average(getattr(match, field) for match in recent) for field in TEAM_FORM},
        "elo": elo,
        "points_last5": average(match.points for match in recent),
        "venue_points_last5": average(match.points for match in venue_recent),
        "venue_goals_for_last5": average(match.goals_for for match in venue_recent),
        "venue_goals_against_last5": average(match.goals_against for match in venue_recent),
        "rest_epl_days": min(30.0, (kickoff - history[-1].kickoff).total_seconds() / 86400)
        if history else nan,
        "matches_at_venue_seen": min(5, len(venue_matches)),
    }


def match_context(home, away):
    return {
        **{f"home_{key}": value for key, value in home.items()},
        **{f"away_{key}": value for key, value in away.items()},
        "elo_diff": home["elo"] - away["elo"],
        "points_form_diff": home["points_last5"] - away["points_last5"],
    }
