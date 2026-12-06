"""Profile the three FPL seasons selected for the KR2 data review."""

import argparse
import ast
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


SEASONS = ("2023-24", "2024-25", "2025-26")
LEGACY_NAMES = {
    "Man Utd": "Man United",
    "Sheffield Utd": "Sheffield United",
    "Spurs": "Tottenham",
}
NUMERIC_FIELDS = (
    "starts", "minutes", "goals_scored", "assists",
    "expected_goals", "expected_assists", "expected_goals_conceded", "saves",
    "yellow_cards", "red_cards", "tackles", "recoveries", "defensive_contribution",
)
FIELDS = (
    "fixture", "element", "opponent_team", "was_home", "kickoff_time",
    "round", "team", "position", *NUMERIC_FIELDS,
)
PLAYING_POSITIONS = {"GK", "DEF", "MID", "FWD"}


def read_csv(path, delimiter=","):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, delimiter=delimiter, strict=True)
        columns = reader.fieldnames
        if not columns or len(set(columns)) != len(columns):
            raise ValueError(f"Missing or duplicate headers: {path}")
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError(f"Unexpected CSV row width: {path}")
    return columns, rows


def index(rows, column):
    indexed = {row[column]: row for row in rows}
    if len(indexed) != len(rows) or "" in indexed:
        raise ValueError(f"Missing or duplicate IDs in {column}")
    return indexed


def fixture_day(kickoff):
    timestamp = datetime.fromisoformat(kickoff)
    if timestamp.tzinfo is None:
        raise ValueError(f"Missing kickoff timezone: {kickoff}")
    utc = timestamp.astimezone(timezone.utc)
    if utc.hour == 23:
        raise ValueError(f"Verify London calendar date for late kickoff: {kickoff}")
    return utc.date().isoformat()


def score(row):
    return (int(row["FullTimeHomeGoals"]), int(row["FullTimeAwayGoals"]))


def compare_legacy(fixtures, teams, legacy_rows):
    legacy_keys = defaultdict(list)
    for row in legacy_rows:
        day = datetime.strptime(row["MatchDate"], "%d.%m.%Y").date()
        legacy_keys[(day.isoformat(), row["HomeTeam"], row["AwayTeam"])].append(row)

    matches = []
    missing = []
    conflicts = []
    fpl_keys = set()
    for fixture_id, fixture in fixtures.items():
        home, away = (teams[fixture[field]]["name"] for field in ("team_h", "team_a"))
        key = (
            fixture_day(fixture["kickoff_time"]),
            LEGACY_NAMES.get(home, home),
            LEGACY_NAMES.get(away, away),
        )
        if key in fpl_keys:
            raise ValueError(f"Ambiguous FPL match key: {key}")
        fpl_keys.add(key)
        fpl_score = (int(fixture["team_h_score"]), int(fixture["team_a_score"]))
        candidates = legacy_keys.get(key, [])
        record = {"fixture": int(fixture_id), "date_home_away": key, "score": fpl_score}
        if not candidates:
            missing.append(record)
        elif len(candidates) != 1 or score(candidates[0]) != fpl_score:
            conflicts.append({**record, "legacy_scores": [score(row) for row in candidates]})
        else:
            matches.append(record)

    return {
        "legacy_rows": len(legacy_rows),
        "matched": len(matches),
        "fpl_only": sorted(missing, key=lambda record: record["date_home_away"]),
        "legacy_only": sorted(legacy_keys.keys() - fpl_keys),
        "conflicts": conflicts,
    }


