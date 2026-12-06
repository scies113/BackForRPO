"""Run a saved KR2 candidate on a historical fixture using pre-match features."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from xgboost import XGBClassifier

from docs.KR2.experiments.fpl_data import WARMUP_SEASON, load_matches
from docs.KR2.experiments.fpl_features import B_COLUMNS, C_COLUMNS, FeatureHistory


CLASSES = ("A", "D", "H")
EPSILON = 1e-6


def calibrate_probabilities(probabilities, curves, floor=EPSILON):
    calibrated = np.column_stack([
        np.interp(probabilities[:, i], curve["x"], curve["y"])
        for i, curve in enumerate(curves)
    ])
    empty = calibrated.sum(axis=1) == 0
    calibrated[empty] = probabilities[empty]
    calibrated = np.clip(calibrated, floor, 1.0)
    return calibrated / calibrated.sum(axis=1, keepdims=True)


def predict_fixture(source, artifacts, season, fixture, candidate=None):
    metadata = json.loads((artifacts / "model_meta.json").read_text(encoding="utf-8"))
    candidate = candidate or metadata["selected_on_validation"]
    model_info = metadata["models"][candidate]
    columns = {"B": B_COLUMNS, "C": C_COLUMNS}[candidate]
    if model_info["features"] != list(columns) or metadata["label_order"] != list(CLASSES):
        raise ValueError("Feature or label schema differs from saved model metadata")
    model_path = artifacts / f"model-{candidate.lower()}.ubj"
    if hashlib.sha256(model_path.read_bytes()).hexdigest() != model_info["sha256"]:
        raise ValueError("Saved model checksum mismatch")
    model = XGBClassifier(n_jobs=2)
    model.load_model(model_path)
    if model.feature_names_in_.tolist() != list(columns):
        raise ValueError("Feature schema differs from native XGBoost artifact")

    matches, hashes, _ = load_matches(source)
    if hashes != metadata["input_sha256"]:
        raise ValueError("FPL source differs from the experiment source")
    match = next(
        (row for row in matches if (row.season, row.fixture) == (season, fixture)), None,
    )
    if match is None or match.season == WARMUP_SEASON:
        raise ValueError(f"No experimental fixture: {season}, {fixture}")
    history = FeatureHistory()
    for previous in matches:
        if previous.kickoff >= match.kickoff:
            break
        history.observe(previous)
    lineups = tuple(match.xi(club) for club in match.clubs) if candidate == "C" else None
    features = history.features(match.kickoff, match.clubs, lineups)
    frame = pd.DataFrame([features], columns=list(columns))
    probabilities = model.predict_proba(frame)
    if model_info["calibration"] is not None:
        probabilities = calibrate_probabilities(
            probabilities, model_info["calibration"], metadata["calibration_floor"],
        )
    return {
        "model_version": metadata["model_version"],
        "candidate": candidate,
        "fixture": fixture,
        "season": season,
        "probabilities": dict(zip(CLASSES, probabilities[0].tolist())),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--candidate", choices=("B", "C"))
    args = parser.parse_args()
    print(json.dumps(
        predict_fixture(args.source, args.artifacts, args.season, args.fixture, args.candidate),
        indent=2, allow_nan=False,
    ))


if __name__ == "__main__":
    main()
