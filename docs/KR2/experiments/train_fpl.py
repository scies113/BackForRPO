"""Train and evaluate an isolated KR2 model on the audited EPL seasons."""

import argparse
import hashlib
import json
from datetime import date
from importlib.metadata import version
from itertools import product
from pathlib import Path
from platform import python_version

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from docs.KR2.experiments.fpl_data import SOURCE_COMMIT, load_matches
from docs.KR2.experiments.fpl_features import (
    A_COLUMNS, B_COLUMNS, C_COLUMNS, HISTORY_LAG, PREDICTION_LEAD, match_rows,
)
from docs.KR2.experiments.predict_fpl import CLASSES, EPSILON, calibrate_probabilities
from ml_model.model import FootballPredictionModel


SEED = 42
GRID = tuple(product((2, 3), (100, 180)))
WINDOWS = (
    ("2024-01-01", "2024-08-01"),
    ("2024-08-01", "2025-01-01"),
    ("2025-01-01", "2025-03-01"),
)


def threshold(value):
    return pd.Timestamp(value, tz="UTC")


def split_data(frame):
    tune, calibrate, select, test = map(threshold, (
        "2025-01-01", "2025-03-01", "2025-05-01", "2025-08-01",
    ))
    kickoff = frame["kickoff"]
    splits = {
        "train": frame[kickoff < tune],
        "tune": frame[(kickoff >= tune) & (kickoff < calibrate)],
        "calibrate": frame[(kickoff >= calibrate) & (kickoff < select)],
        "select": frame[(kickoff >= select) & (kickoff < test)],
        "test": frame[kickoff >= test],
    }
    expected = (568, 83, 68, 41, 380)
    actual = tuple(len(part) for part in splits.values())
    if actual != expected:
        raise ValueError(f"Unexpected match counts in experiment splits: {actual} != {expected}")
    return splits


def measure(target, probs):
    target = np.asarray(target, dtype=int)
    if (
        probs.shape != (len(target), len(CLASSES))
        or not np.isfinite(probs).all()
        or np.any(probs < 0)
        or not np.allclose(probs.sum(axis=1), 1.0, atol=1e-6)
    ):
        raise ValueError("Expected three finite probabilities that sum to one for each match")
    predicted = probs.argmax(axis=1)
    assigned = probs[np.arange(len(target)), target]
    return {
        "accuracy": float(np.mean(predicted == target)),
        "log_loss": float(-np.log(assigned).mean()) if np.all(assigned > 0) else None,
        "brier": float(np.mean(np.square(probs - np.eye(len(CLASSES))[target]).sum(axis=1))),
        "confusion": confusion_matrix(target, predicted, labels=range(len(CLASSES))).tolist(),
    }


def xgb_model(depth, trees):
    return XGBClassifier(
        objective="multi:softprob", n_jobs=2, random_state=SEED, tree_method="hist",
        max_depth=depth, n_estimators=trees, learning_rate=0.035, min_child_weight=8,
        reg_lambda=5,
    )


def fit_xgb(train, tune, columns):
    scores = []
    models = []
    for depth, trees in GRID:
        model = xgb_model(depth, trees)
        model.fit(train[list(columns)], train["target"])
        probabilities = model.predict_proba(tune[list(columns)])
        metrics = measure(tune["target"], probabilities)
        scores.append({"depth": depth, "trees": trees, "log_loss": metrics["log_loss"]})
        models.append(model)
    winner = min(range(len(scores)), key=lambda i: scores[i]["log_loss"])
    return models[winner], scores[winner], scores


def fit_calibration(target, probabilities):
    curves = []
    for index in range(len(CLASSES)):
        fitted = IsotonicRegression(out_of_bounds="clip").fit(
            probabilities[:, index], (target == index).astype(int)
        )
        curves.append({"x": fitted.X_thresholds_.tolist(), "y": fitted.y_thresholds_.tolist()})
    return curves


