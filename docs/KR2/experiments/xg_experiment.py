"""Measure whether historical team xG and starting XIs improve 1X2 accuracy."""

import argparse
import json
from collections import defaultdict, deque
from itertools import groupby
from math import fsum
from pathlib import Path

import numpy as np
import pandas as pd

from docs.KR2.data.audit_fpl import SEASONS
from docs.KR2.experiments.combined_data import FRESH_SEASON, load_combined
from docs.KR2.experiments.fpl_data import SOURCE_COMMIT
from docs.KR2.experiments.train_combined import build_frame, fit
from docs.KR2.experiments.train_fpl import SEED, measure
from ml_model.lineup_features import LINEUP_COLUMNS, PLAYER_FIELDS
from ml_model.team_features import COMBINED_COLUMNS, SIDES, average


XG = PLAYER_FIELDS.index("expected_goals")
COLUMNS = ("xg_last5", "xga_last5", "venue_xg_last5", "venue_xga_last5", "xg_games_seen")
XG_COLUMNS = tuple(f"{side}_{column}" for side in SIDES for column in COLUMNS)
VARIANTS = {
    "A": COMBINED_COLUMNS,
    "B": (*COMBINED_COLUMNS, *XG_COLUMNS),
    "C": (*LINEUP_COLUMNS, *XG_COLUMNS),
}
FAMILIES = ("logistic", "xgboost")
WINDOWS = (*SEASONS[1:], FRESH_SEASON)


def match_xg(match):
    values = {club: [] for club in match.clubs}
    for row in match.appearances:
        if row.minutes > 0:
            values[row.club].append(row.stats[XG])
    xis = tuple(match.xi(club) for club in match.clubs)
    if all(len(xi) == 11 for xi in xis) and not xis[0] & xis[1] and all(values.values()):
        return tuple(fsum(values[club]) for club in match.clubs)
    return None


def team_xg_rows(matches):
    overall = defaultdict(lambda: deque(maxlen=5))
    venue = defaultdict(lambda: deque(maxlen=5))
    for _, day in groupby(matches, key=lambda match: match.kickoff.date()):
        daily = list(day)
        for match in daily:
            features = {}
            for i, (side, club) in enumerate(zip(SIDES, match.clubs)):
                past = overall[club]
                at_venue = venue[club, i]
                values = (
                    average(xg for xg, _ in past), average(xga for _, xga in past),
                    average(xg for xg, _ in at_venue), average(xga for _, xga in at_venue),
                    len(past),
                )
                features.update({f"{side}_{key}": value for key, value in zip(COLUMNS, values)})
            yield {"season": match.season, "fixture": match.fixture, **features}
        for match in daily:
            xg = match_xg(match)
            if xg is not None:
                for i, club in enumerate(match.clubs):
                    result = (xg[i], xg[1 - i])
                    overall[club].append(result)
                    venue[club, i].append(result)


def paired_metrics(target, predictions):
    metrics = {name: measure(target, values) for name, values in predictions.items()}
    correct = {name: values.argmax(axis=1) == target for name, values in predictions.items()}
    for name, mask in correct.items():
        metrics[name]["correct"] = int(mask.sum())
    paired = {}
    for base, new in (("A", "B"), ("B", "C"), ("A", "C")):
        gained = int((~correct[base] & correct[new]).sum())
        lost = int((correct[base] & ~correct[new]).sum())
        paired[f"{base}_to_{new}"] = {"gained": gained, "lost": lost, "net": gained - lost}
    return {"matches": len(target), "models": metrics, "paired": paired}


def run(source, fresh, legacy, out):
    if out.exists():
        raise FileExistsError(f"Choose an unused experiment directory: {out}")
    matches, _, hashes, _, _, _ = load_combined(source, fresh, legacy)
    frame, _ = build_frame(matches)
    data = frame.merge(pd.DataFrame(team_xg_rows(matches)), on=["season", "fixture"], validate="one_to_one")
    data = data[data["season"].isin((*SEASONS, FRESH_SEASON))]
    if len(data) != 1240 or not data["has_xi"].all():
        raise ValueError("The three variants must have the same 1,240 eligible matches")
    if sum(match_xg(match) is not None for match in matches) != len(data):
        raise ValueError("Historical xG input coverage differs from the frozen protocol")
    results = {family: {"windows": {}} for family in FAMILIES}
    predictions = {family: {name: [] for name in VARIANTS} for family in FAMILIES}
    targets = []
    for season, expected in zip(WINDOWS, (380, 380, 100)):
        train = data[data["season"] < season]
        test = data[data["season"] == season]
        if len(test) != expected or train["kickoff"].max() >= test["kickoff"].min():
            raise ValueError(f"Unexpected chronological split: {season}")
        target = test["target"].to_numpy()
        targets.append(target)
        for family in FAMILIES:
            window = {}
            for name, columns in VARIANTS.items():
                model = fit(family, train, columns)
                window[name] = model.predict_proba(test[list(columns)])
                predictions[family][name].append(window[name])
            results[family]["windows"][season] = {
                "train": len(train), **paired_metrics(target, window),
            }
    for family in FAMILIES:
        results[family]["pooled"] = paired_metrics(
            np.concatenate(targets),
            {name: np.concatenate(values) for name, values in predictions[family].items()},
        )
    metrics = {
        "source_commit": SOURCE_COMMIT, "input_sha256": hashes, "seed": SEED,
        "protocol": "retrospective", "feature_counts": {name: len(columns) for name, columns in VARIANTS.items()},
        "families": results,
    }
    out.mkdir(parents=True)
    (out / "results.json").write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    for family, result in results.items():
        for name, entry in {**result["windows"], "pooled": result["pooled"]}.items():
            print(f"{family:8} {name}: {entry['matches']} matches",
                  ", ".join(f"{key}={row['correct']}" for key, row in entry["models"].items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("source", "fresh", "legacy", "out"):
        parser.add_argument(f"--{flag}", required=True, type=Path)
    args = parser.parse_args()
    run(args.source, args.fresh, args.legacy, args.out)


if __name__ == "__main__":
    main()
