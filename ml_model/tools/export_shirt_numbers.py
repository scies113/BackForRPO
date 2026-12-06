"""Export shirt numbers for the shipped ML roster from OpenPlay lineups.parquet."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import pickle

import duckdb


MODEL_DIR = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lineups", type=Path)
    args = parser.parse_args()
    with (MODEL_DIR / "v3_state_store.pkl").open("rb") as stream:
        state = pickle.load(stream)

    with duckdb.connect() as connection:
        rows = connection.execute(
            """
            SELECT team_id, season, date::DATE, match_id, player_id, shirt_no, is_starter
            FROM read_parquet(?)
            WHERE comp = 'eng' AND date::DATE <= ?::DATE
            ORDER BY date, match_id, player_id
            """,
            [str(args.lineups), state["snapshot_date"]],
        ).fetchall()

    matches = defaultdict(dict)
    for team_id, season, day, match_id, player_id, number, starter in rows:
        matchday = matches[team_id, season].setdefault((day, match_id), [])
        matchday.append((player_id, number, starter))

    team_numbers = {}
    for team in state["teams"].values():
        dates = matches[team["team_id"], team["last_season"]]
        starting_ids = {player["player_id"] for player in team["squad"] if player["is_default_starter"]}
        lineup = next((key for key, players in reversed(dates.items())
                       if {pid for pid, _, start in players if start} == starting_ids), None)
        if lineup is None:
            raise ValueError(f"No matching OpenPlay starting XI for {team['name']}")

        squad_ids = {player["player_id"] for player in team["squad"]}
        numbers = {}
        for key, players in dates.items():
            for player_id, number, _ in players:
                if player_id in squad_ids and number is not None and number > 0:
                    numbers[str(player_id)] = number
            if key == lineup:
                break
        team_numbers[str(team["team_id"])] = {"lineup_date": lineup[0].isoformat(), "players": numbers}

    with args.lineups.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    artifact = {
        "snapshot_date": state["snapshot_date"],
        "source": {"name": "OpenPlay v0.1.0 (Noah Bair)", "url": "https://github.com/nlbair/openplay",
                   "lineups_sha256": checksum},
        "teams": team_numbers,
    }
    (MODEL_DIR / "shirt_numbers.json").write_text(
        json.dumps(artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )
    total = sum(len(team["squad"]) for team in state["teams"].values())
    with_numbers = sum(len(team["players"]) for team in team_numbers.values())
    print(f"Shirt numbers: {with_numbers}/{total} players across {len(team_numbers)} teams")


if __name__ == "__main__":
    main()