def fit_models(splits):
    train, tune = splits["train"], splits["tune"]
    previous = FootballPredictionModel()
    previous.model.set_params(n_jobs=2)
    previous.train(train[list(A_COLUMNS)], train["target"])
    team, team_config, team_grid = fit_xgb(train, tune, B_COLUMNS)
    lineup, lineup_config, lineup_grid = fit_xgb(train, tune, C_COLUMNS)
    linear = make_pipeline(
        SimpleImputer(strategy="median", keep_empty_features=True, add_indicator=True),
        StandardScaler(),
        LogisticRegression(C=0.1, max_iter=600, random_state=SEED),
    )
    linear.fit(train[list(B_COLUMNS)], train["target"])
    models = {
        "A": (previous.model, A_COLUMNS),
        "B": (team, B_COLUMNS), "C": (lineup, C_COLUMNS),
        "logistic_team": (linear, B_COLUMNS),
    }
    return models, {"B": team_config, "C": lineup_config}, {"B": team_grid, "C": lineup_grid}


def decide_on_validation(models, splits):
    calibration, selection = splits["calibrate"], splits["select"]
    decisions = {}
    for name, (model, columns) in models.items():
        fitting_probs = model.predict_proba(calibration[list(columns)])
        curves = fit_calibration(calibration["target"], fitting_probs)
        raw = model.predict_proba(selection[list(columns)])
        before = measure(selection["target"], raw)
        after = measure(selection["target"], calibrate_probabilities(raw, curves))
        use_calibration = all(after[key] < before[key] for key in ("brier", "log_loss"))
        decisions[name] = {
            "select_raw": before, "select_calibrated": after,
            "use_calibration": use_calibration, "curves": curves,
        }

    def selection_score(name):
        entry = decisions[name]
        metrics = entry["select_calibrated" if entry["use_calibration"] else "select_raw"]
        return metrics["log_loss"], metrics["brier"]

    return decisions, min(("B", "C"), key=selection_score)


def walk_forward(frame):
    results = []
    dates = frame["kickoff"]
    for start, stop in WINDOWS:
        training = frame[dates < threshold(start)]
        validation = frame[(dates >= threshold(start)) & (dates < threshold(stop))]
        result = {"from": start, "until_exclusive": stop, "train": len(training), "matches": len(validation)}
        for name, columns in (("B", B_COLUMNS), ("C", C_COLUMNS)):
            columns = list(columns)
            model = xgb_model(*GRID[0])
            model.fit(training[columns], training["target"])
            result[name] = measure(validation["target"], model.predict_proba(validation[columns]))
        results.append(result)
    return results


def evaluate_test(splits, models, decisions, selected):
    test = splits["test"]
    historical = np.bincount(splits["train"]["target"], minlength=len(CLASSES))
    historical = historical / historical.sum()
    predictions = {
        "always_home": np.tile([0.0, 0.0, 1.0], (len(test), 1)),
        "historical_frequencies": np.tile(historical, (len(test), 1)),
    }
    test_calibration = {}
    for name, (model, columns) in models.items():
        raw = model.predict_proba(test[list(columns)])
        calibrated = calibrate_probabilities(raw, decisions[name]["curves"])
        test_calibration[name] = {
            "raw": measure(test["target"], raw),
            "isotonic": measure(test["target"], calibrated),
        }
        predictions[name] = calibrated if decisions[name]["use_calibration"] else raw
    metrics = {name: measure(test["target"], probs) for name, probs in predictions.items()}
    win = metrics[selected]
    passed = win["accuracy"] > metrics["always_home"]["accuracy"] and all(
        win[metric] < metrics[baseline][metric]
        for baseline in ("A", "historical_frequencies") for metric in ("log_loss", "brier")
    )
    return metrics, test_calibration, predictions, passed


