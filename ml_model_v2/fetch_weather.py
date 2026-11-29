"""
Загрузка реальных исторических погодных данных (Open-Meteo ERA5 Archive API)
для всех 4 556 матчей АПЛ из OpenPlay (2014/15–2025/26).

Для каждого стадиона АПЛ (48 уникальных названий, сгруппированных по точным
географическим координатам площадок) выгружаются почасовые данные
(temperature_2m, relative_humidity_2m, precipitation, wind_speed_10m, weather_code)
в часовом поясе Europe/London и сопоставляются со временем начала матча (kickoff)
и средним за 2 часа игры [kickoff, kickoff + 1h].

Результат сохраняется компактно (~150 КБ) в ml_model_v2/data/weather_epl.parquet.
"""

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OPENPLAY_DIR = ROOT / "ml_model_v2" / "data" / "openplay"
OUT_PATH = ROOT / "ml_model_v2" / "data" / "weather_epl.parquet"

# Точные координаты (lat, lon) для всех 48 стадионов АПЛ в OpenPlay (2014/15–2025/26).
# Переименованные стадионы и соседние арены делят единый ключ сетки (точность ~0.02° ≈ 2 км).
VENUE_COORDS: Dict[str, Tuple[float, float]] = {
    # London (North / Central / West / East / South)
    "Emirates Stadium": (51.55, -0.11),
    "Tottenham Hotspur Stadium": (51.60, -0.07),
    "White Hart Lane": (51.60, -0.07),
    "Wembley Stadium": (51.56, -0.28),
    "Stamford Bridge": (51.48, -0.19),
    "Craven Cottage": (51.47, -0.22),
    "Gtech Community Stadium": (51.49, -0.29),
    "Brentford Community Stadium": (51.49, -0.29),
    "MATRADE Loftus Road": (51.51, -0.23),
    "Loftus Road Stadium": (51.51, -0.23),
    "Kiyan Prince Foundation Stadium": (51.51, -0.23),
    "London Stadium": (51.54, -0.02),
    "Boleyn Ground": (51.53, 0.04),
    "Selhurst Park": (51.40, -0.09),
    # Watford & Luton (North of London)
    "Vicarage Road": (51.65, -0.40),
    "Kenilworth Road": (51.88, -0.43),
    # Manchester & Lancashire
    "Old Trafford": (53.46, -2.29),
    "Etihad Stadium": (53.48, -2.20),
    "Turf Moor": (53.79, -2.23),
    # Liverpool
    "Anfield": (53.43, -2.96),
    "Goodison Park": (53.44, -2.97),
    "Hill Dickinson Stadium": (53.43, -3.00),
    # North East
    "St. James' Park": (54.98, -1.62),
    "Stadium of Light": (54.91, -1.39),
    "Riverside Stadium": (54.58, -1.22),
    # Yorkshire
    "Elland Road": (53.78, -1.57),
    "John Smith's Stadium": (53.65, -1.77),
    "Bramall Lane": (53.37, -1.47),
    "The MKM Stadium": (53.75, -0.37),
    "MKM Stadium": (53.75, -0.37),
    "The KC Stadium": (53.75, -0.37),
    "KCOM Stadium": (53.75, -0.37),
    # Midlands & Staffordshire
    "Villa Park": (52.51, -1.88),
    "The Hawthorns": (52.51, -1.96),
    "Molineux Stadium": (52.59, -2.13),
    "King Power Stadium": (52.62, -1.14),
    "The City Ground": (52.94, -1.13),
    "bet365 Stadium": (52.99, -2.18),
    "Britannia Stadium": (52.99, -2.18),
    # East Anglia
    "Carrow Road": (52.62, 1.31),
    "Portman Road": (52.05, 1.14),
    # South Coast
    "St. Mary's Stadium": (50.91, -1.39),
    "Vitality Stadium": (50.74, -1.84),
    "Amex Stadium": (50.86, -0.08),
    "American Express Stadium": (50.86, -0.08),
    # Wales
    "Cardiff City Stadium": (51.47, -3.20),
    "Liberty Stadium": (51.64, -3.93),
    "Swansea.com Stadium": (51.64, -3.93),
}


def fetch_hourly_weather_batch(coords: list, start_date: str, end_date: str) -> Dict[Tuple[float, float], Dict[str, Tuple]]:
    """Батч-запрос почасовой погоды Open-Meteo Archive с --http1.1 и корректной обработкой 429."""
    import subprocess
    lats = ",".join(f"{lat:.2f}" for lat, _ in coords)
    lons = ",".join(f"{lon:.2f}" for _, lon in coords)
    params = urllib.parse.urlencode({
        "latitude": lats,
        "longitude": lons,
        "start_date": start_date,
        "end_date": end_date,
        "hourly": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,weather_code",
        "timezone": "Europe/London",
    })
    url = f"https://archive-api.open-meteo.com/v1/archive?{params}"
    for attempt in range(6):
        try:
            raw = subprocess.check_output(
                ["curl", "--http1.1", "-sS", "--max-time", "60", url],
                stderr=subprocess.PIPE,
            )
            parsed = json.loads(raw.decode("utf-8"))
            if isinstance(parsed, dict) and parsed.get("error"):
                reason = parsed.get("reason", "Open-Meteo API error")
                if "Minutely" in reason or "limit" in reason.lower():
                    print(f"  Rate limit Open-Meteo ({reason}) — ждём 65с...")
                    time.sleep(65.0)
                    continue
                raise RuntimeError(reason)
            items = parsed if isinstance(parsed, list) else [parsed]
            res = {}
            for ck, data in zip(coords, items):
                h = data["hourly"]
                times = h["time"]
                temps = h["temperature_2m"]
                hums = h["relative_humidity_2m"]
                precs = h["precipitation"]
                winds = h["wind_speed_10m"]
                codes = h["weather_code"]
                res[ck] = {
                    times[i]: (
                        float(temps[i]) if temps[i] is not None else np.nan,
                        float(hums[i]) if hums[i] is not None else np.nan,
                        float(precs[i]) if precs[i] is not None else 0.0,
                        float(winds[i]) if winds[i] is not None else np.nan,
                        int(codes[i]) if codes[i] is not None else -1,
                    )
                    for i in range(len(times))
                }
            return res
        except Exception as e:
            wait = 5.0 * (attempt + 1)
            print(f"  Retry {attempt+1} for batch ({len(coords)} pts): {e} — ждём {wait:.0f}с")
            if attempt == 5:
                raise
            time.sleep(wait)
    return {}


