"""Select a 1X2 model on earlier seasons and evaluate it on later fixtures."""

import argparse
import json
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path

import numpy as np
from scipy.stats import skellam
from sklearn.impute import SimpleImputer
from sklearn.linear_model import PoissonRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from docs.KR2.data.audit_fpl import read_csv
from docs.KR2.experiments.combined_data import FRESH_SEASON, day_key, load_combined
from docs.KR2.experiments.fpl_data import Match
from docs.KR2.experiments.train_combined import build_frame, fit, write_json
from docs.KR2.experiments.train_fpl import measure
from ml_model.team_features import COMBINED_COLUMNS


DEVELOPMENT = ("2020-21", "2021-22", "2022-23", "2023-24")
EVALUATION = ("2024-25", "2025-26", FRESH_SEASON)
DEPTHS = (None, 8, 4)
RHOS = (0.0, -0.05, -0.10)
EXTERNAL_SOURCE = "https://fantasy.premierleague.com/api/fixtures/"
EXTERNAL_SHA256 = "3800ba855b35f6f043c888c83129834f009d56e3ec76d24c21d6112ed6231b8d"
EXTERNAL_START = date(2026, 11, 9)
EXTERNAL_END = date(2026, 11, 27)


@dataclass(frozen=True)
class Candidate:
    family: str
    depth: int | None
    rho: float = 0

    @property
    def name(self):
        years = f"{self.depth}y" if self.depth is not None else "all"
        suffix = f"_rho{self.rho:g}" if self.rho else ""
        return f"{self.family}_{years}{suffix}"


CANDIDATES = tuple(
    candidate
    for depth in DEPTHS
    for candidate in (
        Candidate("logistic", depth), Candidate("xgboost", depth),
        *(Candidate("poisson", depth, rho) for rho in RHOS), Candidate("blend", depth),
    )
)
CONTROL = Candidate("logistic", None)


def score_probabilities(home, away, rho=0):
    probs = np.column_stack((
        skellam.cdf(-1, home, away), skellam.pmf(0, home, away), skellam.sf(0, home, away),
    ))
    rho = np.clip(rho, -0.99 / np.maximum(home, away),
                  np.minimum(0.99, 0.99 / (home * away)))
    adjustment = rho * home * away * np.exp(-home - away)
    return probs + np.column_stack((adjustment, -2 * adjustment, adjustment))


def fit_rates(train, labels, test):
    rates = []
    for side in range(2):
        model = make_pipeline(
            SimpleImputer(strategy="median", keep_empty_features=True),
            StandardScaler(),
            PoissonRegressor(alpha=1.0, max_iter=300),
        )
        model.fit(train, labels[:, side])
        rates.append(model.predict(test))
    return rates


def window_predictions(frame, scores, training_through, evaluation, candidates):
    features = list(COMBINED_COLUMNS)
    test = frame.loc[evaluation, features]
    selection = {}
    by_depth = {}
    for candidate in candidates:
        by_depth.setdefault(candidate.depth, []).append(candidate)
    for depth, members in by_depth.items():
        train = frame["season"] < training_through
        if depth is not None:
            min_year = int(training_through[:4]) - depth
            train &= frame["season"].str[:4].astype(int) >= min_year
        if frame.loc[train, "kickoff"].max() >= frame.loc[evaluation, "kickoff"].min():
            raise ValueError("Training dates overlap the evaluated period")
        required = {candidate.family for candidate in members}
        if "blend" in required:
            required.update(("logistic", "xgboost", "poisson"))
        predictions = {
            family: fit(family, frame[train]).predict_proba(test)
            for family in ("logistic", "xgboost") if family in required
        }
        if "poisson" in required:
            home, away = fit_rates(frame.loc[train, features], scores[train], test)
            predictions["poisson"] = score_probabilities(home, away)
        if "blend" in required:
            predictions["blend"] = np.mean(list(predictions.values()), axis=0)
        for candidate in members:
            selection[candidate.name] = (
                score_probabilities(home, away, candidate.rho) if candidate.rho else predictions[candidate.family]
            )
    return selection


def _goals_frame(matches):
    frame, _ = build_frame(matches)
    return frame, np.asarray([match.goals for match in matches])


def _window_summary(target, models):
    result = {}
    for name, predictions in models.items():
        row = measure(target, predictions)
        row["correct"] = int((predictions.argmax(axis=1) == target).sum())
        result[name] = row
    return {"matches": len(target), "models": result}


def evaluate_windows(frame, scores, windows, candidates):
    pooled = {candidate.name: [] for candidate in candidates}
    pooled["always_home"] = []
    actual, reports = [], {}
    for season in windows:
        test = frame["season"] == season
        target = frame.loc[test, "target"].to_numpy()
        predicted = window_predictions(frame, scores, season, test, candidates)
        predicted["always_home"] = np.tile([0, 0, 1], (len(target), 1))
        reports[season] = _window_summary(target, predicted)
        for name, values in predicted.items():
            pooled[name].append(values)
        actual.append(target)
    reports["pooled"] = _window_summary(
        np.concatenate(actual), {name: np.concatenate(values) for name, values in pooled.items()},
    )
    return reports


