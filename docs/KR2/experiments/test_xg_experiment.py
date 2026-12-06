import unittest
from dataclasses import replace
from datetime import timedelta
from math import isnan

from docs.KR2.experiments.fpl_data import Appearance
from docs.KR2.experiments.test_fpl_features import FIRST, make_match
from docs.KR2.experiments.xg_experiment import match_xg, team_xg_rows


class TeamXGTest(unittest.TestCase):
    def test_sums_substitute_xg_and_ignores_an_unused_player(self):
        match = make_match(FIRST)
        starters = tuple(
            replace(row, stats=(0, 0, 0.1 if row.club == "10" else 0.2, 0, 0))
            for row in match.appearances
        )
        match = replace(match, appearances=(*starters,
            Appearance("23", "10", False, 10, (0, 0, 0.4, 0, 0)),
            Appearance("24", "20", False, 0, (0, 0, 9.0, 0, 0)),
        ))

        home, away = match_xg(match)
        self.assertAlmostEqual(home, 1.5)
        self.assertAlmostEqual(away, 2.2)

    def test_unknown_history_and_same_day_data_are_excluded(self):
        day = make_match(FIRST)
        played = replace(day, appearances=tuple(
            replace(row, stats=(0, 0, 0.1 if row.club == "10" else 0.2, 0, 0))
            for row in day.appearances
        ))
        unknown = replace(day, fixture="2", kickoff=FIRST + timedelta(hours=2), appearances=())
        future = replace(day, fixture="3", kickoff=FIRST + timedelta(days=2))
        before, same_day, later = team_xg_rows((played, unknown, future))

        self.assertTrue(isnan(before["home_xg_last5"]))
        self.assertTrue(isnan(same_day["home_xg_last5"]))
        self.assertEqual(later["home_xg_games_seen"], 1)
        self.assertAlmostEqual(later["home_venue_xg_last5"], 1.1)
        self.assertAlmostEqual(later["home_xga_last5"], 2.2)
        self.assertAlmostEqual(later["away_xga_last5"], 1.1)


if __name__ == "__main__":
    unittest.main()
