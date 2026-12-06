"""Train the combined-history models and write a standalone ML service bundle."""

import argparse
import json
from dataclasses import asdict
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from docs.KR2.data.audit_fpl import SEASONS
from docs.KR2.experiments.combined_data import ALIASES, FRESH_SEASON, load_combined
from docs.KR2.experiments.fpl_data import SOURCE_COMMIT
from docs.KR2.experiments.fpl_features import FeatureHistory
from docs.KR2.experiments.predict_fpl import CLASSES
from docs.KR2.experiments.train_fpl import SEED, measure, xgb_model
from ml_model.team_api import TeamPredictor, file_hash, logistic_probabilities
from ml_model.lineup_features import LINEUP_COLUMNS
from ml_model.team_features import COMBINED_COLUMNS


def build_frame(matches):
    rows = []
    history = FeatureHistory()
    for match in matches:
        xis = tuple(match.xi(club) for club in match.clubs)
        complete_xi = all(len(xi) == 11 for xi in xis) and not xis[0] & xis[1]
        home, away = match.goals
        rows.append({
            "season": match.season, "fixture": match.fixture, "kickoff": match.kickoff,
            "home_code": match.clubs[0], "away_code": match.clubs[1], "has_xi": complete_xi,
            "target": 2 if home > away else int(home == away),
            **history.features(match.kickoff, match.clubs, xis if complete_xi else None),
        })
        history.observe(match)
    return pd.DataFrame(rows), history


def fit(family, frame, columns=COMBINED_COLUMNS):
    if family == "xgboost":
        model = xgb_model(depth=3, trees=100)
    else:
        model = make_pipeline(
            SimpleImputer(strategy="median", keep_empty_features=True, add_indicator=True),
            StandardScaler(),
            LogisticRegression(C=0.1, max_iter=600, random_state=SEED),
        )
    return model.fit(frame[list(columns)], frame["target"])


def _logistic_state(model):
    imputer, scaler, classifier = (step for _, step in model.steps)
    return {
        "median": imputer.statistics_.tolist(), "indicators": imputer.indicator_.features_.tolist(),
        "mean": scaler.mean_.tolist(), "scale": scaler.scale_.tolist(),
        "coef": classifier.coef_.tolist(), "intercept": classifier.intercept_.tolist(),
    }


def _snapshot(history, names, last):
    history.features(last.kickoff + timedelta(days=1), last.clubs)
    retained = {}
    for club, rows in history.team_matches.items():
        home = [match for match in rows if match.home][-5:]
        away = [match for match in rows if not match.home][-5:]
        recent = sorted(set(rows[-5:] + home + away), key=lambda row: row.kickoff)
        retained[club] = [{**asdict(row), "kickoff": row.kickoff.isoformat()} for row in recent]
    return {
        "data_through": last.kickoff.date().isoformat(), "names": names,
        "aliases": {alias: name for alias, name in ALIASES.items() if name in names},
        "elo": history.elo, "history": retained,
    }


