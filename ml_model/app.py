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

import pickle
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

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
    try:
        with open(BASE_DIR / "v3_model_b.pkl", "rb") as f:
            model_b = pickle.load(f)
        with open(BASE_DIR / "v3_model_c.pkl", "rb") as f:
            model_c = pickle.load(f)
        with open(BASE_DIR / "v3_state_store.pkl", "rb") as f:
            state_store = pickle.load(f)
        print(
            f"ML v3 загружена: V3-B ({len(model_b['feature_cols'])} фич), "
            f"V3-C ({len(model_c['feature_cols'])} фич), "
            f"команд={state_store['n_teams']} (срез {state_store['snapshot_date']})."
        )
    except Exception as e:
        print(f"Ошибка при загрузке артефактов ML v3: {e}")
    yield


app = FastAPI(title="Football Prediction API (ML v3)", version="3.0", lifespan=lifespan)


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


class MatchRequest(BaseModel):
    """Параметры матча для прогноза ML v3.

    Обязательны только `home_team` и `away_team` (обратная совместимость).
    Все остальные поля — опциональные переопределения аналитика по датасету.
    """
    home_team: str
    away_team: str
    mode: Optional[str] = Field(default="auto", description="auto | v3_b | v3_c")

    # Рейтинги Elo и xG-Elo
    home_elo: Optional[float] = None
    away_elo: Optional[float] = None
    home_xg_elo: Optional[float] = None
    away_xg_elo: Optional[float] = None

    # Поле и контекст
    is_neutral_venue: Optional[bool] = False
    is_empty_stadium: Optional[bool] = False
    is_night_match: Optional[bool] = False
    season_mw: Optional[float] = None

    # Стартовые составы и схемы
    home_formation: Optional[str] = None
    away_formation: Optional[str] = None
    home_xi: Optional[List[str]] = None
    away_xi: Optional[List[str]] = None

    # Травмы и дисквалификации
    home_injured: Optional[List[str]] = None
    away_injured: Optional[List[str]] = None
    home_red_suspensions: Optional[int] = None
    away_red_suspensions: Optional[int] = None

    # Усталость / отдых / статус новичка
    home_rest_days: Optional[float] = None
    away_rest_days: Optional[float] = None
    home_games_14d: Optional[float] = None
    away_games_14d: Optional[float] = None
    home_games_30d: Optional[float] = None
    away_games_30d: Optional[float] = None
    home_promoted: Optional[bool] = None
    away_promoted: Optional[bool] = None

    # Погодные условия
    weather_temp_c: Optional[float] = None
    weather_precip_mm: Optional[float] = None
    weather_wind_kmh: Optional[float] = None
    weather_humidity_pct: Optional[float] = None

    # Рыночные показатели Fantasy Premier League
    home_fpl_top11_val: Optional[float] = None
    away_fpl_top11_val: Optional[float] = None
    home_fpl_sel_share: Optional[float] = None
    away_fpl_sel_share: Optional[float] = None
    home_fpl_star_outflow: Optional[float] = None
    away_fpl_star_outflow: Optional[float] = None


class MatchResponse(BaseModel):
    """Результат предсказания ML v3."""
    home_win_prob: float
    draw_prob: float
    away_win_prob: float
    model_version: str
    mode_used: str
    applied_context: Dict[str, Any] = {}


@app.post("/predict", response_model=MatchResponse)
def predict_match(request: MatchRequest):
    """Предсказывает вероятности исходов матча (V3-B или V3-C с учётом всех настроек аналитика)."""
    if model_b is None or model_c is None or state_store is None:
        raise HTTPException(
            status_code=500,
            detail="Артефакты ML v3 не загружены. Выполните: python ml_model/export_v3_artifacts.py",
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
