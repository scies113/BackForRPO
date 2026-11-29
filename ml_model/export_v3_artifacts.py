"""
Экспортирует портативные продакшн-артефакты ML v3 в папку ml_model/:
1. ml_model/v3_model_b.pkl — portable bundle V3-B (ранний прогноз, FPL+Injuries)
2. ml_model/v3_model_c.pkl — portable bundle V3-C (предматчевый прогноз со стартовыми XI, травмами и FPL)
3. ml_model/v3_state_store.pkl — актуальная витрина состояний всех 35 команд АПЛ
   (Elo, xG-Elo, EWMA 5/10/25, Home/Away EWMA, H2H, FPL, схемы, полные заявки игроков
    с Empirical Bayes per-90 и FPL-стоимостями) для мгновенного инференса в app.py.
"""

import json
import pickle
import sys
from collections import defaultdict, deque
from math import log
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ML_V2_DIR = ROOT / "ml_model_v2"
ML_PROD_DIR = ROOT / "ml_model"
OPENPLAY_DIR = ML_V2_DIR / "data" / "openplay"
DATA_V2_DIR = ML_V2_DIR / "data"

sys.path.insert(0, str(ML_V2_DIR))
from features import EwmaTracker, match_xpoints, poisson_1x2  # noqa: E402
from fetch_fpl import norm_name  # noqa: E402
from features_v3 import _match_fpl_player  # noqa: E402
import train_and_compare  # noqa: E402 (needed to unpickle CalibratedEnsembleModel)


def export_portable_models():
    """Конвертирует обученные CalibratedEnsembleModel в чистые dict-бандлы без внешних зависимостей."""
    for src_name, dst_name, ver in [
        ("model_v3_b.pkl", "v3_model_b.pkl", "v3.0-b"),
        ("model_v3_c.pkl", "v3_model_c.pkl", "v3.0-c"),
    ]:
        with open(ML_V2_DIR / "artifacts" / src_name, "rb") as f:
            obj = pickle.load(f)
        bundle = {
            "model_version": ver,
            "feature_cols": list(obj.feature_cols),
            "lr": obj.lr,
            "xgb": obj.xgb,
            "hgb": obj.hgb,
            "weights": [float(x) for x in obj.weights],
            "temperature": float(obj.temperature),
        }
        out_path = ML_PROD_DIR / dst_name
        with open(out_path, "wb") as f:
            pickle.dump(bundle, f)
        print(f"Сохранён {out_path.name} ({out_path.stat().st_size / 1024:.1f} КБ, фич={len(bundle['feature_cols'])})")


