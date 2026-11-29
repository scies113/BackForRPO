"""
Модуль point-in-time (as-of) генерации расширенных признаков ML v3.

Расширяет базовый датасет ML v2 (`features.build_openplay_dataset()`) четырьмя
модульными группами признаков (строго без data leakage, все вычисления по
состояниям с датой < cur_date либо по предматчевым снимкам ДО стартового свистка):

1. `weather_ctx` (Погода + контекст стадиона/времени/судьи):
   - Реальная погода Open-Meteo ERA5 на час начала матча (`weather_epl.parquet`):
     температура, осадки, ветер, влажность, флаги дождя/ветра/холода, индекс тяжести погоды,
     взаимодействие погоды с разницей владения и Elo.
   - OpenPlay `weather_code`, `is_empty_stadium` (COVID 2020/21 без зрителей),
     `is_night_match`, сезонность (`month_sin/cos`), point-in-time статистика судьи.

2. `injuries_pre` (Group B, ДО объявления составов) и `injuries_xi` (Group C, заявка/XI):
   - Point-in-time трекер «основной обоймы» каждой команды (экспоненциально затухающая
     доля минут игрока за ~10–12 матчей + Empirical Bayes `npxG+xA` и `RAPM`).
   - Автоматические дисквалификации за КК/2ЖК из предыдущего матча (доступно в Group B!).
   - Продолжающиеся травмы (ключевые игроки, отсутствовавшие в заявке в прошлом туре, Group B!).
   - Фактические потери из заявки на текущий матч (отсутствуют и в старте, и на скамейке =
     травмы/дисквалификации/болезнь): число, потерянная доля минут, потерянный `npxG+xA`,
     потерянный `RAPM`, отсутствие основного вратаря, ротация на скамейку (Group C!).

3. `fpl_pre` (Group B, предматчевый рынок FPL) и `fpl_xi` (Group C, стоимость XI в FPL):
   - Из `vaastav/Fantasy-Premier-League` (2016/17–2025/26, 100% покрытие на 3 796 матчах):
     стоимость топ-11/топ-15/топ-3 состава (£m), доля владения (`sel_share`),
     нетто-трансферы перед дедлайном, индекс панических продаж звёзд (`star_outflow`,
     прямой предматчевый сигнал о травмах ДО составов!), лаговые EWMA `bps` и `ict_index`.
   - Для стартового XI: рыночная FPL-стоимость 11 стартеров, отношение к топ-11 (`val_ratio`),
     выпавшая стоимость (`missing_fpl_val`), доля популярности стартеров (`xi_fpl_sel_share`).
"""

import math
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

from features import EwmaTracker, build_openplay_dataset
from fetch_fpl import norm_name

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "ml_model_v2" / "data"
OPENPLAY_DIR = DATA_DIR / "openplay"


def _match_fpl_player(op_norm: str, fpl_dict: Dict[str, Tuple[float, float, float]], last_map: Dict[str, List[Tuple[float, float, float]]]):
    """Сопоставляет нормализованное имя игрока OpenPlay со словарём FPL для данного (match_id, team_id)."""
    if op_norm in fpl_dict:
        return fpl_dict[op_norm]
    toks = op_norm.split()
    if not toks:
        return None
    # Попытка по фамилии (последний токен)
    last = toks[-1]
    cands = last_map.get(last)
    if cands:
        if len(cands) == 1:
            return cands[0][1]
        # Если однофамильцы, выбираем по совпадению первой буквы имени или максимальному selected
        first_ch = toks[0][0]
        for nm, rec in cands:
            if nm and nm[0] == first_ch:
                return rec
        return max((rec for _, rec in cands), key=lambda r: r[1])
    # Попытка по первому токену (бразильские/португальские прозвища: Casemiro, Rodri, Fabinho, Alisson...)
    if len(toks) >= 2:
        cands0 = last_map.get(toks[0])
        if cands0 and len(cands0) == 1:
            return cands0[0][1]
    # Подстрочный поиск по фамилии среди ключей FPL
    if len(last) >= 4:
        for fnm, rec in fpl_dict.items():
            if last in fnm:
                return rec
    return None


