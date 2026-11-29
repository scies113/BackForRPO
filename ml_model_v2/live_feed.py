"""
Живой коннектор к официальному API Fantasy Premier League (FPL) и релизу
fm-devlab/11footy-dataset для получения актуальных предматчевых данных:
1. Из официального FPL API (bootstrap-static):
   - реальные травмы (status='i'), сомнительные (status='d'), дисквалификации (status='s');
   - официальная вероятность выхода (chance_of_playing_next_round) и текст новости (news);
   - рыночная стоимость состава (fpl_top11_val, fpl_top15_val), доля владения и
     индекс панических продаж звёзд (fpl_star_outflow) — в точном формате признаков ML v3.
2. Из Open-Meteo Forecast API:
   - прогноз погоды на час начала предстоящего матча (температура, осадки, ветер, влажность).
3. Из GitHub-релиза fm-devlab/11footy-dataset:
   - метаданные последнего релиза и актуальная статистика сезона 2026/27
     (сыгранные матчи + player_absences + suspensions_by_rule).
"""

import json
import subprocess
import urllib.parse
from typing import Dict, List, Optional

import numpy as np

from fetch_fpl import FPL_TO_OPENPLAY_TEAM
from fetch_weather import VENUE_COORDS

FPL_BOOTSTRAP_URL = "https://fantasy.premierleague.com/api/bootstrap-static/"
FPL_FIXTURES_URL = "https://fantasy.premierleague.com/api/fixtures/?future=1"
FOOTY11_RELEASE_API = "https://api.github.com/repos/fm-devlab/11footy-dataset/releases/latest"

# Главные стадионы команд АПЛ для запроса прогноза погоды Open-Meteo
TEAM_HOME_VENUE = {
    "Arsenal": "Emirates Stadium",
    "Aston Villa": "Villa Park",
    "Bournemouth": "Vitality Stadium",
    "Brentford": "Gtech Community Stadium",
    "Brighton": "Amex Stadium",
    "Burnley": "Turf Moor",
    "Chelsea": "Stamford Bridge",
    "Crystal Palace": "Selhurst Park",
    "Everton": "Hill Dickinson Stadium",
    "Fulham": "Craven Cottage",
    "Ipswich": "Portman Road",
    "Leeds": "Elland Road",
    "Leicester": "King Power Stadium",
    "Liverpool": "Anfield",
    "Luton": "Kenilworth Road",
    "Man City": "Etihad Stadium",
    "Man Utd": "Old Trafford",
    "Newcastle": "St. James' Park",
    "Nottingham Forest": "The City Ground",
    "Sheff Utd": "Bramall Lane",
    "Southampton": "St. Mary's Stadium",
    "Sunderland": "Stadium of Light",
    "Tottenham": "Tottenham Hotspur Stadium",
    "West Ham": "London Stadium",
    "Wolves": "Molineux Stadium",
}


def _curl_json(url: str, timeout: int = 20, retries: int = 3):
    import time
    last_err = None
    for attempt in range(retries):
        try:
            raw = subprocess.check_output(
                ["curl", "--http1.1", "-fsSL", "--max-time", str(timeout), "-H", "User-Agent: Mozilla/5.0", url],
                stderr=subprocess.PIPE,
            )
            return json.loads(raw.decode("utf-8"))
        except Exception as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
    raise last_err


