"""Serve the combined-history predictor through the existing 1X2 HTTP contract."""

import argparse
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from scipy.special import softmax
from xgboost import XGBClassifier

if __package__:
    from .lineup_features import LINEUP_COLUMNS, lineup_context
    from .team_features import COMBINED_COLUMNS, PREDICTION_LEAD, TeamMatch, match_context, team_context
else:
    from lineup_features import LINEUP_COLUMNS, lineup_context
    from team_features import COMBINED_COLUMNS, PREDICTION_LEAD, TeamMatch, match_context, team_context


class MatchRequest(BaseModel):
    home_team: str
    away_team: str
    match_date: date | None = None


class LineupRequest(MatchRequest):
    home_xi: list[str] = Field(min_length=11, max_length=11)
    away_xi: list[str] = Field(min_length=11, max_length=11)


class MatchResponse(BaseModel):
    home_win_prob: float
    draw_prob: float
    away_win_prob: float
    model_version: str


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def logistic_probabilities(values, model):
    values = np.asarray(values, dtype=float)
    missing = np.isnan(values)
    filled = np.where(missing, model["median"], values)
    extended = np.column_stack([filled, missing[:, model["indicators"]]])
    scaled = (extended - model["mean"]) / model["scale"]
    logits = scaled @ np.asarray(model["coef"]).T + model["intercept"]
    return softmax(logits, axis=1)


def _checked(bundle, meta, filename):
    path = bundle / filename
    if file_hash(path) != meta["artifact_sha256"][filename]:
        raise ValueError(f"Invalid model bundle checksum: {filename}")
    return path


def _response(result, version):
    if (
        result.shape != (1, 3) or not np.isfinite(result).all()
        or (result < 0).any() or not np.isclose(result.sum(), 1.0, atol=1e-6)
    ):
        raise ValueError("Model returned invalid 1X2 probabilities")
    away, draw, home = map(float, result[0])
    return MatchResponse(away_win_prob=away, draw_prob=draw, home_win_prob=home, model_version=version)


class LineupPredictor:
    def __init__(self, bundle, meta):
        path = _checked(bundle, meta, "lineup_context.json")
        state = json.loads(path.read_text(encoding="utf-8"))
        if meta["experimental_xi_features"] != list(LINEUP_COLUMNS) or state["data_through"] != meta["data_through"]:
            raise ValueError("Incompatible lineup snapshot or feature schema")
        self.version = meta["experimental_xi_version"]
        self.roster = state["roster"]
        self.league_minutes = state["league_minutes"]
        self.league_totals = state["league_totals"]
        self.recent_xis = {club: tuple(map(frozenset, xis)) for club, xis in state["recent_xis"].items()}
        self.history = {
            player: tuple(
                (datetime.fromisoformat(kickoff), SimpleNamespace(minutes=minutes, stats=stats))
                for kickoff, minutes, stats in rows
            )
            for player, rows in state["appearances"].items()
        }
        self.model = XGBClassifier(n_jobs=2)
        self.model.load_model(_checked(bundle, meta, "experimental-xi.ubj"))
        if self.model.feature_names_in_.tolist() != list(LINEUP_COLUMNS):
            raise ValueError("Incompatible lineup XGBoost feature order")

    def squad(self, club):
        return [
            {"id": player, "name": row["name"], "position": row["position"]}
            for player, row in sorted(self.roster.items(), key=lambda entry: (entry[1]["name"], entry[0]))
            if row["team_code"] == club
        ]

    def add_features(self, features, club, players, side, cutoff):
        xi = frozenset(players)
        if len(xi) != 11 or any(self.roster.get(player, {}).get("team_code") != club for player in xi):
            raise HTTPException(status_code=400, detail="В XI нужны 11 разных игроков заявленного клуба")
        context = lineup_context(
            xi, self.history, self.recent_xis.get(club, ()), self.league_minutes, self.league_totals, cutoff,
        )
        features.update({f"{side}_{name}": value for name, value in context.items()})


