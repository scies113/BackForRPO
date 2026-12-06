"""
FastAPI-сервер ML v3 для предсказания результатов футбольных матчей АПЛ.

Использует калиброванный ансамбль ML v3 (L2 LogReg + Regularized XGBoost + Temperature Scaling)
на базе датасета OpenPlay + Fantasy Premier League + Open-Meteo:
- Режим V3-B (`v3_model_b.pkl`, 230 признаков): ранний прогноз без стартовых составов;
- Режим V3-C (`v3_model_c.pkl`, 312 признаков): предматчевый прогноз со стартовыми XI,
  травмами/дисквалификациями, схемами, Elo/xG-Elo, погодой и стоимостью состава в FPL.

Эндпоинты:
- GET  /health               — состояние сервиса и загруженных моделей
- GET  /teams                — список команд и их базовые метрики из датасета
- GET  /teams/{name}/profile — полный профиль команды (Elo, схема, заявка игроков с FPL-ценой и xG+xA)
- POST /predict              — расчёт вероятностей [P(H), P(D), P(A)] (простой или с полной настройкой аналитика)
"""

import json
import pickle
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, PositiveInt, field_validator, model_validator

if __package__:
    from .security import install_security
    from .v3_runtime import (
        build_inference_features,
        predict_from_bundle,
        resolve_team_name,
    )
else:
    from security import install_security
    from v3_runtime import (
        build_inference_features,
        predict_from_bundle,
        resolve_team_name,
    )

BASE_DIR = Path(__file__).resolve().parent