def fetch_live_fpl_state() -> Dict[str, dict]:
    """Возвращает живой срез FPL по каждой команде АПЛ: травмы, дисквалификации,
    стоимость состава и предматчевые сигналы рынка."""
    data = _curl_json(FPL_BOOTSTRAP_URL, timeout=20)
    id_to_team = {
        int(t["id"]): FPL_TO_OPENPLAY_TEAM.get(t["name"], t["name"])
        for t in data["teams"]
    }
    elements = data["elements"]

    total_sel = sum(float(e.get("selected_by_percent") or 0.0) for e in elements)
    total_tin = sum(float(e.get("transfers_in_event") or 0.0) for e in elements)
    total_tout = sum(float(e.get("transfers_out_event") or 0.0) for e in elements)
    total_players_est = float(data.get("total_players") or 10_000_000)

    by_team: Dict[str, List[dict]] = {name: [] for name in id_to_team.values()}
    for e in elements:
        tname = id_to_team.get(int(e["team"]))
        if tname:
            by_team[tname].append(e)

    out: Dict[str, dict] = {}
    for team, plist in by_team.items():
        plist_sorted = sorted(plist, key=lambda x: float(x.get("now_cost") or 0.0), reverse=True)
        top11 = plist_sorted[:11]
        top15 = plist_sorted[:15]

        top11_val = sum(float(x["now_cost"]) / 10.0 for x in top11)
        top15_val = sum(float(x["now_cost"]) / 10.0 for x in top15)
        top3_val = sum(float(x["now_cost"]) / 10.0 for x in plist_sorted[:3])

        sel_pct_sum = sum(float(x.get("selected_by_percent") or 0.0) for x in plist)
        tin_sum = sum(float(x.get("transfers_in_event") or 0.0) for x in plist)
        tout_sum = sum(float(x.get("transfers_out_event") or 0.0) for x in plist)

        # Оценка оттока владельцев у топ-11 по цене
        w_sum = max(1.0, sum(float(x["now_cost"]) for x in top11))
        star_outflow = 0.0
        star_inflow = 0.0
        n_panic = 0
        for x in top11:
            sel_cnt = float(x.get("selected_by_percent") or 0.0) / 100.0 * total_players_est
            tin = float(x.get("transfers_in_event") or 0.0)
            tout = float(x.get("transfers_out_event") or 0.0)
            bal = tin - tout
            denom = max(1000.0, sel_cnt + tout)
            out_r = max(0.0, -bal) / denom
            in_r = max(0.0, bal) / denom
            w = float(x["now_cost"]) / w_sum
            star_outflow += out_r * w
            star_inflow += in_r * w
            if out_r > 0.15 and sel_cnt > 10000:
                n_panic += 1

        # Официальные травмы, сомнительные и дисквалификации (из живого API!)
        injured = []
        doubtful = []
        suspended = []
        missing_val_expected = 0.0  # ожидаемая потеря стоимости (£m) с учётом chance_of_playing
        for x in plist_sorted:
            st = x.get("status", "a")
            cost_m = float(x.get("now_cost") or 0.0) / 10.0
            chance = x.get("chance_of_playing_next_round")
            chance_p = 1.0 if (st == "a" and chance is None) else (float(chance) / 100.0 if chance is not None else 0.0)
            rec = {
                "name": x.get("web_name"),
                "cost_m": cost_m,
                "status": st,
                "chance_pct": int(round(chance_p * 100)),
                "news": x.get("news", ""),
                "selected_pct": float(x.get("selected_by_percent") or 0.0),
            }
            if st == "i":
                injured.append(rec)
                if x in top15:
                    missing_val_expected += cost_m * (1.0 - chance_p)
            elif st == "d":
                doubtful.append(rec)
                if x in top15:
                    missing_val_expected += cost_m * (1.0 - chance_p)
            elif st == "s":
                suspended.append(rec)
                if x in top15:
                    missing_val_expected += cost_m

        out[team] = {
            "fpl_top11_val": round(top11_val, 2),
            "fpl_top15_val": round(top15_val, 2),
            "fpl_top3_val": round(top3_val, 2),
            "fpl_sel_share": round(sel_pct_sum / max(1e-6, total_sel), 5),
            "fpl_tin_share": round(tin_sum / max(1.0, total_tin), 5),
            "fpl_tout_share": round(tout_sum / max(1.0, total_tout), 5),
            "fpl_net_tr_share": round((tin_sum / max(1.0, total_tin)) - (tout_sum / max(1.0, total_tout)), 5),
            "fpl_star_outflow": round(star_outflow, 5),
            "fpl_star_inflow": round(star_inflow, 5),
            "fpl_n_stars_panic_sold": n_panic,
            "live_injured_count": len(injured),
            "live_doubtful_count": len(doubtful),
            "live_suspended_count": len(suspended),
            "live_expected_missing_top15_val": round(missing_val_expected, 2),
            "key_absences": sorted(injured + suspended + doubtful, key=lambda r: r["cost_m"], reverse=True)[:5],
        }
    return out