def describe_split(split):
    return {
        "matches": len(split),
        "first": split["kickoff"].min().isoformat(),
        "last": split["kickoff"].max().isoformat(),
        "outcomes": dict(zip(CLASSES, np.bincount(split["target"], minlength=len(CLASSES)).tolist())),
    }


def _write_json(path, content):
    path.write_text(json.dumps(content, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def run(source, output):
    if output.exists():
        raise FileExistsError(f"Choose an unused experiment output directory: {output}")
    matches, hashes, imported = load_matches(source)
    frame = pd.DataFrame(match_rows(matches))
    if frame.duplicated(["season", "fixture"]).any():
        raise ValueError("Duplicate matches in the feature dataset")
    splits = split_data(frame)
    stability = walk_forward(frame)
    models, configs, grids = fit_models(splits)
    decisions, selected = decide_on_validation(models, splits)
    metrics, test_calibration, predictions, passed = evaluate_test(splits, models, decisions, selected)

    output.mkdir(parents=True)
    feature_path = output / "matches_features.csv"
    frame.to_csv(feature_path, index=False)
    test = splits["test"]
    columns = {}
    for name, probabilities in predictions.items():
        columns.update({f"{name}_{label}": probabilities[:, i] for i, label in enumerate(CLASSES)})
    pd.concat([
        test[["season", "fixture", "kickoff", "target"]].reset_index(drop=True), pd.DataFrame(columns),
    ], axis=1).to_csv(output / "test_predictions.csv", index=False)

    files = {}
    for name in ("B", "C"):
        model, cols = models[name]
        filename = f"model-{name.lower()}.ubj"
        path = output / filename
        model.save_model(path)
        restored = XGBClassifier(n_jobs=2)
        restored.load_model(path)
        sample = test[list(cols)].head()
        np.testing.assert_array_equal(model.predict_proba(sample), restored.predict_proba(sample))
        files[name] = {
            "file": filename, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "features": list(cols), "calibration": decisions[name]["curves"] if decisions[name]["use_calibration"] else None,
            "xgboost": configs[name],
        }

    details = {
        "source_commit": SOURCE_COMMIT, "input_sha256": hashes, "import": imported,
        "derived_dataset_sha256": hashlib.sha256(feature_path.read_bytes()).hexdigest(),
        "seed": SEED, "label_order": CLASSES, "calibration_floor": EPSILON,
        "splits": {key: describe_split(value) for key, value in splits.items()}, "tuning": grids,
        "walk_forward": stability,
        "validation": {
            name: {key: value for key, value in decision.items() if key != "curves"}
            for name, decision in decisions.items()
        },
        "test": metrics, "test_calibration": test_calibration, "selected_on_validation": selected,
        "passed_improvement_gate": passed,
        "packages": {name: version(name) for name in ("xgboost-cpu", "numpy", "pandas", "scikit-learn")},
        "python": python_version(),
    }
    _write_json(output / "results.json", details)
    _write_json(output / "model_meta.json", {
        "model_version": "v2.0-fpl-experiment.1", "status": "offline_experiment",
        "trained_on": date.today().isoformat(), "selected_on_validation": selected,
        "passed_improvement_gate": passed, "models": files, "source_commit": SOURCE_COMMIT,
        "input_sha256": hashes, "derived_dataset_sha256": details["derived_dataset_sha256"],
        "splits": details["splits"], "selected_test_metrics": metrics[selected], "label_order": CLASSES,
        "lead_minutes": PREDICTION_LEAD.total_seconds() / 60,
        "availability_lag_hours": HISTORY_LAG.total_seconds() / 3600, "calibration_floor": EPSILON,
        "feature_module": "docs.KR2.experiments.fpl_features.FeatureHistory",
    })
    print(json.dumps({
        "selected": selected, "passed_improvement_gate": passed,
        "test": {name: {key: value for key, value in m.items() if key != "confusion"} for name, m in metrics.items()},
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.source, args.output)


if __name__ == "__main__":
    main()