class TeamPredictor:
    def __init__(self, bundle):
        meta = json.loads((bundle / "model_meta.json").read_text(encoding="utf-8"))
        if meta["features"] != list(COMBINED_COLUMNS) or meta["label_order"] != ["A", "D", "H"]:
            raise ValueError("Incompatible team model schema")
        context = _checked(bundle, meta, "team_context.json")
        snapshot = json.loads(context.read_text(encoding="utf-8"))
        if meta["data_through"] != snapshot["data_through"]:
            raise ValueError("Team snapshot cutoff differs from model metadata")
        self.data_through = date.fromisoformat(meta["data_through"])
        self.version = meta["model_version"]
        self.names = snapshot["names"]
        self.aliases = snapshot["aliases"]
        self.elo = snapshot["elo"]
        self.history = {
            club: tuple(
                TeamMatch(datetime.fromisoformat(row["kickoff"]), row["home"], row["goals_for"],
                          row["goals_against"], row["yellows"], row["reds"])
                for row in matches
            )
            for club, matches in snapshot["history"].items()
        }
        if meta["family"] == "logistic":
            path = _checked(bundle, meta, "logistic.json")
            state = json.loads(path.read_text(encoding="utf-8"))
            self.probabilities = lambda frame: logistic_probabilities(frame, state)
        elif meta["family"] == "xgboost":
            model = XGBClassifier(n_jobs=2)
            model.load_model(_checked(bundle, meta, "xgboost.ubj"))
            if model.feature_names_in_.tolist() != list(COMBINED_COLUMNS):
                raise ValueError("Incompatible XGBoost feature order")
            self.probabilities = model.predict_proba
        else:
            raise ValueError("Unknown team model family")
        self.lineup_model = LineupPredictor(bundle, meta)
        empty = pd.DataFrame([dict.fromkeys(COMBINED_COLUMNS, float("nan"))])
        _response(self.probabilities(empty), self.version)

    def predict_values(self, frame):
        return self.probabilities(frame)[0]

    def team_code(self, name):
        canonical = self.aliases.get(name, name)
        if canonical not in self.names:
            raise HTTPException(status_code=400, detail=f"Неизвестная команда: {name}")
        return self.names[canonical]

    def match_features(self, request):
        when = request.match_date or datetime.now(timezone.utc).date()
        if when <= self.data_through:
            raise HTTPException(status_code=400, detail="Дата матча должна быть позже даты снимка модели")
        kickoff = datetime.combine(when, time(12), timezone.utc)
        home = self.team_code(request.home_team)
        away = self.team_code(request.away_team)
        if home == away:
            raise HTTPException(status_code=400, detail="Команды матча должны различаться")
        contexts = (
            team_context(club, self.history.get(club, ()), self.elo.get(club, 1500.0), site, kickoff)
            for club, site in ((home, True), (away, False))
        )
        return home, away, kickoff, match_context(*contexts)

    def predict(self, request):
        _, _, _, features = self.match_features(request)
        frame = pd.DataFrame([features], columns=list(COMBINED_COLUMNS))
        return _response(self.probabilities(frame), self.version)

    def predict_lineup(self, request):
        home, away, kickoff, features = self.match_features(request)
        cutoff = kickoff - PREDICTION_LEAD
        lineup = self.lineup_model
        lineup.add_features(features, home, request.home_xi, "home", cutoff)
        lineup.add_features(features, away, request.away_xi, "away", cutoff)
        frame = pd.DataFrame([features], columns=list(LINEUP_COLUMNS))
        return _response(lineup.model.predict_proba(frame), lineup.version)


def create_app(bundle):
    @asynccontextmanager
    async def lifespan(app):
        app.state.predictor = TeamPredictor(bundle)
        yield

    app = FastAPI(title="Football Prediction API", lifespan=lifespan)

    @app.get("/health")
    def health():
        model = app.state.predictor
        return {"status": "ok", "model_loaded": True, "model_version": model.version,
                "data_through": model.data_through.isoformat(), "experimental_xi": model.lineup_model.version}

    @app.get("/teams")
    def teams():
        return {"teams": sorted(app.state.predictor.names)}

    @app.get("/teams/{name}/players")
    def players(name: str):
        predictor = app.state.predictor
        return {"data_through": predictor.data_through.isoformat(),
                "players": predictor.lineup_model.squad(predictor.team_code(name))}

    @app.post("/predict", response_model=MatchResponse)
    def predict(request: MatchRequest):
        return app.state.predictor.predict(request)

    @app.post("/predict/lineup", response_model=MatchResponse)
    def predict_lineup(request: LineupRequest):
        return app.state.predictor.predict_lineup(request)

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(create_app(args.bundle), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