def fetch_forecast_weather(home_team: str, kickoff_iso_hour: Optional[str] = None) -> dict:
    """Получает прогноз погоды Open-Meteo для домашнего стадиона команды."""
    venue = TEAM_HOME_VENUE.get(home_team, "Emirates Stadium")
    lat, lon = VENUE_COORDS.get(venue, (51.55, -0.11))
    params = urllib.parse.urlencode({
        "latitude": f"{lat:.2f}",
        "longitude": f"{lon:.2f}",
        "hourly": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,weather_code",
        "timezone": "Europe/London",
        "forecast_days": 7,
    })
    data = _curl_json(f"https://api.open-meteo.com/v1/forecast?{params}", timeout=15)
    h = data["hourly"]
    idx = 0
    if kickoff_iso_hour and kickoff_iso_hour in h["time"]:
        idx = h["time"].index(kickoff_iso_hour)
    idx1 = min(idx + 1, len(h["time"]) - 1)
    return {
        "venue": venue,
        "hour": h["time"][idx],
        "wx_temp_c": float(0.5 * (h["temperature_2m"][idx] + h["temperature_2m"][idx1])),
        "wx_humidity_pct": float(0.5 * (h["relative_humidity_2m"][idx] + h["relative_humidity_2m"][idx1])),
        "wx_precip_mm": float(h["precipitation"][idx] + h["precipitation"][idx1]),
        "wx_wind_kmh": float(0.5 * (h["wind_speed_10m"][idx] + h["wind_speed_10m"][idx1])),
        "wx_wmo_code": int(max(h["weather_code"][idx], h["weather_code"][idx1])),
    }


def check_11footy_latest_release() -> dict:
    """Проверяет свежий релиз fm-devlab/11footy-dataset (содержит текущий сезон 2026/27)."""
    rel = _curl_json(FOOTY11_RELEASE_API, timeout=15)
    epl_asset = next((a for a in rel.get("assets", []) if a["name"] == "england.premier-league.csv.zip"), None)
    return {
        "tag": rel.get("tag_name"),
        "published_at": rel.get("published_at"),
        "epl_zip_url": epl_asset["browser_download_url"] if epl_asset else None,
        "epl_zip_mb": round(epl_asset["size"] / 1e6, 2) if epl_asset else None,
    }


if __name__ == "__main__":
    print("=== 1. Проверка живого FPL API (травмы + стоимость состава) ===")
    fpl = fetch_live_fpl_state()
    for team in ["Arsenal", "Liverpool", "Man City", "Chelsea"]:
        if team in fpl:
            st = fpl[team]
            abs_str = ", ".join(f"{p['name']}({p['status']},{p['chance_pct']}%,£{p['cost_m']}m)" for p in st["key_absences"][:3])
            print(
                f"  {team:12s}: top11=£{st['fpl_top11_val']:5.1f}m | sel_share={st['fpl_sel_share']:.3f} | "
                f"outflow={st['fpl_star_outflow']:.4f} | inj={st['live_injured_count']} d={st['live_doubtful_count']} s={st['live_suspended_count']} | "
                f"missing_val=£{st['live_expected_missing_top15_val']:.1f}m | [{abs_str}]"
            )

    print("\n=== 2. Проверка прогноза погоды Open-Meteo ===")
    wx = fetch_forecast_weather("Arsenal")
    print(" ", wx)

    print("\n=== 3. Проверка свежего релиза fm-devlab/11footy-dataset ===")
    print(" ", check_11footy_latest_release())
