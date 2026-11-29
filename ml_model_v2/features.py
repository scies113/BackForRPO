"""
Модуль point-in-time (as-of) генерации признаков для ML v2 на базе OpenPlay (data-v0.1.0).

Гарантия отсутствия data leakage:
- Все признаки для всех матчей даты `d` вычисляются СТРОГО по состояниям,
  обновлённым по матчам с датой < `d` (включая матчи в еврокубках и других лигах
  для истории игроков и расчёта отдыха команд).
- Повреждённые матчи из data_issues.csv (2 матча АПЛ с неполными событиями)
  исключаются из обучающих примеров и из обновления событийных скользящих статистик
  (для Elo используется их официальный счёт).

Режимы признаков (согласно DATA_REVIEW.md §8):
- LEGACY_V1_COLS: 18 признаков legacy-модели (ml_model/dataset.py), воссозданные на OpenPlay
  для честного сравнения V1 vs V2 на одних и тех же матчах.
- GROUP_B_COLS: ранний прогноз (командная история + Elo + xG-Elo + home/away сплиты +
  аналитический Пуассон + усталость с учётом еврокубков + контекст).
- GROUP_C_COLS: предматчевый прогноз с подтверждённым стартовым XI (Group B +
  индивидуальная сила XI с эмпирическим Байесом по всем топ-лигам + on-pitch xG+/- +
  сыгранность XI + усталость конкретных 11 игроков + стартовая схема).
"""

from collections import defaultdict, deque
from math import exp, factorial, log
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OPENPLAY_DIR = ROOT / "ml_model_v2" / "data" / "openplay"


def poisson_1x2(lam_h: float, lam_a: float, max_goals: int = 10) -> Tuple[float, float, float]:
    """Аналитические вероятности (P_away, P_draw, P_home) по независимому Пуассону."""
    lam_h = max(0.15, min(5.0, float(lam_h)))
    lam_a = max(0.15, min(5.0, float(lam_a)))
    ph = [exp(-lam_h) * (lam_h ** k) / factorial(k) for k in range(max_goals + 1)]
    pa = [exp(-lam_a) * (lam_a ** k) / factorial(k) for k in range(max_goals + 1)]
    p_home = 0.0
    p_draw = 0.0
    p_away = 0.0
    for i in range(max_goals + 1):
        for j in range(max_goals + 1):
            p = ph[i] * pa[j]
            if i > j:
                p_home += p
            elif i == j:
                p_draw += p
            else:
                p_away += p
    s = p_home + p_draw + p_away
    if s <= 0:
        return 1 / 3, 1 / 3, 1 / 3
    return p_away / s, p_draw / s, p_home / s


def match_xpoints(xg_for: float, xg_against: float) -> float:
    """Ожидаемые очки за матч из xG по модели Пуассона."""
    p_loss, p_draw, p_win = poisson_1x2(xg_for, xg_against, max_goals=8)
    return 3.0 * p_win + 1.0 * p_draw


def parse_formation(f_str: str) -> Tuple[int, int, int, int]:
    """Парсит схему вида '4231', '3421', '433' -> (n_def, n_mid, n_fwd, is_back3)."""
    if not isinstance(f_str, str):
        return 4, 4, 2, 0
    digits = [int(ch) for ch in f_str if ch.isdigit()]
    if len(digits) < 2:
        return 4, 4, 2, 0
    n_def = digits[0]
    n_fwd = digits[-1]
    n_mid = sum(digits[1:-1]) if len(digits) > 2 else max(0, 10 - n_def - n_fwd)
    return n_def, n_mid, n_fwd, int(n_def == 3 or n_def == 5)


class EwmaTracker:
    """Хранит скользящие EWMA по нескольким окнам (spans) для команды."""

    def __init__(self, keys: List[str], spans: Tuple[int, ...] = (5, 10, 25)):
        self.keys = keys
        self.spans = spans
        self.alphas = {s: 2.0 / (s + 1.0) for s in spans}
        self.values: Dict[int, Dict[str, float]] = {s: {} for s in spans}
        self.count = 0

    def update(self, obs: Dict[str, float]):
        self.count += 1
        for s, alpha in self.alphas.items():
            d = self.values[s]
            if self.count == 1:
                for k in self.keys:
                    d[k] = float(obs[k])
            else:
                # Warm-up adaptive alpha for early matches
                eff_a = max(alpha, 1.0 / self.count)
                for k in self.keys:
                    d[k] = eff_a * float(obs[k]) + (1.0 - eff_a) * d[k]

    def get(self, span: int, defaults: Dict[str, float]) -> Dict[str, float]:
        if self.count == 0:
            return dict(defaults)
        return self.values[span]


