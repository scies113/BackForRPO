"""Measure incremental value of historical OpenPlay shot events."""

import argparse
from collections import Counter, defaultdict, deque
from itertools import groupby
from pathlib import Path

import numpy as np
import pandas as pd

from docs.KR2.experiments.accuracy50 import _window_summary
from docs.KR2.experiments.combined_data import load_combined, team_name
from docs.KR2.experiments.train_combined import build_frame, fit, write_json
from ml_model.team_api import file_hash
from ml_model.team_features import COMBINED_COLUMNS, SIDES, average


OPENPLAY_HASHES = {
    "matches.parquet": "99017d55a38c1c03eda15ffc500e23be7c6e5a380839809732f48e531f8526ac",
    "shots.parquet": "1b8f5750af5fcce93a1c4dc6b14026b5df6c038463fb792f2764e9b27478e4c5",
}
OPENPLAY_NAMES = {"Sheff Utd": "Sheffield United", "WBA": "West Brom", "Nottingham Forest": "Nott'm Forest"}
SHOT_STATS = ("shots", "on_target", "box_shots")
ADDED_COLUMNS = tuple(
    f"{side}_{stat}_{where}_last5" for side in SIDES
    for where in ("for", "against") for stat in SHOT_STATS
)
WINDOWS = ("2024-25", "2025-26")


def read_openplay(match_file, shot_file, matches, names):
    import duckdb

    for filename, path in (("matches.parquet", match_file), ("shots.parquet", shot_file)):
        if file_hash(path) != OPENPLAY_HASHES[filename]:
            raise ValueError(f"Unexpected OpenPlay input hash: {filename}")
    with duckdb.connect(config={"threads": "2", "autoload_known_extensions": "false",
                                "autoinstall_known_extensions": "false"}) as connection:
        fixtures = connection.execute("""
            SELECT match_id, CAST(date AS DATE), home_team, away_team, home_score_90, away_score_90,
                   score_matches_events, n_shots
            FROM read_parquet(?)
            WHERE comp = 'eng' AND status_code = 6 AND in_v1_scope
        """, [str(match_file)]).fetchall()
        shots = connection.execute("""
            WITH epl AS (
                SELECT match_id, is_home, event_id, event_id_sub, is_on_target, x, y,
                       NOT(is_own_goal OR is_penalty OR is_shootout OR is_disallowed) AS valid
                FROM read_parquet(?)
                WHERE comp = 'eng'
            )
            SELECT match_id, is_home, count(*), count(DISTINCT (event_id, event_id_sub)),
                   count(*) FILTER (WHERE valid),
                   count(*) FILTER (WHERE valid AND is_on_target),
                   count(*) FILTER (WHERE valid AND x >= 84.2857 AND y BETWEEN 20.3529 AND 79.6471)
            FROM epl
            GROUP BY match_id, is_home
        """, [str(shot_file)]).fetchall()
    shot_teams = {(match_id, is_home): (count, unique, *values) for match_id, is_home, count, unique, *values in shots}
    by_match = {(match.kickoff.date(), *match.clubs): match for match in matches}
    observations = {}
    source_keys = set()
    diagnostics = Counter(source_finished=len(fixtures))
    for match_id, day, home, away, home_goals, away_goals, valid, shot_count in fixtures:
        clubs = tuple(names[team_name(OPENPLAY_NAMES.get(club, club))] for club in (home, away))
        source_key = (day, *clubs)
        if source_key in source_keys:
            raise ValueError(f"Ambiguous OpenPlay match on {day}")
        source_keys.add(source_key)
        canonical = by_match.get(source_key)
        if canonical is None:
            diagnostics["unmatched_date_and_clubs"] += 1
            continue
        if canonical.goals != (home_goals, away_goals):
            diagnostics["score_conflicts"] += 1
            continue
        records = [shot_teams.get((match_id, side), (0, 0, 0, 0, 0)) for side in (True, False)]
        if not valid or shot_count <= 0 or sum(record[0] for record in records) != shot_count:
            diagnostics["incomplete_events"] += 1
            continue
        if any(count != unique for count, unique, *_ in records):
            diagnostics["duplicate_shots"] += 1
            continue
        observations[canonical.season, canonical.fixture] = tuple(tuple(record[2:]) for record in records)
        diagnostics["accepted"] += 1
    if not observations:
        raise ValueError("There are no verified OpenPlay shot observations to evaluate")
    return observations, dict(diagnostics)


def shot_rows(matches, observations):
    form = defaultdict(lambda: deque(maxlen=5))
    for _, same_day in groupby(matches, key=lambda match: match.kickoff.date()):
        day = list(same_day)
        for match in day:
            row = {"season": match.season, "fixture": match.fixture}
            for side, club in zip(SIDES, match.clubs):
                for i, where in enumerate(("for", "against")):
                    for j, stat in enumerate(SHOT_STATS):
                        row[f"{side}_{stat}_{where}_last5"] = average(item[i][j] for item in form[club])
            yield row
        for match in day:
            values = observations.get((match.season, match.fixture))
            if values is not None:
                for i, club in enumerate(match.clubs):
                    form[club].append((values[i], values[1 - i]))


def run(source, fresh, legacy, matches_path, shots_path, out):
    if out.exists():
        raise FileExistsError(f"Choose an unused experiment directory: {out}")
    matches, names, hashes, _, _, _ = load_combined(source, fresh, legacy)
    shots, diagnostics = read_openplay(matches_path, shots_path, matches, names)
    frame, _ = build_frame(matches)
    frame = frame.merge(pd.DataFrame(shot_rows(matches, shots)), on=["season", "fixture"], validate="one_to_one")
    windows = {}
    columns = (COMBINED_COLUMNS, (*COMBINED_COLUMNS, *ADDED_COLUMNS))
    model_keys = ("logistic_control", "logistic_shots", "xgboost_control", "xgboost_shots")
    all_preds = {key: [] for key in model_keys}
    all_target = []
    for season in WINDOWS:
        train = frame[(frame["season"] >= "2015-16") & (frame["season"] < season)]
        test = frame[frame["season"] == season]
        target = test["target"].to_numpy()
        if len(test) != 380 or train["kickoff"].max() >= test["kickoff"].min():
            raise ValueError("Unexpected OpenPlay evaluation dates")
        preds = {}
        for family in ("logistic", "xgboost"):
            for suffix, features in zip(("control", "shots"), columns):
                model = fit(family, train, features)
                name = f"{family}_{suffix}"
                preds[name] = model.predict_proba(test[list(features)])
                all_preds[name].append(preds[name])
        windows[season] = {
            "train_matches": len(train), "shot_history_known": int(test[list(ADDED_COLUMNS)].notna().all(axis=1).sum()),
            **_window_summary(target, preds),
        }
        all_target.append(target)
    all_target = np.concatenate(all_target)
    pooled = _window_summary(all_target, {key: np.concatenate(value) for key, value in all_preds.items()})
    report = {"source": "OpenPlay data-v0.1.0", "input_sha256": {**hashes, **OPENPLAY_HASHES},
              "import": diagnostics, "windows": windows, "pooled": pooled}
    out.mkdir(parents=True)
    write_json(out / "results.json", report)
    print("OpenPlay import", diagnostics)
    for name, block in {**windows, "pooled": pooled}.items():
        print(name, block["matches"], {key: row["correct"] for key, row in block["models"].items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("source", "fresh", "legacy", "matches-path", "shots-path", "out"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    args = parser.parse_args()
    run(args.source, args.fresh, args.legacy, args.matches_path, args.shots_path, args.out)


if __name__ == "__main__":
    main()