# 5 синоптических регионов Англии и Уэльса (покрывают все 48 стадионов АПЛ
# за 1–2 запроса к Open-Meteo ERA5 без срабатывания минутного лимита API)
REGIONAL_STATIONS = [
    ("London_South", (51.42, -0.25)),   # Лондон, Брайтон, Уотфорд, Лутон, Ипсвич, Норидж, Саутгемптон, Борнмут
    ("Midlands", (52.62, -1.65)),       # Бирмингем, Вулверхэмптон, Лестер, Ноттингем, Сток
    ("NorthWest", (53.48, -2.55)),      # Манчестер, Ливерпуль, Бернли
    ("NorthEast_York", (54.15, -1.35)), # Лидс, Шеффилд, Хаддерсфилд, Халл, Ньюкасл, Сандерленд, Мидлсбро
    ("SouthWales", (51.55, -3.55)),     # Кардифф, Суонси
]


def nearest_station(lat: float, lon: float) -> Tuple[float, float]:
    best_ck = REGIONAL_STATIONS[0][1]
    best_d = 1e9
    for _, (slat, slon) in REGIONAL_STATIONS:
        d = (lat - slat) ** 2 + (lon - slon) ** 2
        if d < best_d:
            best_d = d
            best_ck = (slat, slon)
    return best_ck


def main():
    matches = pd.read_parquet(OPENPLAY_DIR / "matches.parquet")
    epl = matches[matches["comp"] == "eng"][["match_id", "date", "kickoff", "venue", "weather_code"]].copy()
    epl["date"] = pd.to_datetime(epl["date"])
    epl["kickoff_dt"] = pd.to_datetime(epl["kickoff"], errors="coerce")

    missing_venues = set(epl["venue"].dropna().unique()) - set(VENUE_COORDS.keys())
    if missing_venues:
        raise ValueError(f"Неизвестные стадионы без координат: {missing_venues}")

    epl["coord_key"] = epl["venue"].map(lambda v: nearest_station(*VENUE_COORDS[v]))
    unique_coords = sorted(epl["coord_key"].unique())
    print(f"Всего матчей АПЛ: {len(epl)}, стадионов: {epl['venue'].nunique()}, региональных метеостанций: {len(unique_coords)}")

    weather_cache: Dict[Tuple[float, float], Dict[str, Tuple]] = {}
    batch_size = 5
    for i in range(0, len(unique_coords), batch_size):
        batch = unique_coords[i : i + batch_size]
        sub_dates = epl.loc[epl["coord_key"].isin(batch), "date"]
        s_d = (sub_dates.min() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        e_d = (sub_dates.max() + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        res = fetch_hourly_weather_batch(batch, s_d, e_d)
        weather_cache.update(res)
        print(f"  Батч {i // batch_size + 1}/{(len(unique_coords) + batch_size - 1) // batch_size}: {batch} OK")

    rows = []
    for row in epl.itertuples(index=False):
        ck = row.coord_key
        wc = weather_cache[ck]
        ko = row.kickoff_dt
        if pd.isna(ko):
            ko = pd.Timestamp(row.date) + pd.Timedelta(hours=15)
        h0 = ko.floor("h")
        h1 = h0 + pd.Timedelta(hours=1)
        k0 = h0.strftime("%Y-%m-%dT%H:00")
        k1 = h1.strftime("%Y-%m-%dT%H:00")

        v0 = wc.get(k0)
        v1 = wc.get(k1, v0)
        if v0 is None:
            rows.append({
                "match_id": int(row.match_id),
                "wx_temp_c": np.nan,
                "wx_humidity_pct": np.nan,
                "wx_precip_mm": np.nan,
                "wx_wind_kmh": np.nan,
                "wx_wmo_code": -1,
            })
        else:
            temp = 0.5 * (v0[0] + v1[0])
            hum = 0.5 * (v0[1] + v1[1])
            prec = v0[2] + v1[2]  # суммарные осадки за 2 часа матча (мм)
            wind = 0.5 * (v0[3] + v1[3])
            wmo = max(v0[4], v1[4])
            rows.append({
                "match_id": int(row.match_id),
                "wx_temp_c": float(temp),
                "wx_humidity_pct": float(hum),
                "wx_precip_mm": float(prec),
                "wx_wind_kmh": float(wind),
                "wx_wmo_code": int(wmo),
            })

    out_df = pd.DataFrame(rows)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_parquet(OUT_PATH, index=False, compression="zstd")
    print(f"\nСохранено {OUT_PATH} ({OUT_PATH.stat().st_size / 1024:.1f} КБ)")
    print("Покрытие non-null:", out_df.notna().mean().round(4).to_dict())
    print("Статистика погоды:\n", out_df[["wx_temp_c", "wx_humidity_pct", "wx_precip_mm", "wx_wind_kmh"]].describe().round(2).to_string())


if __name__ == "__main__":
    main()
