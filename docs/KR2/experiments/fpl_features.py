"""Point-in-time team and lineup features shared by training and inference."""

from collections import defaultdict, deque
from datetime import datetime, timedelta

from docs.KR2.experiments.fpl_data import WARMUP_SEASON, Appearance, Match
from ml_model.lineup_features import PLAYER_FIELDS, XI_CONTEXT, lineup_context
from ml_model.team_features import (
    PREDICTION_LEAD, SIDES, TEAM_CONTEXT, TEAM_FORM, TeamMatch, match_context, team_context,
)


HISTORY_LAG = timedelta(hours=12)


def _side_columns(names):
    return tuple(f"{side}_{name}" for side in SIDES for name in names)


A_COLUMNS = _side_columns(("club_code", *TEAM_FORM))
B_COLUMNS = (*_side_columns((*TEAM_FORM, *TEAM_CONTEXT)), "elo_diff", "points_form_diff")
C_COLUMNS = (*B_COLUMNS, *_side_columns(XI_CONTEXT))


class FeatureHistory:
    """Hold completed observations and release them in availability order."""

    def __init__(self):
        self.elo = {}
        self.team_matches = defaultdict(list)
        self.player_matches: dict[str, list[tuple[datetime, Appearance]]] = defaultdict(list)
        self.recent_xis = defaultdict(lambda: deque(maxlen=5))
        self.league_minutes = 0
        self.league_totals = [0.0 for _ in PLAYER_FIELDS]
        self._pending: deque[Match] = deque()
        self._last_observation = None
        self._last_cutoff = None

    def observe(self, match):
        if self._last_observation is not None and match.kickoff < self._last_observation:
            raise ValueError("Match observations must be chronological")
        self._last_observation = match.kickoff
        self._pending.append(match)

    def _advance(self, cutoff):
        if self._last_cutoff is not None and cutoff < self._last_cutoff:
            raise ValueError("Features must be requested in cutoff order")
        self._last_cutoff = cutoff
        while self._pending and self._pending[0].kickoff + HISTORY_LAG < cutoff:
            self._record(self._pending.popleft())

    def _record(self, match):
        home, away = match.clubs
        home_rating, away_rating = (self.elo.get(club, 1500.0) for club in match.clubs)
        expected = 1 / (1 + 10 ** ((away_rating - home_rating - 60.0) / 400.0))
        home_goals, away_goals = match.goals
        result = 1.0 if home_goals > away_goals else 0.5 if home_goals == away_goals else 0.0
        change = 20.0 * (result - expected)
        self.elo[home] = home_rating + change
        self.elo[away] = away_rating - change
        for i, club in enumerate(match.clubs):
            self.team_matches[club].append(TeamMatch(
                match.kickoff, i == 0, match.goals[i], match.goals[1 - i], match.yellows[i], match.reds[i]
            ))
            xi = match.xi(club)
            if xi:
                self.recent_xis[club].append(xi)
        for row in match.appearances:
            if row.minutes > 0:
                self.player_matches[row.player].append((match.kickoff, row))
                self.league_minutes += row.minutes
                for i, value in enumerate(row.stats):
                    self.league_totals[i] += value

    def _team(self, club, home, kickoff):
        return team_context(club, self.team_matches.get(club, ()), self.elo.get(club, 1500.0), home, kickoff)

    def _xi(self, club, players, cutoff):
        return lineup_context(
            players, self.player_matches, self.recent_xis.get(club, ()),
            self.league_minutes, self.league_totals, cutoff,
        )

    def features(self, kickoff, clubs, lineups=None):
        """Give team features or team plus XI features for a single cutoff."""
        if kickoff.tzinfo is None or len(clubs) != 2 or clubs[0] == clubs[1]:
            raise ValueError("Kickoff must be timezone-aware and clubs must be distinct")
        if lineups is not None:
            home_xi, away_xi = map(frozenset, lineups)
            if len(home_xi) != 11 or len(away_xi) != 11 or home_xi & away_xi:
                raise ValueError("Lineup features require two disjoint sets of 11 players")
            lineups = (home_xi, away_xi)
        cutoff = kickoff - PREDICTION_LEAD
        self._advance(cutoff)
        home, away = (self._team(club, i == 0, kickoff) for i, club in enumerate(clubs))
        features = match_context(home, away)
        if lineups is not None:
            for side, club, xi in zip(SIDES, clubs, lineups):
                features.update({f"{side}_{key}": value for key, value in self._xi(club, xi, cutoff).items()})
        return features


def match_rows(matches):
    history = FeatureHistory()
    for match in matches:
        if match.season != WARMUP_SEASON:
            lineups = tuple(match.xi(club) for club in match.clubs)
            features = history.features(match.kickoff, match.clubs, lineups)
            home, away = match.goals
            yield {
                "season": match.season,
                "fixture": match.fixture,
                "kickoff": match.kickoff,
                "target": 2 if home > away else int(home == away),
                **features,
            }
        history.observe(match)
