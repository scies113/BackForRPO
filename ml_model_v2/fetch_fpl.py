"""
Стриминговая загрузка и нормализация данных vaastav/Fantasy-Premier-League
за 10 сезонов АПЛ (2016/17–2025/26, 3 800 матчей) без утечки данных (zero leakage).

ВАЖНО по защите от data leakage:
- Столбец `xP` (expected points) в vaastav НЕ используется (аудит показал
  corr(xP, total_points)=0.69 и xP≈0 при minutes=0 — это post-match утечка).
- Используются ТОЛЬКО строго предматчевые поля (фиксируются на дедлайне тура ДО стартового свистка):
  `value`, `selected`, `transfers_in`, `transfers_out`, `transfers_balance`
  (проверено на красных карточках: в тур удаления mean transfers_balance=-486,
   в следующий тур дисквалификации mean transfers_balance=-67 890).
- Post-match метрики FPL (`bps`, `ict_index`, `influence`, `creativity`, `threat`)
  сохраняются отдельно и используются в features_v3.py СТРОГО с лагом (date < cur_date).

Выходные файлы (компактный zstd Parquet, <2 МБ суммарно):
- ml_model_v2/data/fpl_team_match.parquet  (~250 КБ)
- ml_model_v2/data/fpl_player_prematch.parquet (~1.2 МБ)
"""

import io
import re
import subprocess
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OPENPLAY_DIR = ROOT / "ml_model_v2" / "data" / "openplay"
OUT_TEAM_PATH = ROOT / "ml_model_v2" / "data" / "fpl_team_match.parquet"
OUT_PLAYER_PATH = ROOT / "ml_model_v2" / "data" / "fpl_player_prematch.parquet"

SEASONS = [
    ("2016-17", "1617"),
    ("2017-18", "1718"),
    ("2018-19", "1819"),
    ("2019-20", "1920"),
    ("2020-21", "2021"),
    ("2021-22", "2122"),
    ("2022-23", "2223"),
    ("2023-24", "2324"),
    ("2024-25", "2425"),
    ("2025-26", "2526"),
]

# Маппинг названий команд FPL -> точные названия в OpenPlay (matches.parquet)
FPL_TO_OPENPLAY_TEAM = {
    "Arsenal": "Arsenal",
    "Aston Villa": "Aston Villa",
    "Bournemouth": "Bournemouth",
    "Brentford": "Brentford",
    "Brighton": "Brighton",
    "Burnley": "Burnley",
    "Cardiff": "Cardiff",
    "Chelsea": "Chelsea",
    "Crystal Palace": "Crystal Palace",
    "Everton": "Everton",
    "Fulham": "Fulham",
    "Huddersfield": "Huddersfield",
    "Hull": "Hull",
    "Ipswich": "Ipswich",
    "Leeds": "Leeds",
    "Leicester": "Leicester",
    "Liverpool": "Liverpool",
    "Luton": "Luton",
    "Man City": "Man City",
    "Man Utd": "Man Utd",
    "Middlesbrough": "Middlesbrough",
    "Newcastle": "Newcastle",
    "Norwich": "Norwich",
    "Nott'm Forest": "Nottingham Forest",
    "Nottingham Forest": "Nottingham Forest",
    "QPR": "QPR",
    "Sheffield Utd": "Sheff Utd",
    "Sheff Utd": "Sheff Utd",
    "Southampton": "Southampton",
    "Spurs": "Tottenham",
    "Tottenham": "Tottenham",
    "Stoke": "Stoke",
    "Sunderland": "Sunderland",
    "Swansea": "Swansea",
    "Watford": "Watford",
    "West Brom": "WBA",
    "WBA": "WBA",
    "West Ham": "West Ham",
    "Wolves": "Wolves",
}


def curl_bytes(url: str, timeout: int = 30) -> bytes:
    return subprocess.check_output(
        ["curl", "-fsSL", "--max-time", str(timeout), url],
        stderr=subprocess.PIPE,
    )


def norm_name(s: str) -> str:
    """Нормализует имя игрока для устойчивого матчинга FPL <-> OpenPlay."""
    if not isinstance(s, str):
        return ""
    # Убираем суффиксы вроде _123 из ранних сезонов vaastav (2016-17..2019-20)
    s = re.sub(r"_\d+$", "", s.strip())
    s = s.replace("_", " ")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-zA-Z\s]", " ", s).lower()
    return " ".join(s.split())


def read_csv_flex(raw: bytes) -> pd.DataFrame:
    for enc in ("utf-8", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(raw), encoding=enc, low_memory=False)
        except UnicodeDecodeError:
            continue
    return pd.read_csv(io.BytesIO(raw), encoding="latin-1", low_memory=False)


