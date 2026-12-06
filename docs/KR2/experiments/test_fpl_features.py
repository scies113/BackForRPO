import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from math import isnan

import numpy as np

from docs.KR2.experiments.fpl_data import Appearance, Match
from docs.KR2.experiments.fpl_features import (
    B_COLUMNS, C_COLUMNS, HISTORY_LAG, PREDICTION_LEAD, FeatureHistory, match_rows,
)
from docs.KR2.experiments.predict_fpl import calibrate_probabilities
from docs.KR2.experiments.train_fpl import measure


FIRST = datetime(2023, 8, 11, 19, tzinfo=timezone.utc)
HOME = frozenset(str(i) for i in range(1, 12))
AWAY = frozenset(str(i) for i in range(12, 23))


def make_match(kickoff, fixture="1", season="2023-24", goals=(2, 0)):
    starters = tuple(
        Appearance(player, club, True, 90, (int(player == "1"), 0, 0, 0, 0))
        for club, players in (("10", HOME), ("20", AWAY))
        for player in sorted(players)
    )
    return Match(season, fixture, kickoff, ("10", "20"), goals, (1, 2), (0, 0), starters)


class FeatureHistoryTest(unittest.TestCase):
    def test_updates_only_after_the_result_is_available_at_cutoff(self):
        played = make_match(FIRST)
        history = FeatureHistory()
        history.observe(played)

        same_kickoff = history.features(FIRST, played.clubs, (HOME, AWAY))
        self.assertEqual(same_kickoff["home_elo"], 1500)
        self.assertTrue(isnan(same_kickoff["home_goals_for"]))
        self.assertTrue(isnan(same_kickoff["home_goals_scored_per90_mean"]))

        boundary = FIRST + HISTORY_LAG + PREDICTION_LEAD
        self.assertEqual(history.features(boundary, played.clubs)["home_elo"], 1500)
        later = history.features(boundary + timedelta(seconds=1), played.clubs, (HOME, AWAY))
        self.assertGreater(later["home_elo"], 1500)
        self.assertEqual(later["home_goals_for"], 2)
        self.assertEqual(later["home_venue_points_last5"], 3)
        self.assertEqual(later["home_history_share"], 1)
        self.assertGreater(later["home_goals_scored_per90_mean"], 0)

    def test_training_and_inference_share_features_without_current_match_statistics(self):
        previous = make_match(FIRST)
        featured = make_match(FIRST + timedelta(days=7), fixture="2")
        changed = replace(featured, goals=(0, 4), appearances=tuple(
            replace(row, minutes=10, stats=(4, 8, 6, 2, 9)) for row in featured.appearances
        ))
        history = FeatureHistory()
        history.observe(previous)
        prediction_features = history.features(featured.kickoff, featured.clubs, (HOME, AWAY))
        a = list(match_rows((previous, featured)))[-1]
        b = list(match_rows((previous, changed)))[-1]

        self.assertNotEqual(a["target"], b["target"])
        np.testing.assert_allclose([a[k] for k in C_COLUMNS], [b[k] for k in C_COLUMNS], equal_nan=True)
        np.testing.assert_allclose(
            [a[k] for k in C_COLUMNS], [prediction_features[k] for k in C_COLUMNS], equal_nan=True,
        )

    def test_transfer_uses_player_history_and_new_club_lineup_history(self):
        history = FeatureHistory()
        history.observe(make_match(FIRST))
        new_team_xi = HOME - {"1"} | {"23"}
        transfer_xi = AWAY - {"12"} | {"1"}

        old = history.features(FIRST + timedelta(days=4), ("10", "20"), (HOME, AWAY))
        new = history.features(FIRST + timedelta(days=4), ("10", "20"), (new_team_xi, transfer_xi))

        self.assertEqual(new["away_history_share"], 1)
        self.assertGreater(new["away_goals_scored_per90_mean"], old["away_goals_scored_per90_mean"])
        self.assertAlmostEqual(new["away_recent_xi_overlap"], 10 / 11)
        self.assertEqual(new["home_history_share"], 10 / 11)

    def test_missing_lineup_uses_team_features_and_rejects_partial_xi(self):
        history = FeatureHistory()
        team = history.features(FIRST, ("10", "20"))
        self.assertTrue(set(B_COLUMNS) <= team.keys())
        self.assertNotIn("home_history_share", team)
        with self.assertRaisesRegex(ValueError, "11 players"):
            history.features(FIRST, ("10", "20"), (HOME - {"1"}, AWAY))
        with self.assertRaisesRegex(ValueError, "disjoint"):
            history.features(FIRST, ("10", "20"), (HOME, HOME))


class ProbabilityTest(unittest.TestCase):
    def test_calibration_returns_normalized_finite_probabilities(self):
        raw = np.array([[0.25, 0.25, 0.5], [0.1, 0.7, 0.2]])
        curves = [{"x": [0, 1], "y": [0, 0]} for _ in range(3)]

        calibrated = calibrate_probabilities(raw, curves)

        np.testing.assert_allclose(calibrated, raw)
        np.testing.assert_allclose(calibrated.sum(axis=1), 1)

    def test_always_home_metrics_and_class_order(self):
        result = measure([0, 1, 2], np.tile([0.0, 0.0, 1.0], (3, 1)))

        self.assertEqual(result["accuracy"], 1 / 3)
        self.assertEqual(result["brier"], 4 / 3)
        self.assertIsNone(result["log_loss"])
        self.assertEqual(result["confusion"], [[0, 0, 1], [0, 0, 1], [0, 0, 1]])


if __name__ == "__main__":
    unittest.main()
