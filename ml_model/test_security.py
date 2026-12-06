"""
Тесты прикладной системы информационной безопасности (СИБ) ML-сервиса.

Проверяет через FastAPI TestClient:
- отказ без API-ключа и с неверным ключом (HTTP 403);
- успешный инференс с валидным ключом и реальной витриной v3_state_store.pkl (HTTP 200);
- защиту от отравления данных (Data Validation / Sanity Checks -> HTTP 422);
- защиту от парсинга модели (Rate Limiting 30 req/min -> HTTP 429);
- структурированное журналирование в security_audit.log без утечки секретов.
"""

from __future__ import annotations

import json
import pickle
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

ML_DIR = Path(__file__).resolve().parent
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

import app as ml_app  # noqa: E402
from security import DEFAULT_LOCAL_API_KEY, SecurityConfig, install_security, sanitize_log_value  # noqa: E402


class _DeterministicClassifier:
    """Лёгкая заглушка классификатора на случай запуска тестов без xgboost/sklearn."""

    def __init__(self, probs):
        self._probs = np.array([probs], dtype=np.float64)

    def predict_proba(self, X):
        assert X.shape[0] == 1
        return self._probs


def _load_runtime_artifacts():
    with (ML_DIR / "v3_state_store.pkl").open("rb") as fh:
        state_store = pickle.load(fh)
    shirt_numbers = json.loads((ML_DIR / "shirt_numbers.json").read_text(encoding="utf-8"))
    numbers = (
        shirt_numbers["teams"]
        if shirt_numbers["snapshot_date"] == state_store["snapshot_date"]
        else {}
    )
    try:
        with (ML_DIR / "v3_model_b.pkl").open("rb") as fh:
            model_b = pickle.load(fh)
        with (ML_DIR / "v3_model_c.pkl").open("rb") as fh:
            model_c = pickle.load(fh)
    except ModuleNotFoundError:
        model_b = {
            "feature_cols": ["diff_elo", "elo_prob_h", "lam_home", "lam_away"],
            "lr": _DeterministicClassifier([0.22, 0.26, 0.52]),
            "xgb": _DeterministicClassifier([0.20, 0.25, 0.55]),
            "hgb": _DeterministicClassifier([0.21, 0.25, 0.54]),
            "weights": [0.3, 0.4, 0.3],
            "temperature": 1.0,
            "model_version": "v3.0-b",
        }
        model_c = {
            "feature_cols": ["diff_elo", "h_xi_fpl_val", "a_xi_fpl_val", "wx_temp_c"],
            "lr": _DeterministicClassifier([0.20, 0.27, 0.53]),
            "xgb": _DeterministicClassifier([0.19, 0.26, 0.55]),
            "hgb": _DeterministicClassifier([0.21, 0.25, 0.54]),
            "weights": [0.3, 0.4, 0.3],
            "temperature": 1.0,
            "model_version": "v3.0-c",
        }
    return model_b, model_c, state_store, numbers


@pytest.fixture()
def secured_client(tmp_path):
    """Создаёт изолированный TestClient с временным журналом аудита и свежим лимитером."""
    audit_path = tmp_path / "security_audit.log"
    test_secret = "test-sib-secret-key-2026"
    cfg = SecurityConfig(
        api_keys=(test_secret, DEFAULT_LOCAL_API_KEY),
        rate_limit_requests=30,
        rate_limit_window_sec=60,
        audit_log_path=audit_path,
    )

    # Переинициализируем состояние модели без зависимости от внешнего процесса.
    model_b, model_c, state_store, numbers = _load_runtime_artifacts()
    ml_app.model_b = model_b
    ml_app.model_c = model_c
    ml_app.state_store = state_store
    ml_app.app.state.shirt_numbers = numbers

    # Привязываем свежий лимитер и временный файл аудита на время теста.
    ml_app.app.user_middleware.clear()
    ml_app.app.middleware_stack = None
    install_security(ml_app.app, cfg)
    ml_app.app.middleware_stack = ml_app.app.build_middleware_stack()

    try:
        import sklearn  # noqa: F401
        import xgboost  # noqa: F401
    except ModuleNotFoundError:
        yield TestClient(ml_app.app), test_secret, audit_path
    else:
        with TestClient(ml_app.app) as client:
            yield client, test_secret, audit_path


def test_health_is_accessible_without_api_key(secured_client):
    client, _, _ = secured_client
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"


def test_missing_or_invalid_api_key_returns_403(secured_client):
    client, _, audit_path = secured_client

    r1 = client.post("/predict", json={"home_team": "Arsenal", "away_team": "Chelsea"})
    assert r1.status_code == 403

    r2 = client.post(
        "/predict",
        headers={"X-API-Key": "wrong-secret-key"},
        json={"home_team": "Arsenal", "away_team": "Chelsea"},
    )
    assert r2.status_code == 403

    r3 = client.get("/teams")
    assert r3.status_code == 403

    lines = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 3
    assert all(entry["status_code"] == 403 and entry["event"] == "AUTH_FAILED" for entry in lines)
    assert "wrong-secret-key" not in audit_path.read_text(encoding="utf-8")


