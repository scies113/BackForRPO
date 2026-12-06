import unittest
from datetime import date, timedelta
from types import SimpleNamespace

from fastapi import HTTPException

from docs.KR2.experiments.combined_data import day_key
from docs.KR2.experiments.fpl_data import Match
from docs.KR2.experiments.train_combined import build_frame
from ml_model.team_api import LineupPredictor


class CombinedHistoryTest(unittest.TestCase):
    def test_same_day_results_are_released_on_the_following_day(self):
        day = day_key(date(2024, 1, 1))
        first = Match("2023-24", "1", day, ("1", "2"), (2, 0), (0, 0), (0, 0))
        second = Match("2023-24", "2", day, ("1", "3"), (0, 0), (0, 0), (0, 0))
        next_day = Match("2023-24", "3", day + timedelta(days=1), ("1", "4"), (1, 1), (0, 0), (0, 0))
        frame, _ = build_frame((first, second, next_day))

        self.assertEqual(frame["home_elo"].iloc[0], 1500)
        self.assertEqual(frame["home_elo"].iloc[1], 1500)
        self.assertEqual(frame["home_goals_for"].iloc[2], 1)
        self.assertEqual(frame["home_rest_epl_days"].iloc[2], 1)

    def test_scenario_checks_snapshot_club_membership(self):
        player_ids = [str(i) for i in range(11)]
        roster = {player: {"team_code": "1"} for player in player_ids}
        state = SimpleNamespace(
            roster=roster, history={}, recent_xis={}, league_minutes=0, league_totals=[0] * 5,
        )
        features = {}
        kickoff = day_key(date(2026, 11, 28))

        LineupPredictor.add_features(state, features, "1", player_ids, "home", kickoff)
        self.assertEqual(features["home_history_share"], 0)
        with self.assertRaises(HTTPException) as invalid:
            LineupPredictor.add_features(state, {}, "2", player_ids, "away", kickoff)
        self.assertEqual(invalid.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