def build_v3_dataset() -> Tuple[pd.DataFrame, Dict[str, List[str]]]:
    """Строит полный датасет ML v3 (база V2 + Weather/Context + Injuries/Absences + FPL)."""
    # 1. Базовый датасет ML v2 (4 556 матчей АПЛ)
    df_v2, base_groups = build_openplay_dataset()

    # 2. Загружаем дополнительные таблицы OpenPlay, Weather и FPL
    matches = pd.read_parquet(OPENPLAY_DIR / "matches.parquet")
    epl_m = matches[matches["comp"] == "eng"].copy()
    epl_m["date"] = pd.to_datetime(epl_m["date"])
    epl_m = epl_m.sort_values(["date", "kickoff", "match_id"]).reset_index(drop=True)

    lineups = pd.read_parquet(OPENPLAY_DIR / "lineups.parquet")
    epl_lu = lineups[lineups["comp"] == "eng"][
        ["match_id", "team_id", "player_id", "player", "position", "is_starter", "minutes_played", "sent_off"]
    ].copy()

    pms = pd.read_parquet(OPENPLAY_DIR / "player_match_stats.parquet")
    tms = pd.read_parquet(OPENPLAY_DIR / "team_match_stats.parquet")
    issues = pd.read_csv(OPENPLAY_DIR / "data_issues.csv")
    bad_epl_ids = set(issues.loc[issues["comp"] == "eng", "match_id"].tolist())

    weather_df = pd.read_parquet(DATA_DIR / "weather_epl.parquet")
    wx_map = {int(r.match_id): r for r in weather_df.itertuples(index=False)}

    fpl_team_df = pd.read_parquet(DATA_DIR / "fpl_team_match.parquet")
    fpl_team_map = {(int(r.match_id), int(r.team_id)): r for r in fpl_team_df.itertuples(index=False)}

    fpl_pl_df = pd.read_parquet(DATA_DIR / "fpl_player_prematch.parquet")
    # Группируем предматчевых игроков FPL по (match_id, team_id)
    fpl_pl_map: Dict[Tuple[int, int], Tuple[Dict[str, Tuple[float, float, float]], Dict[str, List]]] = {}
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

    # Индекс карточек команд за матч (для судейской статистики)
    epl_tms = tms[tms["comp"] == "eng"][["match_id", "team_id", "yellow_cards", "red_cards", "second_yellows"]].copy()
    match_cards = (
        epl_tms.groupby("match_id")[["yellow_cards", "red_cards", "second_yellows"]]
        .sum()
        .sum(axis=1)
        .to_dict()
    )

    # Индекс заявок (весь matchday squad: стартеры + скамейка) и стартовых XI
    squad_map: Dict[Tuple[int, int], set] = defaultdict(set)
    starter_map: Dict[Tuple[int, int], List[Tuple[int, str, str]]] = defaultdict(list)
    bench_map: Dict[Tuple[int, int], set] = defaultdict(set)
    mins_map: Dict[Tuple[int, int], List[Tuple[int, float, bool, bool]]] = defaultdict(list)
    for r in epl_lu.itertuples(index=False):
        key = (int(r.match_id), int(r.team_id))
        pid = int(r.player_id)
        squad_map[key].add(pid)
        if r.is_starter:
            starter_map[key].append((pid, str(r.position), norm_name(str(r.player))))
        else:
            bench_map[key].add(pid)
        mins_map[key].append((pid, float(r.minutes_played), str(r.position) == "GK", bool(r.sent_off)))

    # Потоковое обновление качества игроков (Empirical Bayes npxG+xA и RAPM, строго < cur_date)
    epl_player_ids = set(epl_lu["player_id"].unique())
    tms_xg = tms[["match_id", "team_id", "xg", "xg_against"]].copy()
    tms_xg["team_xg_diff"] = tms_xg["xg"] - tms_xg["xg_against"]

    pms_sub = pms[pms["player_id"].isin(epl_player_ids)][
        ["match_id", "date", "team_id", "player_id", "minutes_played", "npxg", "xa"]
    ].copy()
    pms_sub["date"] = pd.to_datetime(pms_sub["date"])
    pms_sub = pms_sub[~pms_sub["match_id"].isin(bad_epl_ids)].drop_duplicates(["match_id", "team_id", "player_id"])
    pms_sub = pms_sub.merge(tms_xg[["match_id", "team_id", "team_xg_diff"]], on=["match_id", "team_id"], how="left")
    pms_sub["team_xg_diff"] = pms_sub["team_xg_diff"].fillna(0.0)
    pms_sub = pms_sub.sort_values("date").reset_index(drop=True)
    pms_dates = pms_sub["date"].values
    pms_recs = list(pms_sub.itertuples(index=False))
    pms_ptr = 0
    n_pms = len(pms_recs)

    # player_id -> [w_mins, w_xgxa, w_rapm]
    p_qual: Dict[int, List[float]] = {}
    p_decay = 0.985

    def advance_p_qual(cutoff_date: pd.Timestamp):
        nonlocal pms_ptr
        cutoff_np = np.datetime64(cutoff_date)
        while pms_ptr < n_pms and pms_dates[pms_ptr] < cutoff_np:
            r = pms_recs[pms_ptr]
            pms_ptr += 1
            mn = float(r.minutes_played)
            if mn <= 0:
                continue
            pid = int(r.player_id)
            frac = min(1.0, mn / 90.0)
            st = p_qual.get(pid)
            if st is None:
                p_qual[pid] = [mn, float(r.npxg + r.xa), float(r.team_xg_diff) * frac]
            else:
                st[0] = st[0] * p_decay + mn
                st[1] = st[1] * p_decay + float(r.npxg + r.xa)
                st[2] = st[2] * p_decay + float(r.team_xg_diff) * frac

    def get_player_eb(pid: int) -> Tuple[float, float]:
        st = p_qual.get(pid)
        wm = st[0] if st else 0.0
        xgxa_90 = 90.0 * ((st[1] if st else 0.0) + 0.20 * 900.0 / 90.0) / (wm + 900.0)
        rapm_90 = 90.0 * (st[2] if st else 0.0) / (wm + 1350.0)
        return xgxa_90, rapm_90

    # --- Point-in-time трекеры для новых групп ---
    # 1. Core squad tracker: team_id -> {player_id: [w_mins_share, is_gk_flag]}
    #    team_w_denom[team_id] = накопленный экспоненциально затухающий знаменатель матчей
    CORE_DECAY = 0.88
    team_core: Dict[int, Dict[int, List[float]]] = defaultdict(dict)
    team_core_denom: Dict[int, float] = defaultdict(float)

    # 2. Дисквалификации (КК из прошлого матча) и продолжающиеся травмы (отсутствие в прошлом матче)
    prev_red_players: Dict[int, set] = defaultdict(set)
    prev_absent_info: Dict[int, Tuple[float, float, float]] = defaultdict(lambda: (0.0, 0.0, 0.0))

    # 3. Судейский point-in-time трекер: referee -> [n_matches, n_home_wins, total_cards]
    ref_stats: Dict[str, List[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])

    # 4. Лаговый трекер FPL BPS / ICT (строго < cur_date!)
    FPL_LAG_KEYS = ["bps", "ict", "influence", "creativity", "threat"]
    FPL_LAG_DEFAULTS = {"bps": 220.0, "ict": 52.0, "influence": 220.0, "creativity": 150.0, "threat": 150.0}
    fpl_lag_tracker: Dict[int, EwmaTracker] = defaultdict(lambda: EwmaTracker(FPL_LAG_KEYS, spans=(10,)))

    # Нейтральные значения по умолчанию для FPL (для сезонов 14/15 и 15/16 до старта vaastav)
    FPL_PRE_DEFAULTS = {
        "top11_val": 63.0, "top15_val": 82.0, "top3_val": 21.5,
        "sel_share": 0.05, "net_tr_share": 0.0, "star_outflow": 0.025,
        "star_inflow": 0.025, "n_panic": 0.0,
    }

    # Быстрый доступ к diff_poss_10 и diff_elo из базового датасета V2 (для взаимодействий с погодой!)
    v2_idx = df_v2.set_index("match_id")[["diff_poss_10", "diff_elo"]].to_dict("index")

    current_season = None
    extra_rows = []
    fpl_xi_matched_players = 0
    fpl_xi_total_players = 0

    for cur_date, day_df in epl_m.groupby("date", sort=True):
        advance_p_qual(cur_date)
        season_val = str(day_df["season"].iloc[0])

        # При смене сезона ослабляем память о прошлогоднем ядре состава и сбрасываем прошлые КК/отсутствия
        if current_season is None:
            current_season = season_val
        elif season_val != current_season:
            for tid in list(team_core.keys()):
                team_core_denom[tid] *= 0.35
                for pid in list(team_core[tid].keys()):
                    team_core[tid][pid][0] *= 0.35
                    if team_core[tid][pid][0] < 0.05:
                        del team_core[tid][pid]
            prev_red_players = defaultdict(set)
            prev_absent_info = defaultdict(lambda: (0.0, 0.0, 0.0))
            current_season = season_val

        day_updates = []
        for row in day_df.itertuples(index=False):
            mid = int(row.match_id)
            hid = int(row.home_team_id)
            aid = int(row.away_team_id)

            ex = {"match_id": mid}

            # =========================================================
            # БЛОК 1: ПОГОДА (Open-Meteo ERA5) + КОНТЕКСТ МАТЧА И СУДЬЯ
            # =========================================================
            wx = wx_map.get(mid)
            temp_c = float(wx.wx_temp_c) if (wx is not None and pd.notna(wx.wx_temp_c)) else 11.0
            hum_pct = float(wx.wx_humidity_pct) if (wx is not None and pd.notna(wx.wx_humidity_pct)) else 74.0
            prec_mm = float(wx.wx_precip_mm) if (wx is not None and pd.notna(wx.wx_precip_mm)) else 0.0
            wind_kmh = float(wx.wx_wind_kmh) if (wx is not None and pd.notna(wx.wx_wind_kmh)) else 16.0

            is_rain = float(prec_mm >= 0.4)
            is_heavy_rain = float(prec_mm >= 2.0)
            is_high_wind = float(wind_kmh >= 25.0)
            is_cold = float(temp_c <= 5.0)
            severity = (
                min(1.0, prec_mm / 3.0)
                + min(1.0, max(0.0, wind_kmh - 15.0) / 25.0)
                + min(1.0, max(0.0, 6.0 - temp_c) / 8.0)
            )
            v2_ref = v2_idx.get(mid, {"diff_poss_10": 0.0, "diff_elo": 0.0})

            op_wc = str(row.weather_code) if pd.notna(row.weather_code) else "NA"
            op_wet = float(op_wc in ("2", "6", "7", "1", "3", "4"))

            att = float(row.attendance) if pd.notna(row.attendance) else 35000.0
            is_empty = float(att < 1000.0)

            ko_dt = pd.to_datetime(row.kickoff, errors="coerce")
            ko_hour = float(ko_dt.hour) if pd.notna(ko_dt) else 15.0
            is_night = float(ko_hour >= 19.0)
            m_angle = 2.0 * math.pi * (cur_date.month - 1) / 12.0

            ref_name = str(row.referee) if pd.notna(row.referee) else "UNKNOWN"
            rs = ref_stats[ref_name]
            ref_hwr = (rs[1] + 20.0 * 0.45) / (rs[0] + 20.0)
            ref_cpg = (rs[2] + 20.0 * 3.80) / (rs[0] + 20.0)

            ex.update({
                "wx_temp_c": temp_c,
                "wx_humidity_pct": hum_pct,
                "wx_precip_mm": prec_mm,
                "wx_wind_kmh": wind_kmh,
                "wx_is_rain": is_rain,
                "wx_is_heavy_rain": is_heavy_rain,
                "wx_is_high_wind": is_high_wind,
                "wx_is_cold": is_cold,
                "wx_severity": severity,
                "wx_severity_x_poss_diff": severity * float(v2_ref["diff_poss_10"]),
                "wx_severity_x_elo_diff": severity * float(v2_ref["diff_elo"]) / 100.0,
                "op_weather_wet": op_wet,
                "is_empty_stadium": is_empty,
                "is_night_match": is_night,
                "month_sin": math.sin(m_angle),
                "month_cos": math.cos(m_angle),
                "ref_home_win_rate": ref_hwr,
                "ref_cards_pg": ref_cpg,
            })

            # =========================================================
            # БЛОК 2: ТРАВМЫ, ДИСКВАЛИФИКАЦИИ И ОТСУТСТВУЮЩИЕ ИГРОКИ
            # =========================================================
            def compute_team_injury_feats(tid: int):
                denom = team_core_denom[tid]
                core_dict = team_core[tid]
                # Доля минут каждого игрока за последние ~10–12 матчей (0..1)
                shares = {}
                if denom >= 1.5:
                    for pid, (wm_s, is_gk) in core_dict.items():
                        sh = wm_s / denom
                        if sh >= 0.20:
                            shares[pid] = (sh, is_gk)

                # --- Pre-lineup (Group B): КК из прошлого матча + прошлые отсутствия ---
                red_pids = prev_red_players[tid]
                red_n = float(len(red_pids))
                red_share = float(sum(shares.get(p, (0.5, 0.0))[0] for p in red_pids))
                p_abs_n, p_abs_sh, p_abs_xg = prev_absent_info[tid]

                # --- Confirmed squad/XI (Group C): кто реально отсутствует в заявке / на скамейке ---
                sq = squad_map.get((mid, tid), set())
                st_list = starter_map.get((mid, tid), [])
                st_pids = {p[0] for p in st_list}
                bn_pids = bench_map.get((mid, tid), set())

                abs_n = 0.0
                abs_sh = 0.0
                abs_xgxa = 0.0
                abs_rapm = 0.0
                abs_gk = 0.0
                bench_sh = 0.0
                bench_xgxa = 0.0

                for pid, (sh, is_gk) in shares.items():
                    if sh < 0.35:
                        continue
                    xgxa_90, rapm_90 = get_player_eb(pid)
                    if pid not in sq:
                        # Полностью отсутствует в заявке (травма / дисквалификация / болезнь)!
                        abs_n += 1.0
                        abs_sh += sh
                        abs_xgxa += sh * xgxa_90
                        abs_rapm += sh * rapm_90
                        if is_gk > 0.5 and sh >= 0.55:
                            abs_gk = 1.0
                    elif pid in bn_pids:
                        # Игрок основы на скамейке (ротация / восстановление после травмы)
                        bench_sh += sh
                        bench_xgxa += sh * xgxa_90

                xi_core_sh = float(sum(shares.get(pid, (0.0, 0.0))[0] for pid in st_pids)) if denom >= 1.5 else 7.5

                pre = {
                    "red_susp_n": red_n,
                    "red_susp_share": red_share,
                    "prev_abs_n": p_abs_n,
                    "prev_abs_share": p_abs_sh,
                    "prev_abs_xgxa": p_abs_xg,
                }
                xi_inj = {
                    "abs_core_n": abs_n,
                    "abs_mins_share": abs_sh,
                    "abs_xgxa": abs_xgxa,
                    "abs_rapm": abs_rapm,
                    "abs_gk": abs_gk,
                    "bench_mins_share": bench_sh,
                    "bench_xgxa": bench_xgxa,
                    "xi_core_share": xi_core_sh,
                }
                return pre, xi_inj, (abs_n, abs_sh, abs_xgxa)

            h_inj_pre, h_inj_xi, h_abs_tuple = compute_team_injury_feats(hid)
            a_inj_pre, a_inj_xi, a_abs_tuple = compute_team_injury_feats(aid)

            for k, v in h_inj_pre.items():
                ex[f"h_{k}"] = v
                ex[f"a_{k}"] = a_inj_pre[k]
                ex[f"diff_{k}"] = v - a_inj_pre[k]

            for k, v in h_inj_xi.items():
                ex[f"h_{k}"] = v
                ex[f"a_{k}"] = a_inj_xi[k]
                if k != "abs_gk":
                    ex[f"diff_{k}"] = v - a_inj_xi[k]

            # =========================================================
            # БЛОК 3: FANTASY PREMIER LEAGUE (ПРЕДМАТЧЕВЫЙ РЫНОК + XI)
            # =========================================================
            hf = fpl_team_map.get((mid, hid))
            af = fpl_team_map.get((mid, aid))
            has_fpl = float(hf is not None and af is not None)

            def get_fpl_pre(rec):
                if rec is None:
                    return dict(FPL_PRE_DEFAULTS)
                return {
                    "top11_val": float(rec.fpl_top11_val),
                    "top15_val": float(rec.fpl_top15_val),
                    "top3_val": float(rec.fpl_top3_val),
                    "sel_share": float(rec.fpl_sel_share),
                    "net_tr_share": float(rec.fpl_net_tr_share),
                    "star_outflow": float(rec.fpl_star_outflow),
                    "star_inflow": float(rec.fpl_star_inflow),
                    "n_panic": float(rec.fpl_n_stars_panic_sold),
                }

            hfp = get_fpl_pre(hf)
            afp = get_fpl_pre(af)

            ex["has_fpl"] = has_fpl
            for k in ("top11_val", "top15_val", "top3_val", "sel_share", "net_tr_share", "star_outflow", "star_inflow", "n_panic"):
                ex[f"h_fpl_{k}"] = hfp[k]
                ex[f"a_fpl_{k}"] = afp[k]
                ex[f"diff_fpl_{k}"] = hfp[k] - afp[k]
            ex["log_ratio_fpl_sel"] = math.log((hfp["sel_share"] + 1e-4) / (afp["sel_share"] + 1e-4))

            # Лаговые EWMA(10) командного FPL BPS & ICT (строго < cur_date!)
            hf_lag = fpl_lag_tracker[hid].get(10, FPL_LAG_DEFAULTS)
            af_lag = fpl_lag_tracker[aid].get(10, FPL_LAG_DEFAULTS)
            for k in ("bps", "ict", "threat", "creativity"):
                ex[f"h_fpl_lag_{k}_10"] = hf_lag[k]
                ex[f"a_fpl_lag_{k}_10"] = af_lag[k]
                ex[f"diff_fpl_lag_{k}_10"] = hf_lag[k] - af_lag[k]

            # FPL-стоимость и владение КОНКРЕТНОГО стартового XI (Group C!)
            def get_fpl_xi(tid: int, top11_v: float):
                nonlocal fpl_xi_matched_players, fpl_xi_total_players
                pl_entry = fpl_pl_map.get((mid, tid))
                st_list = starter_map.get((mid, tid), [])
                if pl_entry is None or not st_list:
                    return {
                        "xi_fpl_val": top11_v * 0.90,
                        "xi_fpl_val_ratio": 0.90,
                        "missing_fpl_val": top11_v * 0.10,
                        "xi_fpl_sel_share": 0.78,
                    }
                d_full, d_last = pl_entry
                vals = []
                sel_sum_xi = 0.0
                for _, _, op_nm in st_list:
                    fpl_xi_total_players += 1
                    hit = _match_fpl_player(op_nm, d_full, d_last)
                    if hit is not None:
                        fpl_xi_matched_players += 1
                        vals.append(hit[0])
                        sel_sum_xi += hit[1]
                    else:
                        vals.append(4.8)  # дефолт для редкого молодёжного дебютанта
                xi_v = float(sum(vals))
                ratio = xi_v / max(30.0, top11_v)
                return {
                    "xi_fpl_val": xi_v,
                    "xi_fpl_val_ratio": float(min(1.15, ratio)),
                    "missing_fpl_val": float(max(0.0, top11_v - xi_v)),
                    "xi_fpl_sel_share": float(min(1.0, sel_sum_xi)),
                }

            hfx = get_fpl_xi(hid, hfp["top11_val"])
            afx = get_fpl_xi(aid, afp["top11_val"])
            for k in ("xi_fpl_val", "xi_fpl_val_ratio", "missing_fpl_val", "xi_fpl_sel_share"):
                ex[f"h_{k}"] = hfx[k]
                ex[f"a_{k}"] = afx[k]
                ex[f"diff_{k}"] = hfx[k] - afx[k]

            extra_rows.append(ex)
            day_updates.append((row, mid, hid, aid, h_abs_tuple, a_abs_tuple, hf, af))

        # --- PHASE B: Обновление всех point-in-time трекеров ПОСЛЕ завершения дня ---
        for row, mid, hid, aid, h_abs_t, a_abs_t, hf, af in day_updates:
            # 1. Обновляем судейскую статистику
            ref_name = str(row.referee) if pd.notna(row.referee) else "UNKNOWN"
            rs = ref_stats[ref_name]
            rs[0] += 1.0
            rs[1] += 1.0 if row.home_score > row.away_score else 0.0
            rs[2] += float(match_cards.get(mid, 3.8))

            # 2. Обновляем трекер «основной обоймы», КК и прошлых отсутствий
            for tid, abs_t in ((hid, h_abs_t), (aid, a_abs_t)):
                team_core_denom[tid] = team_core_denom[tid] * CORE_DECAY + 1.0
                cd = team_core[tid]
                for pid in list(cd.keys()):
                    cd[pid][0] *= CORE_DECAY
                    if cd[pid][0] < 0.03:
                        del cd[pid]
                reds = set()
                for pid, mn, is_gk, sent_off in mins_map.get((mid, tid), []):
                    frac = min(1.0, mn / 90.0)
                    if frac > 0:
                        if pid in cd:
                            cd[pid][0] += frac
                            cd[pid][1] = 1.0 if is_gk else cd[pid][1] * 0.5
                        else:
                            cd[pid] = [frac, 1.0 if is_gk else 0.0]
                    if sent_off:
                        reds.add(pid)
                prev_red_players[tid] = reds
                prev_absent_info[tid] = abs_t

            # 3. Обновляем лаговый трекер FPL BPS/ICT (если не дефектный матч)
            if mid not in bad_epl_ids:
                if hf is not None:
                    fpl_lag_tracker[hid].update({
                        "bps": float(hf.fpl_bps), "ict": float(hf.fpl_ict),
                        "influence": float(hf.fpl_influence), "creativity": float(hf.fpl_creativity),
                        "threat": float(hf.fpl_threat),
                    })
                if af is not None:
                    fpl_lag_tracker[aid].update({
                        "bps": float(af.fpl_bps), "ict": float(af.fpl_ict),
                        "influence": float(af.fpl_influence), "creativity": float(af.fpl_creativity),
                        "threat": float(af.fpl_threat),
                    })

    extra_df = pd.DataFrame(extra_rows)
    df_full = df_v2.merge(extra_df, on="match_id", how="left")

    # Формируем модульные группы признаков для чистой абляции
    weather_ctx_cols = [
        "wx_temp_c", "wx_humidity_pct", "wx_precip_mm", "wx_wind_kmh",
        "wx_is_rain", "wx_is_heavy_rain", "wx_is_high_wind", "wx_is_cold",
        "wx_severity", "wx_severity_x_poss_diff", "wx_severity_x_elo_diff",
        "op_weather_wet", "is_empty_stadium", "is_night_match",
        "month_sin", "month_cos", "ref_home_win_rate", "ref_cards_pg",
    ]
    injuries_pre_cols = [
        c for c in extra_df.columns
        if any(c.endswith(suf) for suf in ("_red_susp_n", "_red_susp_share", "_prev_abs_n", "_prev_abs_share", "_prev_abs_xgxa"))
    ]
    injuries_xi_cols = [
        c for c in extra_df.columns
        if any(c.endswith(suf) for suf in ("_abs_core_n", "_abs_mins_share", "_abs_xgxa", "_abs_rapm", "_abs_gk", "_bench_mins_share", "_bench_xgxa", "_xi_core_share"))
    ]
    fpl_pre_cols = [
        c for c in extra_df.columns
        if (c == "has_fpl" or c == "log_ratio_fpl_sel" or "_fpl_" in c)
        and not any(c.endswith(suf) for suf in ("_xi_fpl_val", "_xi_fpl_val_ratio", "_missing_fpl_val", "_xi_fpl_sel_share"))
    ]
    fpl_xi_cols = [
        c for c in extra_df.columns
        if any(c.endswith(suf) for suf in ("_xi_fpl_val", "_xi_fpl_val_ratio", "_missing_fpl_val", "_xi_fpl_sel_share"))
    ]

    groups = {
        **base_groups,
        "weather_ctx": weather_ctx_cols,
        "injuries_pre": injuries_pre_cols,
        "injuries_xi": injuries_xi_cols,
        "fpl_pre": fpl_pre_cols,
        "fpl_xi": fpl_xi_cols,
        # Готовые комбинации
        "v3_b_weather": base_groups["group_b"] + weather_ctx_cols,
        "v3_b_inj": base_groups["group_b"] + injuries_pre_cols,
        "v3_b_fpl": base_groups["group_b"] + fpl_pre_cols,
        "v3_b_all": base_groups["group_b"] + weather_ctx_cols + injuries_pre_cols + fpl_pre_cols,
        "v3_c_weather": base_groups["group_c"] + weather_ctx_cols,
        "v3_c_inj": base_groups["group_c"] + injuries_pre_cols + injuries_xi_cols,
        "v3_c_fpl": base_groups["group_c"] + fpl_pre_cols + fpl_xi_cols,
        "v3_c_all": base_groups["group_c"] + weather_ctx_cols + injuries_pre_cols + injuries_xi_cols + fpl_pre_cols + fpl_xi_cols,
    }
    match_rate = fpl_xi_matched_players / max(1, fpl_xi_total_players)
    print(f"FPL стартовый XI матчинг игроков (2016/17–2025/26): {fpl_xi_matched_players}/{fpl_xi_total_players} ({match_rate*100:.2f}%)")
    return df_full, groups


if __name__ == "__main__":
    df, groups = build_v3_dataset()
    print(f"Построен датасет V3: {df.shape}")
    for k in ["group_b", "group_c", "weather_ctx", "injuries_pre", "injuries_xi", "fpl_pre", "fpl_xi", "v3_b_all", "v3_c_all"]:
        cols = groups[k]
        print(f"  {k:15s}: {len(cols):3d} признаков | nulls={df[cols].isna().sum().sum()}")
    # Корреляции новых признаков с победой хозяев (2016/17–2025/26)
    sub = df[df["season"] >= "1617"]
    hw = (sub["target"] == 2).astype(float)
    new_cols = groups["weather_ctx"] + groups["injuries_pre"] + groups["injuries_xi"] + groups["fpl_pre"] + groups["fpl_xi"]
    corrs = sub[new_cols].corrwith(hw).abs().sort_values(ascending=False).head(20)
    print("\nТоп-20 НОВЫХ признаков по |корреляции| с победой хозяев (2016/17–2025/26):")
    print(corrs.round(4).to_string())