def build_openplay_dataset() -> Tuple[pd.DataFrame, Dict[str, List[str]]]:
    """Строит полный point-in-time датасет АПЛ (2014/15–2025/26) без data leakage."""
    matches = pd.read_parquet(OPENPLAY_DIR / "matches.parquet")
    tms = pd.read_parquet(OPENPLAY_DIR / "team_match_stats.parquet")
    lineups = pd.read_parquet(OPENPLAY_DIR / "lineups.parquet")
    pms = pd.read_parquet(OPENPLAY_DIR / "player_match_stats.parquet")
    issues = pd.read_csv(OPENPLAY_DIR / "data_issues.csv")

    bad_epl_ids = set(issues.loc[issues["comp"] == "eng", "match_id"].tolist())

    matches["date"] = pd.to_datetime(matches["date"])
    epl_m = matches[matches["comp"] == "eng"].copy()
    epl_m = epl_m.sort_values(["date", "kickoff", "match_id"]).reset_index(drop=True)

    epl_team_ids = set(epl_m["home_team_id"]).union(set(epl_m["away_team_id"]))
    epl_match_ids = set(epl_m["match_id"])

    # --- 1. Cross-competition club match schedule (for true rest days / fixture congestion) ---
    club_dates = defaultdict(list)  # team_id -> sorted list of (date, comp)
    rel_matches = matches[
        matches["home_team_id"].isin(epl_team_ids) | matches["away_team_id"].isin(epl_team_ids)
    ][["match_id", "comp", "date", "home_team_id", "away_team_id"]].sort_values("date")
    for row in rel_matches.itertuples(index=False):
        if row.home_team_id in epl_team_ids:
            club_dates[row.home_team_id].append((row.date, row.comp))
        if row.away_team_id in epl_team_ids:
            club_dates[row.away_team_id].append((row.date, row.comp))

    # --- 2. Prepare team_match_stats lookup for EPL (and team xG diff for all comps for player RAPM) ---
    tms_xg = tms[["match_id", "team_id", "xg", "xg_against", "goals_for", "goals_against"]].copy()
    tms_xg["team_xg_diff"] = tms_xg["xg"] - tms_xg["xg_against"]
    tms_xg["gk_xg_prev"] = tms_xg["xg_against"] - tms_xg["goals_against"]

    epl_tms = tms[tms["comp"] == "eng"].copy()
    epl_tms_map = {}
    for row in epl_tms.itertuples(index=False):
        epl_tms_map[(row.match_id, row.team_id)] = row

    # --- 3. Prepare EPL starting lineups lookup ---
    epl_lu = lineups[(lineups["comp"] == "eng") & (lineups["is_starter"])].copy()
    starters_map: Dict[Tuple[int, int], List[Tuple[int, str, float, float]]] = defaultdict(list)
    for row in epl_lu[["match_id", "team_id", "player_id", "position", "age", "height_cm"]].itertuples(index=False):
        age = float(row.age) if pd.notna(row.age) else np.nan
        h_cm = float(row.height_cm) if pd.notna(row.height_cm) else np.nan
        starters_map[(row.match_id, row.team_id)].append((int(row.player_id), str(row.position), age, h_cm))

    # --- 4. Prepare cross-competition player_match_stats indexed by date ---
    epl_player_ids = set(epl_lu["player_id"].unique())
    pms_sub = pms[pms["player_id"].isin(epl_player_ids)][[
        "match_id", "date", "team_id", "player_id", "position", "minutes_played",
        "npxg", "xg", "xa", "key_passes", "progressive_passes", "passes_final_third",
        "shots_inside_box", "tackles_won", "interceptions", "aerials_won", "saves", "goals", "assists"
    ]].copy()
    pms_sub["date"] = pd.to_datetime(pms_sub["date"])
    # Exclude known corrupt EPL matches from player event updates
    pms_sub = pms_sub[~pms_sub["match_id"].isin(bad_epl_ids)]
    # Deduplicate (only 1 non-EPL WC row exists)
    pms_sub = pms_sub.drop_duplicates(["match_id", "team_id", "player_id"])
    # Attach team match xG diff & GK prevented goals
    pms_sub = pms_sub.merge(
        tms_xg[["match_id", "team_id", "team_xg_diff", "gk_xg_prev"]],
        on=["match_id", "team_id"],
        how="left",
    )
    pms_sub["team_xg_diff"] = pms_sub["team_xg_diff"].fillna(0.0)
    pms_sub["gk_xg_prev"] = pms_sub["gk_xg_prev"].fillna(0.0)
    pms_sub = pms_sub.sort_values("date").reset_index(drop=True)

    # Convert player_match_stats into a pointer stream sorted by date for fast O(N) point-in-time updates
    pms_dates = pms_sub["date"].values
    pms_records = list(pms_sub.itertuples(index=False))
    pms_ptr = 0
    n_pms = len(pms_records)

    # Player state: exponentially decayed stats (decay=0.985 per appearance -> emphasizes recent ~60 games)
    # Using decayed weighted minutes + stats for Empirical Bayes shrinkage
    p_decay = 0.985
    # dict player_id -> [w_mins, npxg, xa, kp, prog, fin3, sbox, def_act, aer, saves, team_xgd, gk_prev, career_mins]
    player_state: Dict[int, List[float]] = {}
    # Player recent appearances for workload: player_id -> deque of (date_int_days, minutes)
    player_load: Dict[int, deque] = defaultdict(deque)

    def advance_players_before(cutoff_date: pd.Timestamp):
        nonlocal pms_ptr
        cutoff_np = np.datetime64(cutoff_date)
        while pms_ptr < n_pms and pms_dates[pms_ptr] < cutoff_np:
            r = pms_records[pms_ptr]
            pms_ptr += 1
            mins = float(r.minutes_played)
            if mins <= 0:
                continue
            pid = int(r.player_id)
            day_int = int(r.date.value // 86_400_000_000_000)
            dq = player_load[pid]
            dq.append((day_int, mins))
            # Prune older than 35 days only lazily when queried or if long
            while dq and day_int - dq[0][0] > 35:
                dq.popleft()

            st = player_state.get(pid)
            frac = min(1.0, mins / 90.0)
            if st is None:
                player_state[pid] = [
                    mins,
                    float(r.npxg),
                    float(r.xa),
                    float(r.key_passes),
                    float(r.progressive_passes),
                    float(r.passes_final_third),
                    float(r.shots_inside_box),
                    float(r.tackles_won + r.interceptions),
                    float(r.aerials_won),
                    float(r.saves),
                    float(r.team_xg_diff) * frac,
                    float(r.gk_xg_prev) * frac,
                    mins,
                ]
            else:
                st[0] = st[0] * p_decay + mins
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
                st[12] += mins

    # Empirical Bayes priors (per 90 mins, outfield average in EPL)
    PRIOR_MINS = 900.0
    PRIOR_RAPM_MINS = 1350.0
    OUTFIELD_PRIORS = {
        "npxg": 0.11, "xa": 0.09, "kp": 0.90, "prog": 2.80,
        "fin3": 4.20, "sbox": 0.75, "def_act": 2.70, "aer": 1.60, "team_xgd": 0.0
    }
    GK_PRIORS = {"saves": 2.85, "gk_prev": 0.0}

    def summarize_xi(match_id: int, team_id: int, cur_day_int: int, prev_starters_dq: deque) -> Dict[str, float]:
        xi = starters_map.get((match_id, team_id), [])
        if not xi:
            return {}
        cur_pids = {p[0] for p in xi}
        cont_1 = len(cur_pids & prev_starters_dq[-1]) / 11.0 if len(prev_starters_dq) >= 1 else 0.7
        cont_3 = (
            np.mean([len(cur_pids & s) / 11.0 for s in list(prev_starters_dq)[-3:]])
            if len(prev_starters_dq) >= 1 else 0.7
        )

        out_npxg, out_xa, out_xgxa = [], [], []
        out_kp, out_prog, out_fin3, out_sbox, out_def, out_aer, out_rapm = [], [], [], [], [], [], []
        gk_saves, gk_prev = GK_PRIORS["saves"], GK_PRIORS["gk_prev"]
        ages, heights, career_mins = [], [], []
        m7, m14, m30 = 0.0, 0.0, 0.0

        for pid, pos, age, h_cm in xi:
            if not np.isnan(age):
                ages.append(age)
            if not np.isnan(h_cm):
                heights.append(h_cm)

            # Workload strictly before match date
            dq = player_load.get(pid)
            if dq:
                for d_int, mn in dq:
                    diff = cur_day_int - d_int
                    if 0 < diff <= 7:
                        m7 += mn
                    if 0 < diff <= 14:
                        m14 += mn
                    if 0 < diff <= 30:
                        m30 += mn

            st = player_state.get(pid)
            wm = st[0] if st else 0.0
            cm = st[12] if st else 0.0
            career_mins.append(min(cm, 15000.0))

            if pos == "GK":
                denom = wm + PRIOR_MINS
                gk_saves = 90.0 * ((st[9] if st else 0.0) + GK_PRIORS["saves"] * PRIOR_MINS / 90.0) / denom
                gk_prev = 90.0 * ((st[11] if st else 0.0) + GK_PRIORS["gk_prev"] * PRIOR_RAPM_MINS / 90.0) / (wm + PRIOR_RAPM_MINS)
            else:
                denom = wm + PRIOR_MINS
                npxg = 90.0 * ((st[1] if st else 0.0) + OUTFIELD_PRIORS["npxg"] * PRIOR_MINS / 90.0) / denom
                xa = 90.0 * ((st[2] if st else 0.0) + OUTFIELD_PRIORS["xa"] * PRIOR_MINS / 90.0) / denom
                kp = 90.0 * ((st[3] if st else 0.0) + OUTFIELD_PRIORS["kp"] * PRIOR_MINS / 90.0) / denom
                prog = 90.0 * ((st[4] if st else 0.0) + OUTFIELD_PRIORS["prog"] * PRIOR_MINS / 90.0) / denom
                fin3 = 90.0 * ((st[5] if st else 0.0) + OUTFIELD_PRIORS["fin3"] * PRIOR_MINS / 90.0) / denom
                sbox = 90.0 * ((st[6] if st else 0.0) + OUTFIELD_PRIORS["sbox"] * PRIOR_MINS / 90.0) / denom
                defa = 90.0 * ((st[7] if st else 0.0) + OUTFIELD_PRIORS["def_act"] * PRIOR_MINS / 90.0) / denom
                aer = 90.0 * ((st[8] if st else 0.0) + OUTFIELD_PRIORS["aer"] * PRIOR_MINS / 90.0) / denom
                rapm = 90.0 * ((st[10] if st else 0.0) + 0.0) / (wm + PRIOR_RAPM_MINS)

                out_npxg.append(npxg)
                out_xa.append(xa)
                out_xgxa.append(npxg + xa)
                out_kp.append(kp)
                out_prog.append(prog)
                out_fin3.append(fin3)
                out_sbox.append(sbox)
                out_def.append(defa)
                out_aer.append(aer)
                out_rapm.append(rapm)

        top3_xgxa = sum(sorted(out_xgxa, reverse=True)[:3])
        return {
            "xi_npxg_sum": float(sum(out_npxg)),
            "xi_xa_sum": float(sum(out_xa)),
            "xi_top3_xgxa": float(top3_xgxa),
            "xi_kp_sum": float(sum(out_kp)),
            "xi_prog_sum": float(sum(out_prog)),
            "xi_fin3_sum": float(sum(out_fin3)),
            "xi_sbox_sum": float(sum(out_sbox)),
            "xi_def_sum": float(sum(out_def)),
            "xi_aer_sum": float(sum(out_aer)),
            "xi_rapm_mean": float(np.mean(out_rapm)) if out_rapm else 0.0,
            "xi_gk_saves": float(gk_saves),
            "xi_gk_prev": float(gk_prev),
            "xi_cont_1": float(cont_1),
            "xi_cont_3": float(cont_3),
            "xi_mins_7d": float(m7 / 11.0),
            "xi_mins_14d": float(m14 / 11.0),
            "xi_mins_30d": float(m30 / 11.0),
            "xi_avg_age": float(np.mean(ages)) if ages else 26.0,
            "xi_avg_height": float(np.mean(heights)) if heights else 182.0,
            "xi_career_mins": float(np.mean(career_mins)) if career_mins else 3000.0,
        }

    # --- 5. Team-level trackers ---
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

    team_all: Dict[int, EwmaTracker] = defaultdict(lambda: EwmaTracker(STAT_KEYS, spans=(5, 10, 25)))
    team_home: Dict[int, EwmaTracker] = defaultdict(lambda: EwmaTracker(VENUE_KEYS, spans=(10,)))
    team_away: Dict[int, EwmaTracker] = defaultdict(lambda: EwmaTracker(VENUE_KEYS, spans=(10,)))

    # Legacy rolling window=5 stats on OpenPlay (for apples-to-apples V1-OP comparison)
    legacy_cols = ["GoalsScored", "GoalsConceded", "Shots", "ShotsOnTarget", "Corners", "Fouls", "YellowCards", "RedCards"]
    legacy_hist: Dict[int, deque] = defaultdict(lambda: deque(maxlen=5))

    # Elo trackers
    elo_g: Dict[int, float] = {}
    elo_xg: Dict[int, float] = {}
    elo_hist: Dict[int, deque] = defaultdict(lambda: deque(maxlen=6))

    # Season / manager / H2H / previous XI trackers
    prev_season_games: Dict[int, int] = defaultdict(int)
    cur_season_games: Dict[int, int] = defaultdict(int)
    cur_season_pts: Dict[int, float] = defaultdict(float)
    cur_season_xgd: Dict[int, float] = defaultdict(float)
    mgr_tenure: Dict[Tuple[int, str], int] = defaultdict(int)
    h2h_hist: Dict[Tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=5))
    prev_xi: Dict[int, deque] = defaultdict(lambda: deque(maxlen=3))

    # Build deterministic integer encoding of teams for legacy V1-OP
    sorted_teams = sorted(set(epl_m["home_team"]).union(set(epl_m["away_team"])))
    team_name_to_idx = {t: i for i, t in enumerate(sorted_teams)}

    current_season = None
    rows_out = []

    # Process date-by-date to guarantee zero same-day leakage!
    for cur_date, day_df in epl_m.groupby("date", sort=True):
        # 1. Advance all cross-competition player stats strictly BEFORE cur_date
        advance_players_before(cur_date)
        cur_day_int = int(cur_date.value // 86_400_000_000_000)

        # Check season rollover (apply seasonal mean reversion to Elo)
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
            current_season = season_val

        # --- PHASE A: Extract features for all matches on cur_date using ONLY state < cur_date ---
        day_updates = []
        for row in day_df.itertuples(index=False):
            mid = int(row.match_id)
            hid = int(row.home_team_id)
            aid = int(row.away_team_id)

            # Initialize Elo for newly appearing teams (promoted teams start below average after first season)
            is_first_season = (season_val == "1415")
            h_prom = 0 if is_first_season else int(prev_season_games.get(hid, 0) < 15)
            a_prom = 0 if is_first_season else int(prev_season_games.get(aid, 0) < 15)
            if hid not in elo_g:
                elo_g[hid] = 1500.0 if is_first_season else 1410.0
                elo_xg[hid] = 1500.0 if is_first_season else 1410.0
            if aid not in elo_g:
                elo_g[aid] = 1500.0 if is_first_season else 1410.0
                elo_xg[aid] = 1500.0 if is_first_season else 1410.0

            # --- Legacy V1 features ---
            h_leg = list(legacy_hist[hid])
            a_leg = list(legacy_hist[aid])
            feat = {
                "match_id": mid,
                "season": season_val,
                "date": cur_date,
                "home_team_id": hid,
                "away_team_id": aid,
                "home_team": row.home_team,
                "away_team": row.away_team,
                "home_score": int(row.home_score),
                "away_score": int(row.away_score),
                "is_data_issue": int(mid in bad_epl_ids),
                "target": 2 if row.home_score > row.away_score else (0 if row.home_score < row.away_score else 1),
                # Legacy 18 cols
                "leg_HomeTeam_encoded": team_name_to_idx[row.home_team],
                "leg_AwayTeam_encoded": team_name_to_idx[row.away_team],
            }
            for c in legacy_cols:
                feat[f"leg_Home_avg_{c}"] = float(np.mean([x[c] for x in h_leg])) if h_leg else 0.0
                feat[f"leg_Away_avg_{c}"] = float(np.mean([x[c] for x in a_leg])) if a_leg else 0.0

            # --- Group B: Elo ---
            h_eg, a_eg = elo_g[hid], elo_g[aid]
            h_ex, a_ex = elo_xg[hid], elo_xg[aid]
            HOME_ADV = 65.0
            elo_prob_h = 1.0 / (1.0 + 10.0 ** (-((h_eg + HOME_ADV) - a_eg) / 400.0))
            xg_elo_prob_h = 1.0 / (1.0 + 10.0 ** (-((h_ex + HOME_ADV) - a_ex) / 400.0))
            h_elo_mom = h_eg - elo_hist[hid][0] if len(elo_hist[hid]) > 0 else 0.0
            a_elo_mom = a_eg - elo_hist[aid][0] if len(elo_hist[aid]) > 0 else 0.0

            feat.update({
                "h_elo": h_eg, "a_elo": a_eg, "diff_elo": h_eg - a_eg,
                "h_xg_elo": h_ex, "a_xg_elo": a_ex, "diff_xg_elo": h_ex - a_ex,
                "elo_prob_h": elo_prob_h, "xg_elo_prob_h": xg_elo_prob_h,
                "h_elo_mom": h_elo_mom, "a_elo_mom": a_elo_mom, "diff_elo_mom": h_elo_mom - a_elo_mom,
                "h_elo_minus_xg_elo": h_eg - h_ex, "a_elo_minus_xg_elo": a_eg - a_ex,
            })

            # --- Group B: Overall EWMA (spans 5, 10, 25) ---
            for sp in (5, 10, 25):
                hs = team_all[hid].get(sp, DEFAULTS)
                as_ = team_all[aid].get(sp, DEFAULTS)
                for k in ("xg", "xga", "xgd", "npxgd", "gd", "pts", "xpts", "sot", "sot_a", "poss", "fin3", "prog", "bc", "bca", "fin_luck", "gk_luck"):
                    feat[f"h_{k}_{sp}"] = hs[k]
                    feat[f"a_{k}_{sp}"] = as_[k]
                feat[f"diff_xgd_{sp}"] = hs["xgd"] - as_["xgd"]
                feat[f"diff_npxgd_{sp}"] = hs["npxgd"] - as_["npxgd"]
                feat[f"diff_xpts_{sp}"] = hs["xpts"] - as_["xpts"]
                feat[f"diff_pts_{sp}"] = hs["pts"] - as_["pts"]
                feat[f"diff_gd_{sp}"] = hs["gd"] - as_["gd"]
                feat[f"diff_sot_{sp}"] = (hs["sot"] - hs["sot_a"]) - (as_["sot"] - as_["sot_a"])
                feat[f"diff_bc_{sp}"] = (hs["bc"] - hs["bca"]) - (as_["bc"] - as_["bca"])
                feat[f"diff_poss_{sp}"] = hs["poss"] - as_["poss"]
                feat[f"diff_fin3_{sp}"] = hs["fin3"] - as_["fin3"]

            # Extra defensive / shot quality on span 10
            hs10 = team_all[hid].get(10, DEFAULTS)
            as10 = team_all[aid].get(10, DEFAULTS)
            for k in ("xa", "shots", "shots_a", "sbox", "pbox", "kp", "def_act", "err_shot", "win", "draw"):
                feat[f"h_{k}_10"] = hs10[k]
                feat[f"a_{k}_10"] = as10[k]
            feat["sum_draw_rate_10"] = hs10["draw"] + as10["draw"]

            # --- Group B: Separate Venue-Specific EWMA (Home-at-Home / Away-at-Away, span 10) ---
            h_ven = team_home[hid].get(10, VENUE_DEFAULTS_H)
            a_ven = team_away[aid].get(10, VENUE_DEFAULTS_A)
            for k in ("xg", "xga", "xgd", "npxgd", "pts", "xpts", "poss", "bc", "bca"):
                feat[f"hv_{k}_10"] = h_ven[k]
                feat[f"av_{k}_10"] = a_ven[k]
            feat["diff_ven_xgd_10"] = h_ven["xgd"] - a_ven["xgd"]
            feat["diff_ven_npxgd_10"] = h_ven["npxgd"] - a_ven["npxgd"]
            feat["diff_ven_xpts_10"] = h_ven["xpts"] - a_ven["xpts"]

            # --- Group B: Analytical Poisson Expected Goals & 1X2 Probabilities ---
            # Blend overall span-10 & span-25 and venue-specific xG for smooth expected goal rates
            hs25 = team_all[hid].get(25, DEFAULTS)
            as25 = team_all[aid].get(25, DEFAULTS)
            h_att = 0.35 * hs10["xg"] + 0.35 * hs25["xg"] + 0.30 * h_ven["xg"]
            a_def = 0.35 * as10["xga"] + 0.35 * as25["xga"] + 0.30 * a_ven["xga"]
            a_att = 0.35 * as10["xg"] + 0.35 * as25["xg"] + 0.30 * a_ven["xg"]
            h_def = 0.35 * hs10["xga"] + 0.35 * hs25["xga"] + 0.30 * h_ven["xga"]

            # League avg ~1.35; multiply attack*defense/avg with mild home factor
            lam_h = (h_att * a_def) / 1.35 * 1.07
            lam_a = (a_att * h_def) / 1.35 * 0.94
            p_a, p_d, p_h = poisson_1x2(lam_h, lam_a)
            feat.update({
                "lam_home": lam_h,
                "lam_away": lam_a,
                "lam_diff": lam_h - lam_a,
                "lam_total": lam_h + lam_a,
                "poisson_p_away": p_a,
                "poisson_p_draw": p_d,
                "poisson_p_home": p_h,
            })

            # --- Group B: Schedule, Cross-Comp Rest Days, Season Standing & Context ---
            def get_rest(tid: int):
                all_d = [d for d, _ in club_dates[tid] if d < cur_date]
                epl_d = [d for d, c in club_dates[tid] if d < cur_date and c == "eng"]
                days_all = min(21.0, float((cur_date - all_d[-1]).days)) if all_d else 14.0
                days_epl = min(21.0, float((cur_date - epl_d[-1]).days)) if epl_d else 14.0
                g14 = sum(1 for d in all_d if 0 < (cur_date - d).days <= 14)
                g30 = sum(1 for d in all_d if 0 < (cur_date - d).days <= 30)
                return days_all, days_epl, float(g14), float(g30)

            h_ra, h_re, h_g14, h_g30 = get_rest(hid)
            a_ra, a_re, a_g14, a_g30 = get_rest(aid)

            hg_s = cur_season_games[hid]
            ag_s = cur_season_games[aid]
            h_ppg_s = cur_season_pts[hid] / hg_s if hg_s > 0 else 1.35
            a_ppg_s = cur_season_pts[aid] / ag_s if ag_s > 0 else 1.35
            h_xgd_s = cur_season_xgd[hid] / hg_s if hg_s > 0 else 0.0
            a_xgd_s = cur_season_xgd[aid] / ag_s if ag_s > 0 else 0.0

            h2h_key = (min(hid, aid), max(hid, aid))
            h2h_list = list(h2h_hist[h2h_key])
            if h2h_list:
                # Stored as (winner_tid or 0 for draw); compute home team's past PPG in H2H
                h2h_pts = [3.0 if w == hid else (1.0 if w == 0 else 0.0) for w in h2h_list]
                h2h_home_ppg = float(np.mean(h2h_pts))
            else:
                h2h_home_ppg = 1.35

            feat.update({
                "h_rest_all": h_ra, "a_rest_all": a_ra, "diff_rest_all": h_ra - a_ra,
                "h_rest_epl": h_re, "a_rest_epl": a_re,
                "h_g14": h_g14, "a_g14": a_g14, "diff_g14": h_g14 - a_g14,
                "h_g30": h_g30, "a_g30": a_g30, "diff_g30": h_g30 - a_g30,
                "h_promoted": float(h_prom), "a_promoted": float(a_prom),
                "season_mw": float(hg_s + ag_s) / 2.0,
                "h_season_ppg": h_ppg_s, "a_season_ppg": a_ppg_s, "diff_season_ppg": h_ppg_s - a_ppg_s,
                "h_season_xgd": h_xgd_s, "a_season_xgd": a_xgd_s, "diff_season_xgd": h_xgd_s - a_xgd_s,
                "h_mgr_tenure": float(min(150, mgr_tenure[(hid, str(row.home_manager))])),
                "a_mgr_tenure": float(min(150, mgr_tenure[(aid, str(row.away_manager))])),
                "h2h_home_ppg": h2h_home_ppg,
            })

            # --- Group C: Confirmed Starting XI + Formations ---
            h_xi = summarize_xi(mid, hid, cur_day_int, prev_xi[hid])
            a_xi = summarize_xi(mid, aid, cur_day_int, prev_xi[aid])
            for k, v in h_xi.items():
                feat[f"h_{k}"] = v
            for k, v in a_xi.items():
                feat[f"a_{k}"] = v
            for k in (
                "xi_npxg_sum", "xi_xa_sum", "xi_top3_xgxa", "xi_kp_sum",
                "xi_prog_sum", "xi_fin3_sum", "xi_sbox_sum", "xi_def_sum",
                "xi_rapm_mean", "xi_gk_prev", "xi_cont_1", "xi_mins_7d",
                "xi_mins_14d", "xi_avg_age", "xi_career_mins"
            ):
                feat[f"diff_{k}"] = h_xi[k] - a_xi[k]

            h_nd, h_nm, h_nf, h_b3 = parse_formation(row.home_formation)
            a_nd, a_nm, a_nf, a_b3 = parse_formation(row.away_formation)
            feat.update({
                "h_form_def": float(h_nd), "h_form_fwd": float(h_nf), "h_form_back3": float(h_b3),
                "a_form_def": float(a_nd), "a_form_fwd": float(a_nf), "a_form_back3": float(a_b3),
            })

            rows_out.append(feat)
            day_updates.append((row, mid, hid, aid))

        # --- PHASE B: Update states AFTER all matches on cur_date have been processed ---
        for row, mid, hid, aid in day_updates:
            hg = float(row.home_score)
            ag = float(row.away_score)
            res_h = 1.0 if hg > ag else (0.5 if hg == ag else 0.0)
            res_a = 1.0 - res_h

            # Update Goals Elo (always uses official score)
            HOME_ADV = 65.0
            exp_h = 1.0 / (1.0 + 10.0 ** (-((elo_g[hid] + HOME_ADV) - elo_g[aid]) / 400.0))
            mov = log(abs(hg - ag) + 1.0) * (2.2 / ((elo_g[hid] - elo_g[aid]) * 0.001 + 2.2)) if hg != ag else 1.0
            k_g = 20.0 * max(1.0, mov)
            elo_hist[hid].append(elo_g[hid])
            elo_hist[aid].append(elo_g[aid])
            elo_g[hid] += k_g * (res_h - exp_h)
            elo_g[aid] -= k_g * (res_h - exp_h)

            # Update season games / pts / manager / H2H / XI continuity
            cur_season_games[hid] += 1
            cur_season_games[aid] += 1
            cur_season_pts[hid] += 3.0 if hg > ag else (1.0 if hg == ag else 0.0)
            cur_season_pts[aid] += 3.0 if ag > hg else (1.0 if hg == ag else 0.0)
            mgr_tenure[(hid, str(row.home_manager))] += 1
            mgr_tenure[(aid, str(row.away_manager))] += 1
            h2h_key = (min(hid, aid), max(hid, aid))
            h2h_hist[h2h_key].append(hid if hg > ag else (aid if ag > hg else 0))

            h_pids = {p[0] for p in starters_map.get((mid, hid), [])}
            a_pids = {p[0] for p in starters_map.get((mid, aid), [])}
            if len(h_pids) == 11:
                prev_xi[hid].append(h_pids)
            if len(a_pids) == 11:
                prev_xi[aid].append(a_pids)

            # Skip corrupt event stats from updating xG-Elo and event EWMA trackers
            if mid in bad_epl_ids:
                continue

            ht = epl_tms_map.get((mid, hid))
            at = epl_tms_map.get((mid, aid))
            if ht is None or at is None:
                continue

            # Update xG Elo
            xg_h, xg_a = float(ht.xg), float(at.xg)
            _, p_d_xg, p_w_xg = poisson_1x2(xg_h, xg_a, max_goals=8)
            xg_res_h = p_w_xg + 0.5 * p_d_xg
            exp_xg_h = 1.0 / (1.0 + 10.0 ** (-((elo_xg[hid] + HOME_ADV) - elo_xg[aid]) / 400.0))
            k_xg = 26.0
            elo_xg[hid] += k_xg * (xg_res_h - exp_xg_h)
            elo_xg[aid] -= k_xg * (xg_res_h - exp_xg_h)

            cur_season_xgd[hid] += (xg_h - xg_a)
            cur_season_xgd[aid] += (xg_a - xg_h)

            # Update Legacy window=5 trackers
            legacy_hist[hid].append({
                "GoalsScored": hg, "GoalsConceded": ag,
                "Shots": float(ht.shots), "ShotsOnTarget": float(ht.shots_on_target),
                "Corners": float(ht.corners_taken), "Fouls": float(ht.fouls_committed),
                "YellowCards": float(ht.yellow_cards), "RedCards": float(ht.red_cards + ht.second_yellows),
            })
            legacy_hist[aid].append({
                "GoalsScored": ag, "GoalsConceded": hg,
                "Shots": float(at.shots), "ShotsOnTarget": float(at.shots_on_target),
                "Corners": float(at.corners_taken), "Fouls": float(at.fouls_committed),
                "YellowCards": float(at.yellow_cards), "RedCards": float(at.red_cards + at.second_yellows),
            })

            # Update Group B EWMA trackers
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
                    "fin_luck": gf_v - float(t_row.xg),
                    "gk_luck": float(t_row.xg_against) - ga_v,
                    "def_act": float(t_row.tackles_won + t_row.interceptions),
                    "err_shot": float(t_row.errors_leading_to_shot),
                    "win": 1.0 if gf_v > ga_v else 0.0,
                    "draw": 1.0 if gf_v == ga_v else 0.0,
                }

            h_obs = make_obs(ht, hg, ag)
            a_obs = make_obs(at, ag, hg)
            team_all[hid].update(h_obs)
            team_all[aid].update(a_obs)
            team_home[hid].update(h_obs)
            team_away[aid].update(a_obs)

    df = pd.DataFrame(rows_out)
    meta_cols = {
        "match_id", "season", "date", "home_team_id", "away_team_id",
        "home_team", "away_team", "home_score", "away_score", "is_data_issue", "target"
    }
    legacy_cols_list = [c for c in df.columns if c.startswith("leg_")]
    xi_prefixes = ("h_xi_", "a_xi_", "diff_xi_", "h_form_", "a_form_")
    xi_cols = [c for c in df.columns if c.startswith(xi_prefixes)]
    group_b_cols = [c for c in df.columns if c not in meta_cols and not c.startswith("leg_") and c not in xi_cols]
    group_c_cols = group_b_cols + xi_cols

    feature_groups = {
        "legacy_v1": legacy_cols_list,
        "group_b": group_b_cols,
        "group_c": group_c_cols,
    }
    return df, feature_groups


if __name__ == "__main__":
    df, groups = build_openplay_dataset()
    print(f"Построен датасет: {df.shape}")
    for k, v in groups.items():
        print(f"  {k:10s}: {len(v)} признаков, nulls={df[v].isna().sum().sum()}")
    print("Сезоны:", df["season"].value_counts().sort_index().to_dict())
    # Sanity check: correlation of key features with home win
    hw = (df["target"] == 2).astype(float)
    corrs = df[groups["group_c"]].corrwith(hw).abs().sort_values(ascending=False).head(15)
    print("\nТоп-15 признаков по |корреляции| с победой хозяев (Home):")
    print(corrs.round(4).to_string())