def build_latest_state_store():
    """Прогоняет всю историю OpenPlay + FPL до конца 2025/26 и сохраняет актуальную витрину команд и игроков."""
    matches = pd.read_parquet(OPENPLAY_DIR / "matches.parquet")
    tms = pd.read_parquet(OPENPLAY_DIR / "team_match_stats.parquet")
    lineups = pd.read_parquet(OPENPLAY_DIR / "lineups.parquet")
    pms = pd.read_parquet(OPENPLAY_DIR / "player_match_stats.parquet")
    issues = pd.read_csv(OPENPLAY_DIR / "data_issues.csv")
    fpl_team_df = pd.read_parquet(DATA_V2_DIR / "fpl_team_match.parquet")
    fpl_pl_df = pd.read_parquet(DATA_V2_DIR / "fpl_player_prematch.parquet")

    bad_epl_ids = set(issues.loc[issues["comp"] == "eng", "match_id"].tolist())
    matches["date"] = pd.to_datetime(matches["date"])
    epl_m = matches[matches["comp"] == "eng"].sort_values(["date", "kickoff", "match_id"]).reset_index(drop=True)
    epl_team_ids = set(epl_m["home_team_id"]).union(set(epl_m["away_team_id"]))

    # Lookup tables
    epl_tms = tms[tms["comp"] == "eng"]
    epl_tms_map = {(int(r.match_id), int(r.team_id)): r for r in epl_tms.itertuples(index=False)}
    fpl_team_map = {(int(r.match_id), int(r.team_id)): r for r in fpl_team_df.itertuples(index=False)}

    # Latest FPL player prices per (match_id, team_id)
    fpl_pl_map = {}
    for (mid, tid), grp in fpl_pl_df.groupby(["match_id", "team_id"]):
        d_full = {}
        d_last = defaultdict(list)
        for r in grp.itertuples(index=False):
            rec = (float(r.fpl_val), float(r.fpl_sel_norm), float(r.fpl_outflow))
            nm = str(r.name_norm)
            d_full[nm] = rec
            toks = nm.split()
            if toks:
                d_last[toks[-1]].append((nm, rec))
                if len(toks) >= 2:
                    d_last[toks[0]].append((nm, rec))
        fpl_pl_map[(int(mid), int(tid))] = (d_full, d_last)

    # Club schedule across competitions
    club_dates = defaultdict(list)
    rel_m = matches[matches["home_team_id"].isin(epl_team_ids) | matches["away_team_id"].isin(epl_team_ids)]
    for r in rel_m[["date", "home_team_id", "away_team_id"]].sort_values("date").itertuples(index=False):
        if r.home_team_id in epl_team_ids:
            club_dates[int(r.home_team_id)].append(r.date)
        if r.away_team_id in epl_team_ids:
            club_dates[int(r.away_team_id)].append(r.date)

    # Full player EB stats across ALL competitions up to end of dataset
    tms_xg = tms[["match_id", "team_id", "xg", "xg_against", "goals_against"]].copy()
    tms_xg["team_xg_diff"] = tms_xg["xg"] - tms_xg["xg_against"]
    tms_xg["gk_xg_prev"] = tms_xg["xg_against"] - tms_xg["goals_against"]

    epl_lu = lineups[lineups["comp"] == "eng"].copy()
    epl_player_ids = set(epl_lu["player_id"].unique())
    pms_sub = pms[pms["player_id"].isin(epl_player_ids)][[
        "match_id", "date", "team_id", "player_id", "minutes_played",
        "npxg", "xa", "key_passes", "progressive_passes", "passes_final_third",
        "shots_inside_box", "tackles_won", "interceptions", "aerials_won", "saves"
    ]].copy()
    pms_sub["date"] = pd.to_datetime(pms_sub["date"])
    pms_sub = pms_sub[~pms_sub["match_id"].isin(bad_epl_ids)].drop_duplicates(["match_id", "team_id", "player_id"])
    pms_sub = pms_sub.merge(tms_xg[["match_id", "team_id", "team_xg_diff", "gk_xg_prev"]], on=["match_id", "team_id"], how="left")
    pms_sub["team_xg_diff"] = pms_sub["team_xg_diff"].fillna(0.0)
    pms_sub["gk_xg_prev"] = pms_sub["gk_xg_prev"].fillna(0.0)
    pms_sub = pms_sub.sort_values("date")

    p_decay = 0.985
    p_state = {}
    p_load = defaultdict(deque)
    max_date_int = int(epl_m["date"].max().value // 86_400_000_000_000)

    for r in pms_sub.itertuples(index=False):
        mn = float(r.minutes_played)
        if mn <= 0:
            continue
        pid = int(r.player_id)
        d_int = int(r.date.value // 86_400_000_000_000)
        p_load[pid].append((d_int, mn))
        while p_load[pid] and d_int - p_load[pid][0][0] > 35:
            p_load[pid].popleft()
        frac = min(1.0, mn / 90.0)
        st = p_state.get(pid)
        if st is None:
            p_state[pid] = [
                mn, float(r.npxg), float(r.xa), float(r.key_passes),
                float(r.progressive_passes), float(r.passes_final_third),
                float(r.shots_inside_box), float(r.tackles_won + r.interceptions),
                float(r.aerials_won), float(r.saves),
                float(r.team_xg_diff) * frac, float(r.gk_xg_prev) * frac, mn,
            ]
        else:
            st[0] = st[0] * p_decay + mn
            st[1] = st[1] * p_decay + float(r.npxg)
            st[2] = st[2] * p_decay + float(r.xa)
            st[3] = st[3] * p_decay + float(r.key_passes)
            st[4] = st[4] * p_decay + float(r.progressive_passes)
            st[5] = st[5] * p_decay + float(r.passes_final_third)
            st[6] = st[6] * p_decay + float(r.shots_inside_box)
            st[7] = st[7] * p_decay + float(r.tackles_won + r.interceptions)
            st[8] = st[8] * p_decay + float(r.aerials_won)
            st[9] = st[9] * p_decay + float(r.saves)
            st[10] = st[10] * p_decay + float(r.team_xg_diff) * frac
            st[11] = st[11] * p_decay + float(r.gk_xg_prev) * frac
            st[12] += mn

    # Team trackers
    STAT_KEYS = [
        "gf", "ga", "gd", "xg", "xga", "xgd", "npxg", "npxga", "npxgd",
        "xa", "pts", "xpts", "shots", "shots_a", "sot", "sot_a",
        "sbox", "bc", "bca", "poss", "fin3", "pbox", "prog", "kp",
        "fin_luck", "gk_luck", "def_act", "err_shot", "win", "draw"
    ]
    DEFAULTS = {
        "gf": 1.35, "ga": 1.35, "gd": 0.0, "xg": 1.35, "xga": 1.35, "xgd": 0.0,
        "npxg": 1.22, "npxga": 1.22, "npxgd": 0.0, "xa": 0.95,
        "pts": 1.35, "xpts": 1.35, "shots": 12.5, "shots_a": 12.5,
        "sot": 4.3, "sot_a": 4.3, "sbox": 7.8, "bc": 1.8, "bca": 1.8,
        "poss": 50.0, "fin3": 40.0, "pbox": 9.0, "prog": 28.0, "kp": 9.5,
        "fin_luck": 0.0, "gk_luck": 0.0, "def_act": 26.0, "err_shot": 0.4,
        "win": 0.37, "draw": 0.25,
    }
    VENUE_KEYS = ["gf", "ga", "gd", "xg", "xga", "xgd", "npxgd", "pts", "xpts", "sot", "sot_a", "poss", "bc", "bca"]
    VENUE_DEFAULTS_H = {**{k: DEFAULTS[k] for k in VENUE_KEYS}, "gf": 1.52, "ga": 1.18, "gd": 0.34, "xg": 1.50, "xga": 1.18, "xgd": 0.32, "npxgd": 0.28, "pts": 1.58, "xpts": 1.55}
    VENUE_DEFAULTS_A = {**{k: DEFAULTS[k] for k in VENUE_KEYS}, "gf": 1.18, "ga": 1.52, "gd": -0.34, "xg": 1.18, "xga": 1.50, "xgd": -0.32, "npxgd": -0.28, "pts": 1.12, "xpts": 1.15}
    FPL_LAG_KEYS = ["bps", "ict", "influence", "creativity", "threat"]
    FPL_LAG_DEFAULTS = {"bps": 220.0, "ict": 52.0, "influence": 220.0, "creativity": 150.0, "threat": 150.0}

    team_all = defaultdict(lambda: EwmaTracker(STAT_KEYS, spans=(5, 10, 25)))
    team_home = defaultdict(lambda: EwmaTracker(VENUE_KEYS, spans=(10,)))
    team_away = defaultdict(lambda: EwmaTracker(VENUE_KEYS, spans=(10,)))
    fpl_lag = defaultdict(lambda: EwmaTracker(FPL_LAG_KEYS, spans=(10,)))

    elo_g, elo_xg = {}, {}
    elo_hist = defaultdict(lambda: deque(maxlen=6))
    prev_season_games = defaultdict(int)
    cur_season_games = defaultdict(int)
    cur_season_pts = defaultdict(float)
    cur_season_xgd = defaultdict(float)
    mgr_tenure = defaultdict(int)
    h2h_hist = defaultdict(lambda: deque(maxlen=5))
    team_meta = {}
    team_latest_fpl = {}
    team_latest_match = {}
    team_core = defaultdict(dict)
    team_core_denom = defaultdict(float)

    # Lineup lookup for core tracking
    lu_by_mt = defaultdict(list)
    for r in epl_lu[["match_id", "team_id", "player_id", "player", "position", "is_starter", "minutes_played", "age", "height_cm"]].itertuples(index=False):
        lu_by_mt[(int(r.match_id), int(r.team_id))].append(r)

    current_season = None
    for _, day_df in epl_m.groupby("date", sort=True):
        season_val = str(day_df["season"].iloc[0])
        if current_season is None:
            current_season = season_val
        elif season_val != current_season:
            prev_season_games = dict(cur_season_games)
            cur_season_games = defaultdict(int)
            cur_season_pts = defaultdict(float)
            cur_season_xgd = defaultdict(float)
            for tid in list(elo_g.keys()):
                elo_g[tid] = 0.75 * elo_g[tid] + 0.25 * 1500.0
                elo_xg[tid] = 0.75 * elo_xg[tid] + 0.25 * 1500.0
            for tid in list(team_core.keys()):
                team_core_denom[tid] *= 0.35
                for pid in list(team_core[tid].keys()):
                    team_core[tid][pid][0] *= 0.35
            current_season = season_val

        for row in day_df.itertuples(index=False):
            mid = int(row.match_id)
            hid, aid = int(row.home_team_id), int(row.away_team_id)
            is_first = (season_val == "1415")
            if hid not in elo_g:
                elo_g[hid] = 1500.0 if is_first else 1410.0
                elo_xg[hid] = 1500.0 if is_first else 1410.0
            if aid not in elo_g:
                elo_g[aid] = 1500.0 if is_first else 1410.0
                elo_xg[aid] = 1500.0 if is_first else 1410.0

            hg, ag = float(row.home_score), float(row.away_score)
            res_h = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
            HOME_ADV = 65.0
            exp_h = 1.0 / (1.0 + 10.0 ** (-((elo_g[hid] + HOME_ADV) - elo_g[aid]) / 400.0))
            mov = log(abs(hg - ag) + 1.0) * (2.2 / ((elo_g[hid] - elo_g[aid]) * 0.001 + 2.2)) if hg != ag else 1.0
            k_g = 20.0 * max(1.0, mov)
            elo_hist[hid].append(elo_g[hid])
            elo_hist[aid].append(elo_g[aid])
            elo_g[hid] += k_g * (res_h - exp_h)
            elo_g[aid] -= k_g * (res_h - exp_h)

            cur_season_games[hid] += 1
            cur_season_games[aid] += 1
            cur_season_pts[hid] += 3.0 if hg > ag else (1.0 if hg == ag else 0.0)
            cur_season_pts[aid] += 3.0 if ag > hg else (1.0 if hg == ag else 0.0)
            mgr_tenure[(hid, str(row.home_manager))] += 1
            mgr_tenure[(aid, str(row.away_manager))] += 1
            h2h_hist[f"{min(hid, aid)}_{max(hid, aid)}"].append(hid if hg > ag else (aid if ag > hg else 0))

            team_meta[hid] = {
                "name": str(row.home_team), "season": season_val, "formation": str(row.home_formation),
                "manager": str(row.home_manager), "venue": str(row.venue),
                "promoted": int(prev_season_games.get(hid, 0) < 15) if season_val != "1415" else 0,
            }
            team_meta[aid] = {
                "name": str(row.away_team), "season": season_val, "formation": str(row.away_formation),
                "manager": str(row.away_manager), "venue": team_meta.get(aid, {}).get("venue", ""),
                "promoted": int(prev_season_games.get(aid, 0) < 15) if season_val != "1415" else 0,
            }
            team_latest_match[hid] = (mid, row.date)
            team_latest_match[aid] = (mid, row.date)

            # Update core squad minutes
            for tid in (hid, aid):
                team_core_denom[tid] = team_core_denom[tid] * 0.88 + 1.0
                cd = team_core[tid]
                for pid in list(cd.keys()):
                    cd[pid][0] *= 0.88
                    if cd[pid][0] < 0.02:
                        del cd[pid]
                for lr in lu_by_mt.get((mid, tid), []):
                    frac = min(1.0, float(lr.minutes_played) / 90.0)
                    pid = int(lr.player_id)
                    pos = str(lr.position)
                    age = float(lr.age) if pd.notna(lr.age) else 26.0
                    hcm = float(lr.height_cm) if pd.notna(lr.height_cm) else 182.0
                    if pid in cd:
                        cd[pid][0] += frac
                        if pos != "Sub":
                            cd[pid][2] = pos
                        cd[pid][3] = age
                        cd[pid][4] = hcm
                    else:
                        cd[pid] = [frac, str(lr.player), pos if pos != "Sub" else "MC", age, hcm]

            hf = fpl_team_map.get((mid, hid))
            af = fpl_team_map.get((mid, aid))
            if hf is not None:
                team_latest_fpl[hid] = hf
            if af is not None:
                team_latest_fpl[aid] = af

            if mid in bad_epl_ids:
                continue
            ht = epl_tms_map.get((mid, hid))
            at = epl_tms_map.get((mid, aid))
            if ht is None or at is None:
                continue

            xg_h, xg_a = float(ht.xg), float(at.xg)
            _, p_d_xg, p_w_xg = poisson_1x2(xg_h, xg_a, max_goals=8)
            xg_res_h = p_w_xg + 0.5 * p_d_xg
            exp_xg_h = 1.0 / (1.0 + 10.0 ** (-((elo_xg[hid] + HOME_ADV) - elo_xg[aid]) / 400.0))
            elo_xg[hid] += 26.0 * (xg_res_h - exp_xg_h)
            elo_xg[aid] -= 26.0 * (xg_res_h - exp_xg_h)
            cur_season_xgd[hid] += (xg_h - xg_a)
            cur_season_xgd[aid] += (xg_a - xg_h)

            def make_obs(t_row, gf_v, ga_v):
                xpts = match_xpoints(float(t_row.xg), float(t_row.xg_against))
                pts = 3.0 if gf_v > ga_v else (1.0 if gf_v == ga_v else 0.0)
                return {
                    "gf": gf_v, "ga": ga_v, "gd": gf_v - ga_v,
                    "xg": float(t_row.xg), "xga": float(t_row.xg_against), "xgd": float(t_row.xg - t_row.xg_against),
                    "npxg": float(t_row.npxg), "npxga": float(t_row.npxg_against), "npxgd": float(t_row.npxg - t_row.npxg_against),
                    "xa": float(t_row.xa), "pts": pts, "xpts": xpts,
                    "shots": float(t_row.shots), "shots_a": float(t_row.shots_against),
                    "sot": float(t_row.shots_on_target), "sot_a": float(t_row.shots_on_target_against),
                    "sbox": float(t_row.shots_inside_box),
                    "bc": float(t_row.big_chances), "bca": float(t_row.big_chances_against),
                    "poss": float(t_row.possession_pct),
                    "fin3": float(t_row.passes_final_third), "pbox": float(t_row.passes_into_box),
                    "prog": float(t_row.progressive_passes), "kp": float(t_row.key_passes),
                    "fin_luck": gf_v - float(t_row.xg), "gk_luck": float(t_row.xg_against) - ga_v,
                    "def_act": float(t_row.tackles_won + t_row.interceptions),
                    "err_shot": float(t_row.errors_leading_to_shot),
                    "win": 1.0 if gf_v > ga_v else 0.0, "draw": 1.0 if gf_v == ga_v else 0.0,
                }

            h_obs = make_obs(ht, hg, ag)
            a_obs = make_obs(at, ag, hg)
            team_all[hid].update(h_obs)
            team_all[aid].update(a_obs)
            team_home[hid].update(h_obs)
            team_away[aid].update(a_obs)

            if hf is not None:
                fpl_lag[hid].update({"bps": float(hf.fpl_bps), "ict": float(hf.fpl_ict), "influence": float(hf.fpl_influence), "creativity": float(hf.fpl_creativity), "threat": float(hf.fpl_threat)})
            if af is not None:
                fpl_lag[aid].update({"bps": float(af.fpl_bps), "ict": float(af.fpl_ict), "influence": float(af.fpl_influence), "creativity": float(af.fpl_creativity), "threat": float(af.fpl_threat)})

    # Empirical Bayes helper
    PRIOR_MINS = 900.0
    PRIOR_RAPM = 1350.0
    OP = {"npxg": 0.11, "xa": 0.09, "kp": 0.90, "prog": 2.80, "fin3": 4.20, "sbox": 0.75, "def_act": 2.70, "aer": 1.60}

    teams_out = {}
    for tid, meta in team_meta.items():
        tname = meta["name"]
        last_mid, last_dt = team_latest_match[tid]
        last_lu = lu_by_mt.get((last_mid, tid), [])
        default_xi = [str(r.player) for r in last_lu if r.is_starter]

        # Build squad list (all players from core + latest matchday squad, enriched with EB per-90 & FPL price)
        fpl_entry = fpl_pl_map.get((last_mid, tid))
        denom = max(1.0, team_core_denom[tid])
        seen_pids = set()
        squad_list = []

        # Collect candidate pids from latest matchday squad + core tracker
        cand_items = []
        for r in last_lu:
            pid = int(r.player_id)
            if pid not in seen_pids:
                seen_pids.add(pid)
                wm_s = team_core[tid][pid][0] if pid in team_core[tid] else (0.5 if r.is_starter else 0.15)
                pos = str(r.position) if str(r.position) != "Sub" else (team_core[tid][pid][2] if pid in team_core[tid] else "MC")
                cand_items.append((pid, str(r.player), pos, float(r.age) if pd.notna(r.age) else 26.0, float(r.height_cm) if pd.notna(r.height_cm) else 182.0, wm_s / denom, bool(r.is_starter)))
        for pid, rec in team_core[tid].items():
            if pid not in seen_pids and (rec[0] / denom) >= 0.08:
                seen_pids.add(pid)
                cand_items.append((pid, rec[1], rec[2], rec[3], rec[4], rec[0] / denom, False))

        for pid, pname, pos, age, hcm, mshare, is_def_st in cand_items:
            st = p_state.get(pid)
            wm = st[0] if st else 0.0
            cm = min(st[12], 15000.0) if st else 1800.0
            d90 = wm + PRIOR_MINS
            npxg_90 = 90.0 * ((st[1] if st else 0.0) + OP["npxg"] * PRIOR_MINS / 90.0) / d90
            xa_90 = 90.0 * ((st[2] if st else 0.0) + OP["xa"] * PRIOR_MINS / 90.0) / d90
            kp_90 = 90.0 * ((st[3] if st else 0.0) + OP["kp"] * PRIOR_MINS / 90.0) / d90
            prog_90 = 90.0 * ((st[4] if st else 0.0) + OP["prog"] * PRIOR_MINS / 90.0) / d90
            fin3_90 = 90.0 * ((st[5] if st else 0.0) + OP["fin3"] * PRIOR_MINS / 90.0) / d90
            sbox_90 = 90.0 * ((st[6] if st else 0.0) + OP["sbox"] * PRIOR_MINS / 90.0) / d90
            def_90 = 90.0 * ((st[7] if st else 0.0) + OP["def_act"] * PRIOR_MINS / 90.0) / d90
            aer_90 = 90.0 * ((st[8] if st else 0.0) + OP["aer"] * PRIOR_MINS / 90.0) / d90
            saves_90 = 90.0 * ((st[9] if st else 0.0) + 2.85 * PRIOR_MINS / 90.0) / d90
            rapm_90 = 90.0 * (st[10] if st else 0.0) / (wm + PRIOR_RAPM)
            gk_prev_90 = 90.0 * (st[11] if st else 0.0) / (wm + PRIOR_RAPM)

            fpl_val, fpl_sel_norm = 5.0, 0.03
            if fpl_entry is not None:
                hit = _match_fpl_player(norm_name(pname), *fpl_entry)
                if hit is not None:
                    fpl_val, fpl_sel_norm = float(hit[0]), float(hit[1])

            squad_list.append({
                "player_id": pid,
                "name": pname,
                "position": pos,
                "age": round(age, 1),
                "height_cm": round(hcm, 1),
                "mins_share": round(min(1.0, mshare), 3),
                "is_default_starter": is_def_st,
                "fpl_val": round(fpl_val, 1),
                "fpl_sel_norm": round(fpl_sel_norm, 4),
                "npxg_90": round(npxg_90, 4),
                "xa_90": round(xa_90, 4),
                "xg_xa_90": round(npxg_90 + xa_90, 4),
                "kp_90": round(kp_90, 3),
                "prog_90": round(prog_90, 3),
                "fin3_90": round(fin3_90, 3),
                "sbox_90": round(sbox_90, 3),
                "def_act_90": round(def_90, 3),
                "aer_90": round(aer_90, 3),
                "saves_90": round(saves_90, 3),
                "rapm_90": round(rapm_90, 4),
                "gk_prev_90": round(gk_prev_90, 4),
                "career_mins": round(cm, 0),
                "mins_7d": 75.0 if is_def_st else 20.0,
                "mins_14d": 150.0 if is_def_st else 45.0,
                "mins_30d": 300.0 if is_def_st else 95.0,
            })

        # Сортируем заявку: сначала стартеры (GK первый), затем по mins_share и fpl_val
        squad_list.sort(key=lambda x: (not x["is_default_starter"], x["position"] != "GK", -x["mins_share"], -x["fpl_val"]))
        squad_list = squad_list[:26]

        lf = team_latest_fpl.get(tid)
        fpl_dict = {
            "top11_val": float(lf.fpl_top11_val) if lf is not None else 63.0,
            "top15_val": float(lf.fpl_top15_val) if lf is not None else 82.0,
            "top3_val": float(lf.fpl_top3_val) if lf is not None else 21.5,
            "sel_share": float(lf.fpl_sel_share) if lf is not None else 0.05,
            "net_tr_share": float(lf.fpl_net_tr_share) if lf is not None else 0.0,
            "star_outflow": float(lf.fpl_star_outflow) if lf is not None else 0.02,
            "star_inflow": float(lf.fpl_star_inflow) if lf is not None else 0.02,
            "n_panic": float(lf.fpl_n_stars_panic_sold) if lf is not None else 0.0,
        }

        gs = cur_season_games.get(tid, 0)
        teams_out[tname] = {
            "team_id": tid,
            "name": tname,
            "last_season": meta["season"],
            "venue": meta["venue"],
            "formation": meta["formation"],
            "manager": meta["manager"],
            "promoted": meta["promoted"],
            "elo_g": round(float(elo_g[tid]), 2),
            "elo_xg": round(float(elo_xg[tid]), 2),
            "elo_mom": round(float(elo_g[tid] - elo_hist[tid][0]) if elo_hist[tid] else 0.0, 2),
            "ewma_all": {sp: dict(team_all[tid].get(sp, DEFAULTS)) for sp in (5, 10, 25)},
            "ewma_home": dict(team_home[tid].get(10, VENUE_DEFAULTS_H)),
            "ewma_away": dict(team_away[tid].get(10, VENUE_DEFAULTS_A)),
            "fpl": fpl_dict,
            "fpl_lag": dict(fpl_lag[tid].get(10, FPL_LAG_DEFAULTS)),
            "season_ppg": round(cur_season_pts[tid] / gs, 3) if gs > 0 else 1.35,
            "season_xgd": round(cur_season_xgd[tid] / gs, 3) if gs > 0 else 0.0,
            "mgr_tenure": float(min(150, mgr_tenure[(tid, meta["manager"])])),
            "rest_days": 7.0,
            "games_14d": 2.0,
            "games_30d": 4.0,
            "default_xi": default_xi[:11],
            "squad": squad_list,
            "injuries": {"red_susp_n": 0.0, "red_susp_share": 0.0, "prev_abs_n": 0.0, "prev_abs_share": 0.0, "prev_abs_xgxa": 0.0, "abs_core_n": 0.0, "abs_mins_share": 0.0, "abs_xgxa": 0.0, "abs_rapm": 0.0, "abs_gk": 0.0},
        }

    store = {
        "dataset_version": "OpenPlay-v0.1.0 + FPL-16-26 + Open-Meteo",
        "snapshot_date": str(epl_m["date"].max().date()),
        "n_teams": len(teams_out),
        "teams": teams_out,
        "h2h": {k: list(v) for k, v in h2h_hist.items()},
    }
    out_path = ML_PROD_DIR / "v3_state_store.pkl"
    with open(out_path, "wb") as f:
        pickle.dump(store, f)
    print(f"Сохранена витрина {out_path.name} ({out_path.stat().st_size / 1024:.1f} КБ, команд={len(teams_out)}, срез={store['snapshot_date']})")
    # Печатаем топ-5 команд по Elo для проверки
    top5 = sorted(teams_out.values(), key=lambda x: x["elo_g"], reverse=True)[:5]
    for t in top5:
        print(f"  {t['name']:15s} | Elo={t['elo_g']:6.1f} | xG-Elo={t['elo_xg']:6.1f} | form={t['formation']} | FPL_top11=£{t['fpl']['top11_val']:4.1f}m | squad={len(t['squad'])}")


if __name__ == "__main__":
    export_portable_models()
    build_latest_state_store()