model_b: Optional[dict] = None
model_c: Optional[dict] = None
state_store: Optional[dict] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Загружает артефакты ML v3 при старте сервера."""
    global model_b, model_c, state_store
    with (BASE_DIR / "v3_model_b.pkl").open("rb") as f:
        model_b = pickle.load(f)
    with (BASE_DIR / "v3_model_c.pkl").open("rb") as f:
        model_c = pickle.load(f)
    with (BASE_DIR / "v3_state_store.pkl").open("rb") as f:
        state_store = pickle.load(f)
    shirt_numbers = json.loads((BASE_DIR / "shirt_numbers.json").read_text(encoding="utf-8"))
    app.state.shirt_numbers = (
        shirt_numbers["teams"] if shirt_numbers["snapshot_date"] == state_store["snapshot_date"] else {}
    )
    print(
        f"ML v3 загружена: V3-B ({len(model_b['feature_cols'])} фич), "
        f"V3-C ({len(model_c['feature_cols'])} фич), "
        f"команд={state_store['n_teams']} (срез {state_store['snapshot_date']})."
    )
    yield


app = FastAPI(title="Football Prediction API (ML v3)", version="3.0", lifespan=lifespan)
install_security(app)


@app.get("/health")
def health():
    """Проверка работоспособности ML-сервиса."""
    loaded = model_b is not None and model_c is not None and state_store is not None
    return {
        "status": "ok" if loaded else "degraded",
        "model_loaded": loaded,
        "model_version": "v3.0",
        "modes": ["v3_b", "v3_c"],
        "snapshot_date": state_store["snapshot_date"] if state_store else None,
        "teams_count": state_store["n_teams"] if state_store else 0,
    }


@app.get("/teams")
def list_teams():
    """Возвращает список команд и краткую сводку их рейтингов из датасета ML v3."""
    if state_store is None:
        return {"teams": [], "team_details": []}
    teams = state_store["teams"]
    details = []
    for name in sorted(teams.keys()):
        t = teams[name]
        details.append({
            "name": name,
            "last_season": t["last_season"],
            "venue": t["venue"],
            "manager": t["manager"],
            "formation": t["formation"],
            "elo": t["elo_g"],
            "xg_elo": t["elo_xg"],
            "fpl_top11_val": round(t["fpl"]["top11_val"], 1),
            "fpl_sel_share": round(t["fpl"]["sel_share"], 4),
            "rest_days": t["rest_days"],
            "promoted": bool(t["promoted"]),
            "default_xi": t["default_xi"],
            "squad_size": len(t["squad"]),
        })
    return {
        "teams": sorted(teams.keys()),
        "snapshot_date": state_store["snapshot_date"],
        "dataset_version": state_store["dataset_version"],
        "team_details": details,
    }


@app.get("/teams/{team_name}/profile")
def get_team_profile(team_name: str):
    """Возвращает полный аналитический профиль команды (рейтинги, форма, FPL и вся заявка игроков)."""
    if state_store is None:
        raise HTTPException(status_code=500, detail="Витрина ML v3 не загружена")
    canon = resolve_team_name(team_name, state_store["teams"])
    if not canon:
        raise HTTPException(status_code=404, detail=f"Команда не найдена в датасете: {team_name}")
    t = state_store["teams"][canon]
    return {
        "team": canon,
        "last_season": t["last_season"],
        "venue": t["venue"],
        "manager": t["manager"],
        "formation": t["formation"],
        "elo": t["elo_g"],
        "xg_elo": t["elo_xg"],
        "elo_mom": t["elo_mom"],
        "promoted": bool(t["promoted"]),
        "rest_days": t["rest_days"],
        "games_14d": t["games_14d"],
        "games_30d": t["games_30d"],
        "season_ppg": t["season_ppg"],
        "season_xgd": t["season_xgd"],
        "fpl_top11_val": round(t["fpl"]["top11_val"], 1),
        "fpl_top15_val": round(t["fpl"]["top15_val"], 1),
        "fpl_sel_share": round(t["fpl"]["sel_share"], 4),
        "fpl_star_outflow": round(t["fpl"]["star_outflow"], 4),
        "default_xi": t["default_xi"],
        "squad": [
            {
                "name": p["name"],
                "position": p["position"],
                "age": p["age"],
                "height_cm": p["height_cm"],
                "fpl_val": p["fpl_val"],
                "mins_share": p["mins_share"],
                "xg_xa_90": p["xg_xa_90"],
                "rapm_90": p["rapm_90"],
                "is_default_starter": p["is_default_starter"],
            }
            for p in t["squad"]
        ],
    }


_FORMATION_RE = re.compile(r"^[1-9](?:-?[0-9]){1,4}$")


def _clean_team_name(value: str) -> str:
    cleaned = " ".join(value.split())
    if not cleaned:
        raise ValueError("Название команды не может быть пустым")
    if any(ord(ch) < 32 for ch in cleaned):
        raise ValueError("Название команды содержит недопустимые управляющие символы")
    return cleaned


def _clean_player_list(items: Optional[List[str]], *, field_name: str, max_items: int) -> Optional[List[str]]:
    if items is None:
        return None
    if len(items) > max_items:
        raise ValueError(f"Слишком длинный список {field_name}: максимум {max_items}")
    cleaned: List[str] = []
    seen: set[str] = set()
    for raw in items:
        name = " ".join(str(raw).split())
        if not name or len(name) > 100 or any(ord(ch) < 32 for ch in name):
            raise ValueError(f"Некорректное имя игрока в поле {field_name}")
        key = name.casefold()
        if key in seen:
            raise ValueError(f"Обнаружен дубликат игрока в поле {field_name}: {name}")
        seen.add(key)
        cleaned.append(name)
    return cleaned


class MatchRequest(BaseModel):
    """Параметры матча для прогноза ML v3.

    Обязательны только `home_team` и `away_team` (обратная совместимость).
    Все остальные поля — опциональные переопределения аналитика по датасету
    с физически и доменно обоснованными границами (защита от Data Poisoning).
    """
    home_team: str = Field(..., min_length=1, max_length=100)
    away_team: str = Field(..., min_length=1, max_length=100)
    mode: Optional[Literal["auto", "v3_b", "v3_c"]] = Field(default="auto", description="auto | v3_b | v3_c")

    # Рейтинги Elo и xG-Elo
    home_elo: Optional[float] = Field(default=None, ge=500.0, le=3000.0, allow_inf_nan=False)
    away_elo: Optional[float] = Field(default=None, ge=500.0, le=3000.0, allow_inf_nan=False)
    home_xg_elo: Optional[float] = Field(default=None, ge=500.0, le=3000.0, allow_inf_nan=False)
    away_xg_elo: Optional[float] = Field(default=None, ge=500.0, le=3000.0, allow_inf_nan=False)

    # Поле и контекст
    is_neutral_venue: Optional[bool] = False
    is_empty_stadium: Optional[bool] = False
    is_night_match: Optional[bool] = False
    season_mw: Optional[float] = Field(default=None, ge=1.0, le=38.0, allow_inf_nan=False)

    # Стартовые составы и схемы
    home_formation: Optional[str] = Field(default=None, max_length=16)
    away_formation: Optional[str] = Field(default=None, max_length=16)
    home_xi: Optional[List[str]] = Field(default=None, max_length=11)
    away_xi: Optional[List[str]] = Field(default=None, max_length=11)

    # Травмы и дисквалификации
    home_injured: Optional[List[str]] = Field(default=None, max_length=26)
    away_injured: Optional[List[str]] = Field(default=None, max_length=26)
    home_red_suspensions: Optional[int] = Field(default=None, ge=0, le=11)
    away_red_suspensions: Optional[int] = Field(default=None, ge=0, le=11)

    # Усталость / отдых / статус новичка
    home_rest_days: Optional[float] = Field(default=None, ge=0.0, le=365.0, allow_inf_nan=False)
    away_rest_days: Optional[float] = Field(default=None, ge=0.0, le=365.0, allow_inf_nan=False)
    home_games_14d: Optional[float] = Field(default=None, ge=0.0, le=14.0, allow_inf_nan=False)
    away_games_14d: Optional[float] = Field(default=None, ge=0.0, le=14.0, allow_inf_nan=False)
    home_games_30d: Optional[float] = Field(default=None, ge=0.0, le=30.0, allow_inf_nan=False)
    away_games_30d: Optional[float] = Field(default=None, ge=0.0, le=30.0, allow_inf_nan=False)
    home_promoted: Optional[bool] = None
    away_promoted: Optional[bool] = None

    # Погодные условия (физически возможные границы)
    weather_temp_c: Optional[float] = Field(default=None, ge=-60.0, le=60.0, allow_inf_nan=False)
    weather_precip_mm: Optional[float] = Field(default=None, ge=0.0, le=200.0, allow_inf_nan=False)
    weather_wind_kmh: Optional[float] = Field(default=None, ge=0.0, le=250.0, allow_inf_nan=False)
    weather_humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0, allow_inf_nan=False)

    # Рыночные показатели Fantasy Premier League
    home_fpl_top11_val: Optional[float] = Field(default=None, ge=0.0, le=300.0, allow_inf_nan=False)
    away_fpl_top11_val: Optional[float] = Field(default=None, ge=0.0, le=300.0, allow_inf_nan=False)
    home_fpl_sel_share: Optional[float] = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)
    away_fpl_sel_share: Optional[float] = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)
    home_fpl_star_outflow: Optional[float] = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)
    away_fpl_star_outflow: Optional[float] = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)

    @field_validator("home_team", "away_team")
    @classmethod
    def validate_teams(cls, v: str) -> str:
        return _clean_team_name(v)

    @field_validator("mode", mode="before")
    @classmethod
    def normalize_mode(cls, v: Any) -> Any:
        if v is None:
            return "auto"
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("home_formation", "away_formation")
    @classmethod
    def validate_formation(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        if not _FORMATION_RE.match(cleaned):
            raise ValueError("Некорректный формат тактической схемы")
        digits = [int(ch) for ch in cleaned if ch.isdigit()]
        if sum(digits) != 10:
            raise ValueError("Сумма полевых игроков в схеме должна быть равна 10")
        return cleaned

    @field_validator("home_xi", "away_xi")
    @classmethod
    def validate_xi(cls, v: Optional[List[str]], info) -> Optional[List[str]]:
        return _clean_player_list(v, field_name=info.field_name, max_items=11)

    @field_validator("home_injured", "away_injured")
    @classmethod
    def validate_injured(cls, v: Optional[List[str]], info) -> Optional[List[str]]:
        return _clean_player_list(v, field_name=info.field_name, max_items=26)

    @model_validator(mode="after")
    def validate_match_consistency(self) -> "MatchRequest":
        if self.home_team.casefold() == self.away_team.casefold():
            raise ValueError("Домашняя и гостевая команды не могут совпадать")
        for side in ("home", "away"):
            xi = getattr(self, f"{side}_xi") or []
            injured = getattr(self, f"{side}_injured") or []
            overlap = {p.casefold() for p in xi} & {p.casefold() for p in injured}
            if overlap:
                raise ValueError(f"Игрок не может одновременно быть в стартовом XI и списке травмированных ({side})")
        return self


class MatchResponse(BaseModel):
    """Результат предсказания ML v3."""
    home_win_prob: float
    draw_prob: float
    away_win_prob: float
    model_version: str
    mode_used: str
    applied_context: Dict[str, Any] = {}


class AnalysisRequest(BaseModel):
    home_team: str = Field(..., min_length=1, max_length=100)
    away_team: str = Field(..., min_length=1, max_length=100)
    home_xi: list[PositiveInt] = Field(min_length=11, max_length=11)
    away_xi: list[PositiveInt] = Field(min_length=11, max_length=11)
    home_injured: list[PositiveInt] = Field(default_factory=list, max_length=26)
    away_injured: list[PositiveInt] = Field(default_factory=list, max_length=26)
    home_red_suspensions: int | None = Field(default=None, ge=0, le=11)
    away_red_suspensions: int | None = Field(default=None, ge=0, le=11)
    weather_temp_c: float | None = Field(default=None, ge=-60, le=60, allow_inf_nan=False)
    weather_precip_mm: float | None = Field(default=None, ge=0, le=200, allow_inf_nan=False)
    weather_wind_kmh: float | None = Field(default=None, ge=0, le=250, allow_inf_nan=False)
    weather_humidity_pct: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)

    @field_validator("home_team", "away_team")
    @classmethod
    def validate_teams(cls, v: str) -> str:
        return _clean_team_name(v)


def analysis_team(name: str) -> dict:
    if state_store is None:
        raise HTTPException(status_code=500, detail="Витрина ML v3 не загружена")
    teams = state_store["teams"]
    canonical = resolve_team_name(name, teams)
    if not canonical:
        raise HTTPException(status_code=400, detail="Команда отсутствует в датасете")
    return teams[canonical]


def analysis_lineup(team: dict, shirt_numbers: dict, context: dict, side: str) -> dict:
    metadata = shirt_numbers.get(str(team["team_id"]), {})
    numbers = metadata.get("players", {})
    return {
        "name": team["name"],
        "formation": team["formation"],
        "lineup_date": metadata.get("lineup_date", ""),
        "expected_goals": context[f"expected_goals_{side}"],
        "elo": context[f"{side}_elo"],
        "xg_elo": context[f"{side}_xg_elo"],
        "rest_days": context[f"{side}_rest_days"],
        "fpl_value": context[f"{side}_fpl_top11_val"],
        "players": [
            {
                "id": player["player_id"],
                "name": player["name"],
                "position": player["position"],
                "shirt_number": numbers.get(str(player["player_id"])),
                "starter": player["is_default_starter"],
            }
            for player in team["squad"]
        ],
    }


@app.get("/analysis/lineups")
def get_analysis_lineups(home_team: str, away_team: str, request: Request):
    home, away = analysis_team(home_team), analysis_team(away_team)
    numbers = request.app.state.shirt_numbers
    try:
        _, _, context = build_inference_features(state_store, {"home_team": home["name"], "away_team": away["name"]})
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {
        "snapshot_date": state_store["snapshot_date"],
        "home": analysis_lineup(home, numbers, context, "home"),
        "away": analysis_lineup(away, numbers, context, "away"),
        "weather": context["weather"],
    }


def resolve_analysis_players(team: dict, xi: list[int], injured: list[int]) -> tuple[list[str], list[str]]:
    players = {player["player_id"]: player["name"] for player in team["squad"]}
    selected = set(xi) | set(injured)
    if len(selected) != len(xi) + len(injured) or not selected.issubset(players):
        raise HTTPException(status_code=400, detail="Некорректный выбор игроков команды")
    return [players[player_id] for player_id in xi], [players[player_id] for player_id in injured]


@app.post("/analysis/compare")
def compare_analysis(request: AnalysisRequest):
    home, away = analysis_team(request.home_team), analysis_team(request.away_team)
    home_xi, home_injured = resolve_analysis_players(home, request.home_xi, request.home_injured)
    away_xi, away_injured = resolve_analysis_players(away, request.away_xi, request.away_injured)
    overrides = request.model_dump(exclude={"home_xi", "away_xi", "home_injured", "away_injured"})
    return {
        "baseline": predict_match(MatchRequest(home_team=home["name"], away_team=away["name"], mode="v3_b")),
        "scenario": predict_match(MatchRequest(
            **overrides, mode="v3_c", home_xi=home_xi, away_xi=away_xi,
            home_injured=home_injured or None, away_injured=away_injured or None,
        )),
    }


@app.post("/predict", response_model=MatchResponse)
def predict_match(request: MatchRequest):
    """Предсказывает вероятности исходов матча (V3-B или V3-C с учётом всех настроек аналитика)."""
    if model_b is None or model_c is None or state_store is None:
        raise HTTPException(
            status_code=500,
            detail="Артефакты ML v3 не загружены",
        )

    try:
        req_dict = request.model_dump() if hasattr(request, "model_dump") else request.dict()
        feat_dict, mode_used, applied_ctx = build_inference_features(state_store, req_dict)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    bundle = model_c if mode_used == "v3_c" else model_b
    probs = predict_from_bundle(bundle, feat_dict)

    return MatchResponse(
        away_win_prob=float(probs[0]),
        draw_prob=float(probs[1]),
        home_win_prob=float(probs[2]),
        model_version=bundle["model_version"],
        mode_used=mode_used,
        applied_context=applied_ctx,
    )


if __name__ == "__main__":
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