def test_valid_api_key_returns_200_for_v3b_and_v3c(secured_client):
    client, api_key, audit_path = secured_client
    headers = {"X-API-Key": api_key}

    r_teams = client.get("/teams", headers=headers)
    assert r_teams.status_code == 200
    assert "Arsenal" in r_teams.json()["teams"]

    r_b = client.post(
        "/predict",
        headers=headers,
        json={"home_team": "Arsenal", "away_team": "Chelsea"},
    )
    assert r_b.status_code == 200
    body_b = r_b.json()
    assert body_b["mode_used"] == "v3_b"
    assert abs(body_b["home_win_prob"] + body_b["draw_prob"] + body_b["away_win_prob"] - 1.0) < 1e-4

    r_c = client.post(
        "/predict",
        headers=headers,
        json={
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "mode": "v3_c",
            "home_formation": "4-3-3",
            "weather_temp_c": 14.5,
            "weather_precip_mm": 0.2,
            "weather_wind_kmh": 12.0,
            "weather_humidity_pct": 68.0,
        },
    )
    assert r_c.status_code == 200
    assert r_c.json()["mode_used"] == "v3_c"

    r_lineups = client.get(
        "/analysis/lineups",
        headers=headers,
        params={"home_team": "Arsenal", "away_team": "Chelsea"},
    )
    assert r_lineups.status_code == 200
    lineups = r_lineups.json()
    home_xi_ids = [p["id"] for p in lineups["home"]["players"][:11]]
    away_xi_ids = [p["id"] for p in lineups["away"]["players"][:11]]

    r_cmp = client.post(
        "/analysis/compare",
        headers=headers,
        json={
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_xi": home_xi_ids,
            "away_xi": away_xi_ids,
            "weather_temp_c": 12.0,
        },
    )
    assert r_cmp.status_code == 200
    assert r_cmp.json()["baseline"]["mode_used"] == "v3_b"
    assert r_cmp.json()["scenario"]["mode_used"] == "v3_c"

    raw_log = audit_path.read_text(encoding="utf-8")
    assert api_key not in raw_log
    records = [json.loads(line) for line in raw_log.splitlines()]
    assert records[-1]["status_code"] == 200
    assert records[-1]["client_id"].startswith("key:")


@pytest.mark.parametrize(
    "payload",
    [
        {"home_team": "Arsenal", "away_team": "Chelsea", "weather_temp_c": -75.0},
        {"home_team": "Arsenal", "away_team": "Chelsea", "weather_temp_c": 65.0},
        {"home_team": "Arsenal", "away_team": "Chelsea", "weather_humidity_pct": 120.0},
        {"home_team": "Arsenal", "away_team": "Chelsea", "home_elo": 9999.0},
        {"home_team": "Arsenal", "away_team": "Chelsea", "home_formation": "5-5-5"},
        {"home_team": "Arsenal", "away_team": "Chelsea", "mode": "debug_dump"},
        {"home_team": "Arsenal", "away_team": "Arsenal"},
        {"home_team": "Arsenal", "away_team": "Chelsea", "home_xi": [f"P{i}" for i in range(12)]},
        {
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_xi": ["Bukayo Saka"],
            "home_injured": ["Bukayo Saka"],
        },
    ],
)
def test_data_poisoning_and_invalid_features_rejected(secured_client, payload):
    client, api_key, audit_path = secured_client
    resp = client.post("/predict", headers={"X-API-Key": api_key}, json=payload)
    assert resp.status_code == 422
    last = json.loads(audit_path.read_text(encoding="utf-8").splitlines()[-1])
    assert last["status_code"] == 422
    assert last["event"] == "VALIDATION_FAILED"


def test_rate_limit_blocks_excess_requests_with_429(secured_client):
    client, api_key, audit_path = secured_client
    headers = {"X-API-Key": api_key}

    for i in range(30):
        resp = client.get("/teams", headers=headers)
        assert resp.status_code == 200, f"Unexpected status at request {i + 1}: {resp.status_code}"

    blocked = client.get("/teams", headers=headers)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1

    last = json.loads(audit_path.read_text(encoding="utf-8").splitlines()[-1])
    assert last["status_code"] == 429
    assert last["event"] == "RATE_LIMIT_EXCEEDED"


def test_log_injection_sanitization():
    assert "\n" not in sanitize_log_value("ok\r\nFAKE_LOG")
    assert "\r" not in sanitize_log_value("ok\r\nFAKE_LOG")
