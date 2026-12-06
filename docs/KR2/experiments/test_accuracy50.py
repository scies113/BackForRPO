import unittest
from dataclasses import replace
from datetime import timedelta
from math import isnan

import numpy as np

from docs.KR2.experiments.accuracy50 import score_probabilities
from docs.KR2.experiments.openplay_accuracy import shot_rows
from docs.KR2.experiments.test_fpl_features import FIRST, make_match


class ScoreProbabilityTest(unittest.TestCase):
    def test_low_score_adjustment_moves_mass_to_draws_in_place(self):
        home = np.array([1.4, 2.1])
        away = np.array([1.0, 0.8])
        plain = score_probabilities(home, away)
        corrected = score_probabilities(home, away, -0.10)

        np.testing.assert_allclose(corrected.sum(axis=1), 1.0)
        self.assertTrue((corrected >= 0).all())
        self.assertTrue((corrected[:, 1] > plain[:, 1]).all())
        self.assertTrue((corrected[:, 2] > corrected[:, 0]).all())


class ShotHistoryTest(unittest.TestCase):
    def test_only_earlier_matched_observations_enter_the_window(self):
        played = make_match(FIRST)
        same_day = replace(played, fixture="2", kickoff=FIRST + timedelta(hours=2))
        later = replace(played, fixture="3", kickoff=FIRST + timedelta(days=1))
        observations = {(played.season, played.fixture): ((11, 4, 7), (8, 2, 3))}

        before, during, after = shot_rows((played, same_day, later), observations)

        self.assertTrue(isnan(before["home_shots_for_last5"]))
        self.assertTrue(isnan(during["home_shots_for_last5"]))
        self.assertEqual(after["home_shots_for_last5"], 11)
        self.assertEqual(after["home_box_shots_against_last5"], 3)
        self.assertEqual(after["away_on_target_against_last5"], 4)


if __name__ == "__main__":
    unittest.main()
