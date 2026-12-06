import csv
import tempfile
import unittest
from pathlib import Path

from audit_fpl import audit_season


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class FPLAuditTest(unittest.TestCase):
    def test_counts_unique_starters_by_fixture_and_side(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "gws").mkdir()
            write_csv(directory / "teams.csv", [
                {"id": "1", "code": "101", "name": "Man Utd"},
                {"id": "2", "code": "102", "name": "Arsenal"},
            ])
            write_csv(directory / "players_raw.csv", [
                {"id": str(player), "code": str(1000 + player), "team": str(1 + (player > 11))}
                for player in range(1, 23)
            ])
            fixtures = [
                {"id": str(i), "finished": "True", "kickoff_time": f"2024-01-0{i}T19:00:00Z",
                 "team_h": "1", "team_a": "2", "team_h_score": "2", "team_a_score": "0",
                 "event": "1", "stats": "[]"}
                for i in (1, 2)
            ]
            write_csv(directory / "fixtures.csv", fixtures)
            rows = [
                {"element": str(player), "fixture": fixture["id"],
                 "kickoff_time": fixture["kickoff_time"], "was_home": str(player <= 11),
                 "opponent_team": "2" if player <= 11 else "1", "team": "Man Utd" if player <= 11 else "Arsenal",
                 "starts": "1", "position": "MID", "minutes": "90", "round": "1",
                 "team_h_score": "2", "team_a_score": "0"}
                for fixture in fixtures for player in range(1, 23)
            ]
            write_csv(directory / "gws" / "merged_gw.csv", rows + [
                rows[0], {**rows[-1], "starts": "0"},
            ])
            legacy = [{"MatchDate": "01.01.2024", "HomeTeam": "Man United", "AwayTeam": "Arsenal",
                       "FullTimeHomeGoals": "2", "FullTimeAwayGoals": "0"}]

            result, _ = audit_season(directory, legacy)

        self.assertEqual(result["both_xi"], 1)
        self.assertEqual(result["exact_duplicate_rows"], 1)
        self.assertEqual(result["player_rounds_with_multiple_matches"], 22)
        self.assertEqual(result["legacy_join"]["matched"], 1)
        self.assertEqual(result["legacy_join"]["fpl_only"][0]["fixture"], 2)
        self.assertEqual(result["fixtures_without_valid_xi"][0]["issues"], ["conflicting_player_rows"])


if __name__ == "__main__":
    unittest.main()