def _lineup_snapshot(history, roster, last):
    start = last.kickoff - timedelta(days=28)
    return {
        "data_through": last.kickoff.date().isoformat(), "roster": roster,
        "league_minutes": history.league_minutes, "league_totals": history.league_totals,
        "recent_xis": {
            club: [sorted(xi) for xi in previous] for club, previous in history.recent_xis.items()
        },
        "appearances": {
            player: [[kickoff.isoformat(), row.minutes, row.stats] for i, (kickoff, row) in enumerate(past)
                     if i >= len(past) - 10 or kickoff >= start]
            for player, past in history.player_matches.items()
        },
    }


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def run(source, fresh, legacy, output):
    if output.exists():
        raise FileExistsError(f"Choose an unused experiment directory: {output}")
    matches, names, hashes, imported, fresh_counts, roster = load_combined(source, fresh, legacy)
    frame, history = build_frame(matches)
    short = frame["season"].isin(SEASONS)
    validation = frame[frame["season"] == "2025-26"]
    before_validation = frame["season"] < "2025-26"
    training = frame[frame["season"] < FRESH_SEASON]
    small = training[training["season"].isin(SEASONS)]
    test = frame[frame["season"] == FRESH_SEASON]
    if (len(training), len(small), len(validation), len(test)) != (9790, 1140, 380, 100):
        raise ValueError("Unexpected sample sizes for the frozen experiment")
    outcomes = test["target"]
    valid_features = validation[list(COMBINED_COLUMNS)]
    test_features = test[list(COMBINED_COLUMNS)]
    families = ("xgboost", "logistic")
    validation_metrics = {}
    for family in families:
        for scope, mask in (("short", before_validation & short), ("long", before_validation)):
            fitted = fit(family, frame[mask])
            validation_metrics[f"{scope}_{family}"] = measure(
                validation["target"], fitted.predict_proba(valid_features),
            )

    def validation_order(family):
        entry = validation_metrics[f"long_{family}"]
        return entry["log_loss"], entry["brier"]

    selected = min(families, key=validation_order)
    models = {}
    predictions = {"always_home": np.tile([0.0, 0.0, 1.0], (len(test), 1))}
    for scope, data in (("short", small), ("long", training)):
        frequencies = np.bincount(data["target"], minlength=3) / len(data)
        predictions[f"{scope}_frequencies"] = np.tile(frequencies, (len(test), 1))
        for family in families:
            key = f"{scope}_{family}"
            models[key] = fit(family, data)
            predictions[key] = models[key].predict_proba(test_features)

    valid_xi = test["has_xi"].to_numpy(dtype=bool)
    lineup = fit("xgboost", small[small["has_xi"]], LINEUP_COLUMNS)
    lineup_probabilities = lineup.predict_proba(test.loc[valid_xi, list(LINEUP_COLUMNS)])
    lineups = {
        "train": int(small["has_xi"].sum()), "test": int(valid_xi.sum()),
        "with_xi": measure(outcomes[valid_xi], lineup_probabilities),
        "team_only_same_matches": measure(outcomes[valid_xi], predictions["short_xgboost"][valid_xi]),
    }
    results = {key: measure(outcomes, probs) for key, probs in predictions.items()}
    key = f"long_{selected}"
    passed = (
        results[key]["accuracy"] > results["always_home"]["accuracy"]
        and all(results[key][metric] < results["long_frequencies"][metric] for metric in ("log_loss", "brier"))
    )
    output.mkdir(parents=True)
    xgb_path = output / "xgboost.ubj"
    models["long_xgboost"].save_model(xgb_path)
    lineup.save_model(output / "experimental-xi.ubj")
    logistic = _logistic_state(models["long_logistic"])
    np.testing.assert_allclose(
        logistic_probabilities(test_features, logistic), predictions["long_logistic"], atol=1e-12, rtol=0,
    )
    write_json(output / "logistic.json", logistic)
    write_json(output / "team_context.json", _snapshot(history, names, matches[-1]))
    write_json(output / "lineup_context.json", _lineup_snapshot(history, roster, matches[-1]))
    files = ("xgboost.ubj", "logistic.json", "team_context.json", "experimental-xi.ubj", "lineup_context.json")
    write_json(output / "model_meta.json", {
        "model_version": "v2.0-combined.1", "family": selected, "features": COMBINED_COLUMNS,
        "label_order": CLASSES, "training_matches": len(training),
        "training_from": training["kickoff"].min().date().isoformat(),
        "training_through": training["kickoff"].max().date().isoformat(),
        "data_through": matches[-1].kickoff.date().isoformat(),
        "artifact_sha256": {name: file_hash(output / name) for name in files},
        "source_commit": SOURCE_COMMIT, "input_sha256": hashes, "passed_independent_gate": passed,
        "selection_metrics": validation_metrics[f"long_{selected}"], "test_metrics": results[key],
        "experimental_xi_features": LINEUP_COLUMNS,
        "experimental_xi_version": "v2.0-combined.1-xi",
        "dependencies": {name: version(name) for name in ("xgboost-cpu", "numpy", "pandas", "scikit-learn")},
    })
    runtime = TeamPredictor(output)
    for row in range(5):
        np.testing.assert_allclose(
            runtime.predict_values(test_features.iloc[[row]]), predictions[key][row], atol=1e-7, rtol=0,
        )
    report = {
        "import": imported, "fresh_player_import": fresh_counts, "source_commit": SOURCE_COMMIT,
        "train_long": len(training), "train_short": len(small), "validation_count": len(validation),
        "test_count": len(test), "test_first_day": test["kickoff"].min().date().isoformat(),
        "test_last_day": test["kickoff"].max().date().isoformat(),
        "test_outcomes": dict(zip(CLASSES, np.bincount(outcomes, minlength=3).tolist())),
        "selected_family": selected, "passed_independent_gate": passed, "validation": validation_metrics,
        "test": results, "lineups": lineups,
    }
    write_json(output / "results.json", report)
    names_by_code = {code: name for name, code in names.items()}
    export = test[["season", "fixture", "target"]].copy()
    export["date"] = test["kickoff"].dt.date
    export["home_team"] = test["home_code"].map(names_by_code)
    export["away_team"] = test["away_code"].map(names_by_code)
    for model, probs in predictions.items():
        for i, label in enumerate(CLASSES):
            export[f"{model}_{label}"] = probs[:, i]
    export.to_csv(output / "test_predictions.csv", index=False)
    print(json.dumps(report, indent=2, allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("source", "fresh", "legacy", "output"):
        parser.add_argument(f"--{flag}", type=Path, required=True)
    args = parser.parse_args()
    run(args.source, args.fresh, args.legacy, args.output)


if __name__ == "__main__":
    main()