def audit_season(directory, legacy_rows):
    _, fixture_rows = read_csv(directory / "fixtures.csv")
    _, team_rows = read_csv(directory / "teams.csv")
    _, player_rows = read_csv(directory / "players_raw.csv")
    columns, gw_rows = read_csv(directory / "gws" / "merged_gw.csv")
    fixtures = index(fixture_rows, "id")
    teams = index(team_rows, "id")
    players = index(player_rows, "id")
    index(team_rows, "code")
    index(player_rows, "code")
    completed = {
        key: row for key, row in fixtures.items()
        if row["finished"] == "True" and row["kickoff_time"]
        and row["team_h_score"].isdigit() and row["team_a_score"].isdigit()
    }
    unique_rows = defaultdict(set)
    starters = defaultdict(set)
    problems = defaultdict(set)
    checks = Counter()
    seen_rounds = defaultdict(set)
    seen_clubs = defaultdict(set)
    gw_fixtures = set()
    gw_players = set()
    teams_by_name = {row["name"]: row["id"] for row in team_rows}
    position_counts = Counter()
    invalid_numeric = Counter()
    player_fixture_counts = Counter()

    for row in gw_rows:
        fixture_id, player_id = row["fixture"], row["element"]
        gw_fixtures.add(fixture_id)
        gw_players.add(player_id)
        unique_rows[fixture_id, player_id].add(tuple(row.values()))
        player_fixture_counts[fixture_id, player_id] += 1
        position_counts[row["position"]] += 1
        for field in NUMERIC_FIELDS:
            value = row.get(field)
            if not value:
                continue
            try:
                number = float(value)
                valid = math.isfinite(number) and number >= 0
            except ValueError:
                valid = False
            if not valid:
                invalid_numeric[field] += 1
        if fixture_id not in completed:
            checks["rows_without_completed_fixture"] += 1
            continue
        fixture = completed[fixture_id]
        side = {"True": "team_h", "False": "team_a"}.get(row["was_home"])
        if side is None:
            problems[fixture_id].add("invalid_was_home")
            continue
        club = fixture[side]
        opponent = fixture["team_a" if side == "team_h" else "team_h"]
        if opponent != row["opponent_team"]:
            checks["opponent_mismatch"] += 1
            problems[fixture_id].add("opponent_mismatch")
            continue
        if player_id not in players:
            checks["player_missing_from_snapshot"] += 1
            if row["starts"] == "1":
                problems[fixture_id].add("starter_missing_from_snapshot")
        else:
            seen_clubs[player_id].add(club)
            checks["rows_differing_from_snapshot_club"] += players[player_id]["team"] != club
        checks["rows_differing_from_gw_team_label"] += teams_by_name.get(row.get("team")) != club
        if row["starts"] == "1":
            starters[fixture_id, club].add(player_id)
            if row["position"] not in PLAYING_POSITIONS:
                problems[fixture_id].add("invalid_starter_position")
        elif row["starts"] not in ("0", ""):
            checks["invalid_starts"] += 1
            problems[fixture_id].add("invalid_starts")
        if row["round"] != fixture["event"]:
            checks["round_mismatch"] += 1
        if row["kickoff_time"] != fixture["kickoff_time"]:
            checks["kickoff_mismatch"] += 1
        if any(row[f"{end}_score"] != fixture[f"{end}_score"] for end in ("team_h", "team_a")):
            checks["score_mismatch"] += 1
        seen_rounds[player_id, row["round"]].add(fixture_id)

    for (fixture_id, _), rows in unique_rows.items():
        if len(rows) > 1:
            problems[fixture_id].add("conflicting_player_rows")

    incomplete = []
    coverage = Counter()
    for fixture_id, fixture in completed.items():
        home = starters[fixture_id, fixture["team_h"]]
        away = starters[fixture_id, fixture["team_a"]]
        coverage[f"{len(home)}/{len(away)}"] += 1
        issues = problems[fixture_id]
        if len(home) != 11 or len(away) != 11 or home & away or issues:
            incomplete.append({
                "fixture": int(fixture_id), "kickoff": fixture["kickoff_time"],
                "home": teams[fixture["team_h"]]["name"], "away": teams[fixture["team_a"]]["name"],
                "home_starters": len(home), "away_starters": len(away),
                "issues": sorted(issues | ({"player_on_both_sides"} if home & away else set())),
            })

    return {
        "calendar_rows": len(fixtures),
        "completed": len(completed),
        "date_range_utc": [
            min(row["kickoff_time"] for row in completed.values()),
            max(row["kickoff_time"] for row in completed.values()),
        ],
        "club_codes": {row["name"]: row["code"] for row in team_rows},
        "snapshot_players": len(players),
        "gw_rows": len(gw_rows),
        "gw_fixtures": len(gw_fixtures),
        "gw_players": len(gw_players),
        "position_counts": dict(sorted(position_counts.items())),
        "fixture_stat_fields": sorted({
            entry["identifier"] for fixture in completed.values()
            for entry in ast.literal_eval(fixture["stats"])
        }),
        "exact_duplicate_rows": len(gw_rows) - sum(map(len, unique_rows.values())),
        "fixtures_with_duplicate_rows": sorted({
            int(fixture_id) for (fixture_id, _), count in player_fixture_counts.items() if count > 1
        }),
        "conflicting_player_fixture_keys": sum(len(rows) > 1 for rows in unique_rows.values()),
        "player_rounds_with_multiple_matches": sum(len(ids) > 1 for ids in seen_rounds.values()),
        "players_with_multiple_match_clubs": sum(len(ids) > 1 for ids in seen_clubs.values()),
        "checks": dict(sorted(checks.items())),
        "invalid_numeric_counts": dict(sorted(invalid_numeric.items())),
        "field_empty_counts": {
            field: sum(not row[field].strip() for row in gw_rows) if field in columns else None
            for field in FIELDS
        },
        "both_xi": len(completed) - len(incomplete),
        "starter_count_home_away": dict(sorted(coverage.items())),
        "fixtures_without_valid_xi": sorted(incomplete, key=lambda record: record["fixture"]),
        "legacy_join": compare_legacy(completed, teams, legacy_rows),
    }, {row["code"]: row["id"] for row in player_rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory containing the downloaded data/ tree")
    parser.add_argument("legacy", type=Path, help="Path to epl_final.csv")
    args = parser.parse_args()
    _, legacy_rows = read_csv(args.legacy, delimiter=";")
    files = ["README.md", "DATA_DICTIONARY.md", "LICENSE"]
    results = {}
    previous_ids = None
    for season in SEASONS:
        season_dir = f"data/{season}"
        files.extend(f"{season_dir}/{name}" for name in (
            "fixtures.csv", "teams.csv", "players_raw.csv", "gws/merged_gw.csv",
        ))
        season_rows = [row for row in legacy_rows if row["Season"] == season.replace("-", "/")]
        result, ids = audit_season(args.source / season_dir, season_rows)
        if previous_ids is not None:
            common = ids.keys() & previous_ids.keys()
            result["player_codes_shared_with_previous_season"] = len(common)
            result["shared_player_codes_with_changed_id"] = sum(
                ids[code] != previous_ids[code] for code in common
            )
        previous_ids = ids
        results[season] = result
    print(json.dumps({
        "sha256": {name: hashlib.sha256((args.source / name).read_bytes()).hexdigest() for name in files},
        "legacy_sha256": hashlib.sha256(args.legacy.read_bytes()).hexdigest(),
        "seasons": results,
    }, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