def external_matches(path, fresh, history):
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != EXTERNAL_SHA256:
        raise ValueError("Official FPL file does not match the fixed snapshot")
    source = json.loads(raw)
    if not isinstance(source, list) or len(source) != 380:
        raise ValueError("Unexpected official FPL calendar")
    _, team_rows = read_csv(fresh / "data" / FRESH_SEASON / "teams.csv")
    teams = {row["id"]: row["code"] for row in team_rows}
    previous = {
        (match.kickoff.date(), *match.clubs): match.goals
        for match in history if match.season == FRESH_SEASON
    }
    external = []
    overlap = set()
    keys = set()
    for fixture in source:
        if not fixture["finished"]:
            continue
        day = date.fromisoformat(fixture["kickoff_time"][:10])
        if day > EXTERNAL_END:
            continue
        full_time = (fixture["team_h_score"], fixture["team_a_score"])
        if any(type(goal) is not int or goal < 0 for goal in full_time):
            raise ValueError(f"Invalid official FPL score on {day}")
        clubs = tuple(teams[str(fixture[side])] for side in ("team_h", "team_a"))
        key = (day, *clubs)
        goals = tuple(full_time)
        if key in keys or clubs[0] == clubs[1]:
            raise ValueError(f"Ambiguous official FPL match: {key}")
        keys.add(key)
        if day < EXTERNAL_START:
            if previous.get(key) != goals:
                raise ValueError(f"Official FPL score disagrees with the archived snapshot: {key}")
            overlap.add(key)
            continue
        external.append(Match(
            FRESH_SEASON, f"external-{len(external) + 1}", day_key(day), clubs, goals, (0, 0), (0, 0),
        ))
    if len(overlap) != len(previous) or not external:
        raise ValueError(f"Incomplete verification against FPL: {len(overlap)}/{len(previous)}")
    return sorted(external, key=lambda entry: entry.kickoff), digest, len(overlap)


def run(source, fresh, legacy, external, out):
    if out.exists():
        raise FileExistsError(f"Choose an unused experiment directory: {out}")
    matches, names, hashes, _, _, _ = load_combined(source, fresh, legacy)
    frame, scores = _goals_frame(matches)
    development = evaluate_windows(frame, scores, DEVELOPMENT, CANDIDATES)
    ranking = development["pooled"]["models"]

    def rank(candidate):
        row = ranking[candidate.name]
        return -row["correct"], row["log_loss"], row["brier"]

    selected = min(CANDIDATES, key=rank)
    compare = tuple(dict.fromkeys((selected, CONTROL, Candidate("xgboost", None), Candidate("poisson", None))))
    evaluation = evaluate_windows(frame, scores, EVALUATION, compare)

    outside, digest, overlap = external_matches(external, fresh, matches)
    outside_frame, outside_scores = _goals_frame([*matches, *outside])
    subset = outside_frame["fixture"].str.startswith("external-")
    target = outside_frame.loc[subset, "target"].to_numpy()
    probabilities = window_predictions(outside_frame, outside_scores, FRESH_SEASON, subset, compare)
    probabilities["always_home"] = np.tile([0, 0, 1], (len(target), 1))
    external_report = _window_summary(target, probabilities)
    external_report.update({
        "source": EXTERNAL_SOURCE, "sha256": digest, "fpl_verified_matches": overlap,
        "from": outside[0].kickoff.date().isoformat(), "through": outside[-1].kickoff.date().isoformat(),
    })
    report = {
        "target_accuracy": 0.50, "feature_count": len(COMBINED_COLUMNS), "chosen_on_development": selected.name,
        "input_sha256": hashes, "development": development, "retrospective": evaluation,
        "external": external_report,
    }
    out.mkdir(parents=True)
    write_json(out / "results.json", report)
    names_by_code = {code: name for name, code in names.items()}
    rows = outside_frame.loc[subset, ["kickoff", "home_code", "away_code", "target"]].copy()
    rows["home_team"] = rows.pop("home_code").map(names_by_code)
    rows["away_team"] = rows.pop("away_code").map(names_by_code)
    for model, values in probabilities.items():
        for i, outcome in enumerate("ADH"):
            rows[f"{model}_{outcome}"] = values[:, i]
    rows.to_csv(out / "external-predictions.csv", index=False)
    print(f"Chosen on development: {selected.name}")
    for name, block in {**evaluation, "external": external_report}.items():
        print(name, block["matches"], {model: row["correct"] for model, row in block["models"].items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("source", "fresh", "legacy", "external", "out"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    args = parser.parse_args()
    run(args.source, args.fresh, args.legacy, args.external, args.out)


if __name__ == "__main__":
    main()