def main():
    base = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data"

    # Загружаем master_team_list.csv для сезонов 2016-17..2019-20
    mtl = read_csv_flex(curl_bytes(f"{base}/master_team_list.csv"))
    mtl_map = {
        (str(r.season).strip(), int(r.team)): FPL_TO_OPENPLAY_TEAM.get(str(r.team_name).strip(), str(r.team_name).strip())
        for r in mtl.itertuples(index=False)
    }

    # Загружаем матчи OpenPlay для верификации точного джоина
    op_matches = pd.read_parquet(OPENPLAY_DIR / "matches.parquet")
    op_epl = op_matches[op_matches["comp"] == "eng"][
        ["match_id", "season", "date", "home_team", "away_team", "home_team_id", "away_team_id"]
    ].copy()
    op_epl["date"] = pd.to_datetime(op_epl["date"])

    # Создаём lookup (season, date_str, team_name, is_home) -> match_id, team_id
    op_lookup = {}
    for r in op_epl.itertuples(index=False):
        d0 = r.date
        for delta in (0, -1, 1):
            ds = (d0 + pd.Timedelta(days=delta)).strftime("%Y-%m-%d")
            key_h = (str(r.season), ds, r.home_team, 1)
            key_a = (str(r.season), ds, r.away_team, 0)
            if delta == 0 or key_h not in op_lookup:
                op_lookup[key_h] = (int(r.match_id), int(r.home_team_id), abs(delta))
            if delta == 0 or key_a not in op_lookup:
                op_lookup[key_a] = (int(r.match_id), int(r.away_team_id), abs(delta))

    all_team_rows = []
    all_player_rows = []

    for fpl_s, op_s in SEASONS:
        print(f"Загрузка FPL {fpl_s} (OpenPlay {op_s})...", end=" ", flush=True)
        gw_raw = curl_bytes(f"{base}/{fpl_s}/gws/merged_gw.csv", timeout=45)
        gw = read_csv_flex(gw_raw)
        gw.columns = [c.strip().strip('"') for c in gw.columns]

        # Определяем команду игрока
        if "team" not in gw.columns or gw["team"].isna().mean() > 0.5:
            pr = read_csv_flex(curl_bytes(f"{base}/{fpl_s}/players_raw.csv", timeout=30))
            elem_to_tid = dict(zip(pr["id"].astype(int), pr["team"].astype(int)))
            gw["team_op"] = gw["element"].astype(int).map(elem_to_tid).map(lambda tid: mtl_map.get((fpl_s, tid)))
        else:
            gw["team_op"] = gw["team"].astype(str).str.strip().map(lambda t: FPL_TO_OPENPLAY_TEAM.get(t, t))

        # Фильтруем строки с корректной датой и командой
        gw["ko_dt"] = pd.to_datetime(gw["kickoff_time"], errors="coerce", utc=True)
        gw = gw.dropna(subset=["ko_dt", "team_op"]).copy()
        # Конвертируем UTC kickoff в Europe/London дату, чтобы совпадало с локальной датой OpenPlay
        gw["local_date"] = gw["ko_dt"].dt.tz_convert("Europe/London").dt.strftime("%Y-%m-%d")
        gw["is_home"] = gw["was_home"].astype(str).str.lower().isin(["true", "1"]).astype(int)

        # Числовые поля
        for col in ["value", "selected", "transfers_in", "transfers_out", "transfers_balance", "bps", "ict_index", "influence", "creativity", "threat", "minutes"]:
            if col in gw.columns:
                gw[col] = pd.to_numeric(gw[col], errors="coerce").fillna(0.0)
            else:
                gw[col] = 0.0

        # Если есть дубли (редкие баги в merged_gw), дедуплицируем по (element, fixture)
        if "fixture" in gw.columns:
            gw = gw.drop_duplicates(subset=["element", "fixture"], keep="last")
        else:
            gw = gw.drop_duplicates(subset=["element", "local_date", "team_op"], keep="last")

        # Лиговые итоги по каждому GW для нормализации (убираем многолетний тренд роста числа игроков FPL)
        gw_col = "GW" if "GW" in gw.columns else "round"
        gw["gw_num"] = pd.to_numeric(gw[gw_col], errors="coerce").fillna(0).astype(int)
        gw_totals = gw.groupby("gw_num").agg(
            lg_sel=("selected", "sum"),
            lg_tin=("transfers_in", "sum"),
            lg_tout=("transfers_out", "sum"),
            lg_val_mean=("value", "mean"),
        ).to_dict("index")

        # Сопоставляем каждую пару (local_date, team_op, is_home) с OpenPlay match_id
        matched_count = 0
        seen_mt = set()
        for (ldate, team_op, is_h), grp in gw.groupby(["local_date", "team_op", "is_home"]):
            hit = op_lookup.get((op_s, ldate, team_op, int(is_h)))
            if hit is None:
                continue
            mid, tid, _ = hit
            if (mid, tid) in seen_mt:
                continue
            seen_mt.add((mid, tid))
            matched_count += 1

            gw_num = int(grp["gw_num"].iloc[0])
            lgt = gw_totals.get(gw_num, {"lg_sel": 1.0, "lg_tin": 1.0, "lg_tout": 1.0})
            lg_sel = max(1.0, float(lgt["lg_sel"]))
            lg_tin = max(1.0, float(lgt["lg_tin"]))
            lg_tout = max(1.0, float(lgt["lg_tout"]))

            vals_sorted = np.sort(grp["value"].values)[::-1] / 10.0  # в млн £
            top11_val = float(vals_sorted[:11].sum())
            top15_val = float(vals_sorted[:15].sum())
            top3_val = float(vals_sorted[:3].sum())

            sel_sum = float(grp["selected"].sum())
            sel_share = sel_sum / lg_sel  # доля всех менеджеров FPL, выбравших игроков этой команды
            tin_share = float(grp["transfers_in"].sum()) / lg_tin
            tout_share = float(grp["transfers_out"].sum()) / lg_tout
            net_tr_share = tin_share - tout_share

            # Индикатор травм/дисквалификаций ДО матча: отток менеджеров из топ-11 игроков команды!
            top11_df = grp.nlargest(11, "value")
            denom = np.maximum(1000.0, top11_df["selected"].values + top11_df["transfers_out"].values)
            outflow_rate = np.maximum(0.0, -top11_df["transfers_balance"].values) / denom
            inflow_rate = np.maximum(0.0, top11_df["transfers_balance"].values) / denom
            w_val = top11_df["value"].values / max(1.0, top11_df["value"].sum())
            star_outflow = float(np.sum(outflow_rate * w_val))
            star_inflow = float(np.sum(inflow_rate * w_val))
            # Количество "звёзд" (из топ-11 по цене), у которых массовый отток > 15% владельцев
            n_stars_panic_sold = int(np.sum((outflow_rate > 0.15) & (top11_df["selected"].values > 10000)))

            # Post-match командные суммы FPL (будут использоваться СТРОГО с лагом < cur_date!)
            team_bps = float(grp["bps"].sum())
            team_ict = float(grp["ict_index"].sum())
            team_infl = float(grp["influence"].sum())
            team_crea = float(grp["creativity"].sum())
            team_thre = float(grp["threat"].sum())

            all_team_rows.append({
                "match_id": mid,
                "team_id": tid,
                "season": op_s,
                "fpl_top11_val": top11_val,
                "fpl_top15_val": top15_val,
                "fpl_top3_val": top3_val,
                "fpl_sel_share": sel_share,
                "fpl_tin_share": tin_share,
                "fpl_tout_share": tout_share,
                "fpl_net_tr_share": net_tr_share,
                "fpl_star_outflow": star_outflow,
                "fpl_star_inflow": star_inflow,
                "fpl_n_stars_panic_sold": float(n_stars_panic_sold),
                # Post-match (только для лаговых EWMA!)
                "fpl_bps": team_bps,
                "fpl_ict": team_ict,
                "fpl_influence": team_infl,
                "fpl_creativity": team_crea,
                "fpl_threat": team_thre,
            })

            # Сохраняем компактные предматчевые данные всех игроков команды (включая защитников/вратарей £4.0–4.5m)
            for pr in grp.itertuples(index=False):
                all_player_rows.append({
                    "match_id": mid,
                    "team_id": tid,
                    "name_norm": norm_name(str(pr.name)),
                    "fpl_val": np.float32(float(pr.value) / 10.0),
                    "fpl_sel_norm": np.float32(float(pr.selected) / max(1.0, sel_sum)),
                    "fpl_outflow": np.float32(max(0.0, -float(pr.transfers_balance)) / max(1000.0, float(pr.selected) + float(pr.transfers_out))),
                })

        n_op_teams = len(op_epl[op_epl["season"] == op_s]) * 2
        print(f"матчи-команды сопоставлены: {matched_count}/{n_op_teams} ({matched_count / max(1, n_op_teams) * 100:.1f}%)")

    df_team = pd.DataFrame(all_team_rows)
    df_player = pd.DataFrame(all_player_rows)

    OUT_TEAM_PATH.parent.mkdir(parents=True, exist_ok=True)
    df_team.to_parquet(OUT_TEAM_PATH, index=False, compression="zstd")
    df_player.to_parquet(OUT_PLAYER_PATH, index=False, compression="zstd")

    print(f"\nСохранено {OUT_TEAM_PATH}: {df_team.shape} ({OUT_TEAM_PATH.stat().st_size / 1024:.1f} КБ)")
    print(f"Сохранено {OUT_PLAYER_PATH}: {df_player.shape} ({OUT_PLAYER_PATH.stat().st_size / 1024:.1f} КБ)")


if __name__ == "__main__":
    main()
