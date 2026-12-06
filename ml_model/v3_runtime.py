"""
Самодостаточный inference-рантайм для ML v3 (V3-B + V3-C) без зависимости от ml_model_v2.

Поддерживает:
- Базовый ранний прогноз (V3-B) только по названиям команд;
- Полную аналитическую настройку матча по датасету (V3-C / V3-B с переопределениями):
  хозяин/гость, нейтральное поле, пустые трибуны, рейтинги Goals-Elo и xG-Elo,
  стартовые составы (до 11 игроков) и схемы, травмированные игроки и КК-дисквалификации,
  усталость/отдых, погодные условия (температура, осадки, ветер, влажность),
  рыночная стоимость и отток в FPL.
"""

from math import exp, factorial, log
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

# Алиасы названий команд (полная обратная совместимость с epl_final.csv, Go API и общепринятыми именами)
TEAM_ALIASES: Dict[str, str] = {
    "man united": "Man Utd",
    "manchester united": "Man Utd",
    "man utd": "Man Utd",
    "manchester city": "Man City",
    "man city": "Man City",
    "nott'm forest": "Nottingham Forest",
    "nottm forest": "Nottingham Forest",
    "nottingham forest": "Nottingham Forest",
    "sheffield united": "Sheff Utd",
    "sheffield utd": "Sheff Utd",
    "sheff utd": "Sheff Utd",
    "west brom": "WBA",
    "west bromwich albion": "WBA",
    "wba": "WBA",
    "spurs": "Tottenham",
    "tottenham hotspur": "Tottenham",
    "tottenham": "Tottenham",
    "wolves": "Wolves",
    "wolverhampton": "Wolves",
    "wolverhampton wanderers": "Wolves",
    "brighton & hove albion": "Brighton",
    "brighton and hove albion": "Brighton",
    "west ham united": "West Ham",
    "newcastle united": "Newcastle",
    "leicester city": "Leicester",
    "leeds united": "Leeds",
    "norwich city": "Norwich",
    "cardiff city": "Cardiff",
    "swansea city": "Swansea",
    "stoke city": "Stoke",
    "hull city": "Hull",
    "luton town": "Luton",
    "ipswich town": "Ipswich",
    "queens park rangers": "QPR",
    "qpr": "QPR",
    "huddersfield town": "Huddersfield",
    "afc bournemouth": "Bournemouth",
    "crystal palace": "Crystal Palace",
    "aston villa": "Aston Villa",
}


def norm_text(s: str) -> str:
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-zA-Z0-9\s']", " ", s).lower()
    return " ".join(s.split())


def resolve_team_name(name: str, known_teams: Dict[str, Any]) -> Optional[str]:
    """Разрешает название команды (включая алиасы и регистр) в каноническое имя OpenPlay."""
    if not name:
        return None
    stripped = name.strip()
    if stripped in known_teams:
        return stripped
    low = stripped.lower()
    if low in TEAM_ALIASES and TEAM_ALIASES[low] in known_teams:
        return TEAM_ALIASES[low]
    for canon in known_teams:
        if canon.lower() == low:
            return canon
    norm_q = norm_text(stripped)
    for canon in known_teams:
        if norm_text(canon) == norm_q:
            return canon
    return None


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


def parse_formation(f_str: Optional[str]) -> Tuple[int, int, int, int]:
    """Парсит схему вида '4231', '4-3-3', '3-4-2-1' -> (n_def, n_mid, n_fwd, is_back3)."""
    if not isinstance(f_str, str):
        return 4, 4, 2, 0
    digits = [int(ch) for ch in f_str if ch.isdigit()]
    if len(digits) < 2:
        return 4, 4, 2, 0
    n_def = digits[0]
    n_fwd = digits[-1]
    n_mid = sum(digits[1:-1]) if len(digits) > 2 else max(0, 10 - n_def - n_fwd)
    return n_def, n_mid, n_fwd, int(n_def == 3 or n_def == 5)


def temperature_scale(probs: np.ndarray, temp: float) -> np.ndarray:
    eps = 1e-12
    logits = np.log(np.clip(probs, eps, 1.0)) / float(temp)
    logits -= logits.max(axis=1, keepdims=True)
    ex = np.exp(logits)
    return ex / ex.sum(axis=1, keepdims=True)


def predict_from_bundle(bundle: dict, feature_dict: Dict[str, float]) -> np.ndarray:
    """Выполняет калиброванное предсказание [P_away, P_draw, P_home] из portable bundle-словаря."""
    cols = bundle["feature_cols"]
    row = [float(feature_dict.get(c, 0.0)) for c in cols]
    X = np.array([row], dtype=np.float64)
    p_lr = bundle["lr"].predict_proba(X)
    p_xgb = bundle["xgb"].predict_proba(X)
    p_hgb = bundle["hgb"].predict_proba(X) if bundle.get("hgb") is not None else p_xgb
    w = bundle["weights"]
    raw = w[0] * p_lr + w[1] * p_xgb + w[2] * p_hgb
    return temperature_scale(raw, bundle["temperature"])[0]


def _match_player_in_squad(query: str, squad: List[dict]) -> Optional[dict]:
    """Находит игрока в заявке команды по точному или нормализованному имени / фамилии."""
    qn = norm_text(query)
    if not qn:
        return None
    for p in squad:
        if norm_text(p["name"]) == qn:
            return p
    q_toks = qn.split()
    q_last = q_toks[-1]
    for p in squad:
        pn = norm_text(p["name"])
        if q_last and q_last in pn.split():
            return p
    for p in squad:
        if qn in norm_text(p["name"]):
            return p
    return None


def _compute_xi_and_injuries(
    team_state: dict,
    xi_override: Optional[List[str]],
    injured_override: Optional[List[str]],
    red_susp_override: Optional[int],
) -> Tuple[Dict[str, float], Dict[str, float], dict]:
    """Вычисляет все признаки стартового XI (Group C), потерь из-за травм и FPL-стоимости XI."""
    squad: List[dict] = team_state.get("squad", [])
    by_name = {p["name"]: p for p in squad}
    default_xi_names: List[str] = team_state.get("default_xi", [p["name"] for p in squad[:11]])
    fpl_top11_val = float(team_state["fpl"].get("top11_val", 63.0))

    # Разрешаем список травмированных / отсутствующих игроков
    injured_set = set()
    injured_resolved_names = []
    if injured_override:
        for nm in injured_override:
            hit = _match_player_in_squad(nm, squad)
            if hit is not None:
                injured_set.add(hit["name"])
                injured_resolved_names.append(hit["name"])

    # Определяем итоговый стартовый XI (11 игроков)
    selected_players: List[dict] = []
    if xi_override and len(xi_override) > 0:
        seen = set()
        for nm in xi_override:
            hit = _match_player_in_squad(nm, squad)
            if hit is not None and hit["name"] not in seen:
                selected_players.append(hit)
                seen.add(hit["name"])
        # Если аналитик указал меньше 11 игроков, дополняем доступными из дефолтного XI / заявки
        if len(selected_players) < 11:
            for nm in default_xi_names + [p["name"] for p in squad]:
                if len(selected_players) >= 11:
                    break
                if nm in by_name and nm not in seen and nm not in injured_set:
                    selected_players.append(by_name[nm])
                    seen.add(nm)
    else:
        # Берём дефолтный XI, автоматически заменяя травмированных лучшими доступными игроками по позиции
        seen = set()
        missing_gk = False
        for nm in default_xi_names:
            p = by_name.get(nm)
            if p is None:
                continue
            if nm in injured_set:
                if p.get("position") == "GK":
                    missing_gk = True
                continue
            selected_players.append(p)
            seen.add(nm)

        # Сначала закрываем вратаря, если основной GK травмирован
        if missing_gk:
            for p in squad:
                if p["name"] not in seen and p["name"] not in injured_set and p.get("position") == "GK":
                    selected_players.append(p)
                    seen.add(p["name"])
                    break

        # Дополняем до 11 лучшими доступными полевыми игроками по mins_share / fpl_val
        avail_outfield = [
            p for p in squad
            if p["name"] not in seen and p["name"] not in injured_set and p.get("position") != "GK"
        ]
        avail_outfield.sort(key=lambda x: (x.get("mins_share", 0.0), x.get("fpl_val", 4.5)), reverse=True)
        for p in avail_outfield:
            if len(selected_players) >= 11:
                break
            selected_players.append(p)
            seen.add(p["name"])

    selected_players = selected_players[:11]
    selected_names = {p["name"] for p in selected_players}

    # --- Признаки стартового XI (Group C) ---
    out_npxg, out_xa, out_xgxa = [], [], []
    out_kp, out_prog, out_fin3, out_sbox, out_def, out_aer, out_rapm = [], [], [], [], [], [], []
    gk_saves, gk_prev = 2.85, 0.0
    ages, heights, career_mins = [], [], []
    m7, m14, m30 = 0.0, 0.0, 0.0
    xi_fpl_val = 0.0
    xi_fpl_sel_share = 0.0
    xi_core_share = 0.0

    for p in selected_players:
        ages.append(float(p.get("age", 26.0)))
        heights.append(float(p.get("height_cm", 182.0)))
        career_mins.append(float(p.get("career_mins", 3000.0)))
        m7 += float(p.get("mins_7d", 75.0))
        m14 += float(p.get("mins_14d", 150.0))
        m30 += float(p.get("mins_30d", 300.0))
        xi_fpl_val += float(p.get("fpl_val", 5.0))
        xi_fpl_sel_share += float(p.get("fpl_sel_norm", 0.05))
        xi_core_share += float(p.get("mins_share", 0.5))

        if p.get("position") == "GK":
            gk_saves = float(p.get("saves_90", 2.85))
            gk_prev = float(p.get("gk_prev_90", 0.0))
        else:
            npxg = float(p.get("npxg_90", 0.11))
            xa = float(p.get("xa_90", 0.09))
            out_npxg.append(npxg)
            out_xa.append(xa)
            out_xgxa.append(npxg + xa)
            out_kp.append(float(p.get("kp_90", 0.90)))
            out_prog.append(float(p.get("prog_90", 2.80)))
            out_fin3.append(float(p.get("fin3_90", 4.20)))
            out_sbox.append(float(p.get("sbox_90", 0.75)))
            out_def.append(float(p.get("def_act_90", 2.70)))
            out_aer.append(float(p.get("aer_90", 1.60)))
            out_rapm.append(float(p.get("rapm_90", 0.0)))

    top3_xgxa = sum(sorted(out_xgxa, reverse=True)[:3])
    def_set = set(default_xi_names)
    cont_1 = len(selected_names & def_set) / 11.0 if def_set else 0.82
    cont_3 = 0.6 * cont_1 + 0.4 * float(team_state.get("base_xi", {}).get("xi_cont_3", 0.78))

    xi_feats = {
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
        "xi_fpl_val": float(xi_fpl_val),
        "xi_fpl_val_ratio": float(min(1.15, xi_fpl_val / max(30.0, fpl_top11_val))),
        "missing_fpl_val": float(max(0.0, fpl_top11_val - xi_fpl_val)),
        "xi_fpl_sel_share": float(min(1.0, xi_fpl_sel_share)),
    }

    # --- Признаки травм / потерь заявки (Injuries Pre + Squad) ---
    abs_core_n = 0.0
    abs_mins_share = 0.0
    abs_xgxa = 0.0
    abs_rapm = 0.0
    abs_gk = 0.0
    bench_mins_share = 0.0
    bench_xgxa = 0.0

    for p in squad:
        sh = float(p.get("mins_share", 0.0))
        if sh < 0.35:
            continue
        xgxa_90 = float(p.get("npxg_90", 0.11)) + float(p.get("xa_90", 0.09))
        rapm_90 = float(p.get("rapm_90", 0.0))
        if p["name"] in injured_set:
            abs_core_n += 1.0
            abs_mins_share += sh
            abs_xgxa += sh * xgxa_90
            abs_rapm += sh * rapm_90
            if p.get("position") == "GK" and sh >= 0.55:
                abs_gk = 1.0
        elif p["name"] not in selected_names:
            bench_mins_share += sh
            bench_xgxa += sh * xgxa_90

    # Если аналитик не передал явных травм, используем базовый срез из последнего тура
    base_inj = team_state.get("injuries", {})
    if not injured_override and not xi_override:
        abs_core_n = float(base_inj.get("abs_core_n", 0.0))
        abs_mins_share = float(base_inj.get("abs_mins_share", 0.0))
        abs_xgxa = float(base_inj.get("abs_xgxa", 0.0))
        abs_rapm = float(base_inj.get("abs_rapm", 0.0))
        abs_gk = float(base_inj.get("abs_gk", 0.0))

    red_n = float(red_susp_override) if red_susp_override is not None else float(base_inj.get("red_susp_n", 0.0))
    red_share = red_n * 0.75 if red_susp_override is not None else float(base_inj.get("red_susp_share", 0.0))

    inj_feats = {
        "red_susp_n": red_n,
        "red_susp_share": red_share,
        "prev_abs_n": abs_core_n if injured_override else float(base_inj.get("prev_abs_n", 0.0)),
        "prev_abs_share": abs_mins_share if injured_override else float(base_inj.get("prev_abs_share", 0.0)),
        "prev_abs_xgxa": abs_xgxa if injured_override else float(base_inj.get("prev_abs_xgxa", 0.0)),
        "abs_core_n": abs_core_n,
        "abs_mins_share": abs_mins_share,
        "abs_xgxa": abs_xgxa,
        "abs_rapm": abs_rapm,
        "abs_gk": abs_gk,
        "bench_mins_share": bench_mins_share,
        "bench_xgxa": bench_xgxa,
        "xi_core_share": float(xi_core_share),
    }

    summary = {
        "starting_xi": [p["name"] for p in selected_players],
        "injured": injured_resolved_names,
        "xi_fpl_val": round(xi_fpl_val, 2),
        "missing_fpl_val": round(xi_feats["missing_fpl_val"], 2),
        "xi_npxg_xa_sum": round(xi_feats["xi_npxg_sum"] + xi_feats["xi_xa_sum"], 2),
        "absent_core_count": int(round(abs_core_n)),
        "absent_xgxa_loss": round(abs_xgxa, 3),
        "red_suspensions": int(round(red_n)),
    }
    return xi_feats, inj_feats, summary


def build_inference_features(store: dict, req: Dict[str, Any]) -> Tuple[Dict[str, float], str, dict]:
    """Собирает полный вектор признаков V3-B/V3-C для пары команд с учётом всех настроек аналитика."""
    teams = store["teams"]
    h_name = resolve_team_name(req.get("home_team", ""), teams)
    a_name = resolve_team_name(req.get("away_team", ""), teams)
    if not h_name:
        raise ValueError(f"Неизвестная домашняя команда: {req.get('home_team')}")
    if not a_name:
        raise ValueError(f"Неизвестная гостевая команда: {req.get('away_team')}")
    if h_name == a_name:
        raise ValueError("Домашняя и гостевая команды не могут совпадать")

    ht = teams[h_name]
    at = teams[a_name]

    feat: Dict[str, float] = {}

    # 1. Elo & xG-Elo (с поддержкой ручной настройки аналитиком!)
    h_eg = float(req["home_elo"]) if req.get("home_elo") is not None else float(ht["elo_g"])
    a_eg = float(req["away_elo"]) if req.get("away_elo") is not None else float(at["elo_g"])
    h_ex = float(req["home_xg_elo"]) if req.get("home_xg_elo") is not None else float(ht["elo_xg"])
    a_ex = float(req["away_xg_elo"]) if req.get("away_xg_elo") is not None else float(at["elo_xg"])

    is_neutral = bool(req.get("is_neutral_venue", False))
    is_empty = bool(req.get("is_empty_stadium", False))
    home_adv = 0.0 if is_neutral else (25.0 if is_empty else 65.0)

    elo_prob_h = 1.0 / (1.0 + 10.0 ** (-((h_eg + home_adv) - a_eg) / 400.0))
    xg_elo_prob_h = 1.0 / (1.0 + 10.0 ** (-((h_ex + home_adv) - a_ex) / 400.0))
    h_elo_mom = float(ht["elo_mom"])
    a_elo_mom = float(at["elo_mom"])

    feat.update({
        "h_elo": h_eg, "a_elo": a_eg, "diff_elo": h_eg - a_eg,
        "h_xg_elo": h_ex, "a_xg_elo": a_ex, "diff_xg_elo": h_ex - a_ex,
        "elo_prob_h": elo_prob_h, "xg_elo_prob_h": xg_elo_prob_h,
        "h_elo_mom": h_elo_mom, "a_elo_mom": a_elo_mom, "diff_elo_mom": h_elo_mom - a_elo_mom,
        "h_elo_minus_xg_elo": h_eg - h_ex, "a_elo_minus_xg_elo": a_eg - a_ex,
    })

    # 2. Общие EWMA (spans 5, 10, 25)
    for sp in (5, 10, 25):
        hs = ht["ewma_all"][sp]
        as_ = at["ewma_all"][sp]
        for k in ("xg", "xga", "xgd", "npxgd", "gd", "pts", "xpts", "sot", "sot_a", "poss", "fin3", "prog", "bc", "bca", "fin_luck", "gk_luck"):
            feat[f"h_{k}_{sp}"] = float(hs[k])
            feat[f"a_{k}_{sp}"] = float(as_[k])
        feat[f"diff_xgd_{sp}"] = float(hs["xgd"] - as_["xgd"])
        feat[f"diff_npxgd_{sp}"] = float(hs["npxgd"] - as_["npxgd"])
        feat[f"diff_xpts_{sp}"] = float(hs["xpts"] - as_["xpts"])
        feat[f"diff_pts_{sp}"] = float(hs["pts"] - as_["pts"])
        feat[f"diff_gd_{sp}"] = float(hs["gd"] - as_["gd"])
        feat[f"diff_sot_{sp}"] = float((hs["sot"] - hs["sot_a"]) - (as_["sot"] - as_["sot_a"]))
        feat[f"diff_bc_{sp}"] = float((hs["bc"] - hs["bca"]) - (as_["bc"] - as_["bca"]))
        feat[f"diff_poss_{sp}"] = float(hs["poss"] - as_["poss"])
        feat[f"diff_fin3_{sp}"] = float(hs["fin3"] - as_["fin3"])

    hs10 = ht["ewma_all"][10]
    as10 = at["ewma_all"][10]
    for k in ("xa", "shots", "shots_a", "sbox", "pbox", "kp", "def_act", "err_shot", "win", "draw"):
        feat[f"h_{k}_10"] = float(hs10[k])
        feat[f"a_{k}_10"] = float(as10[k])
    feat["sum_draw_rate_10"] = float(hs10["draw"] + as10["draw"])

    # 3. Venue-specific EWMA (Home-at-Home / Away-at-Away; при нейтральном поле смешиваем 50/50 с общим)
    h_ven = ht["ewma_home"] if not is_neutral else {k: 0.5 * (ht["ewma_home"][k] + hs10[k]) for k in ht["ewma_home"]}
    a_ven = at["ewma_away"] if not is_neutral else {k: 0.5 * (at["ewma_away"][k] + as10[k]) for k in at["ewma_away"]}
    for k in ("xg", "xga", "xgd", "npxgd", "pts", "xpts", "poss", "bc", "bca"):
        feat[f"hv_{k}_10"] = float(h_ven[k])
        feat[f"av_{k}_10"] = float(a_ven[k])
    feat["diff_ven_xgd_10"] = float(h_ven["xgd"] - a_ven["xgd"])
    feat["diff_ven_npxgd_10"] = float(h_ven["npxgd"] - a_ven["npxgd"])
    feat["diff_ven_xpts_10"] = float(h_ven["xpts"] - a_ven["xpts"])

    # 4. Аналитический Пуассон (с поправкой на дельту Elo при ручной настройке!)
    hs25 = ht["ewma_all"][25]
    as25 = at["ewma_all"][25]
    h_att = 0.35 * hs10["xg"] + 0.35 * hs25["xg"] + 0.30 * h_ven["xg"]
    a_def = 0.35 * as10["xga"] + 0.35 * as25["xga"] + 0.30 * a_ven["xga"]
    a_att = 0.35 * as10["xg"] + 0.35 * as25["xg"] + 0.30 * a_ven["xg"]
    h_def = 0.35 * hs10["xga"] + 0.35 * hs25["xga"] + 0.30 * h_ven["xga"]

    # Учитываем ручное изменение Elo в ожидаемых голах Пуассона
    d_elo_h = (h_eg - float(ht["elo_g"])) / 400.0
    d_elo_a = (a_eg - float(at["elo_g"])) / 400.0
    h_fac = 1.00 if is_neutral else (1.03 if is_empty else 1.07)
    a_fac = 1.00 if is_neutral else (0.97 if is_empty else 0.94)
    lam_h = max(0.25, (h_att * a_def) / 1.35 * h_fac * exp(0.55 * (d_elo_h - d_elo_a)))
    lam_a = max(0.25, (a_att * h_def) / 1.35 * a_fac * exp(0.55 * (d_elo_a - d_elo_h)))
    p_a, p_d, p_h = poisson_1x2(lam_h, lam_a)
    feat.update({
        "lam_home": lam_h, "lam_away": lam_a,
        "lam_diff": lam_h - lam_a, "lam_total": lam_h + lam_a,
        "poisson_p_away": p_a, "poisson_p_draw": p_d, "poisson_p_home": p_h,
    })

    # 5. Расписание, усталость, контекст сезона и H2H
    h_ra = float(req["home_rest_days"]) if req.get("home_rest_days") is not None else float(ht["rest_days"])
    a_ra = float(req["away_rest_days"]) if req.get("away_rest_days") is not None else float(at["rest_days"])
    h_g14 = float(req["home_games_14d"]) if req.get("home_games_14d") is not None else float(ht["games_14d"])
    a_g14 = float(req["away_games_14d"]) if req.get("away_games_14d") is not None else float(at["games_14d"])
    h_g30 = float(req["home_games_30d"]) if req.get("home_games_30d") is not None else float(ht["games_30d"])
    a_g30 = float(req["away_games_30d"]) if req.get("away_games_30d") is not None else float(at["games_30d"])
    h_prom = float(req["home_promoted"]) if req.get("home_promoted") is not None else float(ht["promoted"])
    a_prom = float(req["away_promoted"]) if req.get("away_promoted") is not None else float(at["promoted"])

    h2h_map = store.get("h2h", {})
    h2h_key = f"{min(ht['team_id'], at['team_id'])}_{max(ht['team_id'], at['team_id'])}"
    h2h_list = h2h_map.get(h2h_key, [])
    if h2h_list:
        h2h_pts = [3.0 if w == ht["team_id"] else (1.0 if w == 0 else 0.0) for w in h2h_list]
        h2h_home_ppg = float(np.mean(h2h_pts))
    else:
        h2h_home_ppg = 1.35

    feat.update({
        "h_rest_all": h_ra, "a_rest_all": a_ra, "diff_rest_all": h_ra - a_ra,
        "h_rest_epl": h_ra, "a_rest_epl": a_ra,
        "h_g14": h_g14, "a_g14": a_g14, "diff_g14": h_g14 - a_g14,
        "h_g30": h_g30, "a_g30": a_g30, "diff_g30": h_g30 - a_g30,
        "h_promoted": h_prom, "a_promoted": a_prom,
        "season_mw": float(req.get("season_mw") if req.get("season_mw") is not None else 20.0),
        "h_season_ppg": float(ht["season_ppg"]), "a_season_ppg": float(at["season_ppg"]),
        "diff_season_ppg": float(ht["season_ppg"] - at["season_ppg"]),
        "h_season_xgd": float(ht["season_xgd"]), "a_season_xgd": float(at["season_xgd"]),
        "diff_season_xgd": float(ht["season_xgd"] - at["season_xgd"]),
        "h_mgr_tenure": float(ht["mgr_tenure"]), "a_mgr_tenure": float(at["mgr_tenure"]),
        "h2h_home_ppg": h2h_home_ppg,
    })

    # 6. Стартовый состав (XI), схемы и травмы
    h_xi, h_inj, h_xi_sum = _compute_xi_and_injuries(
        ht, req.get("home_xi"), req.get("home_injured"), req.get("home_red_suspensions")
    )
    a_xi, a_inj, a_xi_sum = _compute_xi_and_injuries(
        at, req.get("away_xi"), req.get("away_injured"), req.get("away_red_suspensions")
    )

    for k, v in h_xi.items():
        feat[f"h_{k}"] = v
        feat[f"a_{k}"] = a_xi[k]
    for k in (
        "xi_npxg_sum", "xi_xa_sum", "xi_top3_xgxa", "xi_kp_sum",
        "xi_prog_sum", "xi_fin3_sum", "xi_sbox_sum", "xi_def_sum",
        "xi_rapm_mean", "xi_gk_prev", "xi_cont_1", "xi_mins_7d",
        "xi_mins_14d", "xi_avg_age", "xi_career_mins",
        "xi_fpl_val", "xi_fpl_val_ratio", "missing_fpl_val", "xi_fpl_sel_share",
    ):
        feat[f"diff_{k}"] = h_xi[k] - a_xi[k]

    h_form = req.get("home_formation") or ht.get("formation", "4231")
    a_form = req.get("away_formation") or at.get("formation", "4231")
    h_nd, _, h_nf, h_b3 = parse_formation(h_form)
    a_nd, _, a_nf, a_b3 = parse_formation(a_form)
    feat.update({
        "h_form_def": float(h_nd), "h_form_fwd": float(h_nf), "h_form_back3": float(h_b3),
        "a_form_def": float(a_nd), "a_form_fwd": float(a_nf), "a_form_back3": float(a_b3),
    })

    for k, v in h_inj.items():
        feat[f"h_{k}"] = v
        feat[f"a_{k}"] = a_inj[k]
        if k != "abs_gk":
            feat[f"diff_{k}"] = v - a_inj[k]

    # 7. Предматчевый FPL-рынок (с поддержкой ручных оверрайдов + автоматический учёт травм в оттоке звёзд!)
    hfp = dict(ht["fpl"])
    afp = dict(at["fpl"])
    if req.get("home_fpl_top11_val") is not None:
        hfp["top11_val"] = float(req["home_fpl_top11_val"])
    if req.get("away_fpl_top11_val") is not None:
        afp["top11_val"] = float(req["away_fpl_top11_val"])
    if req.get("home_fpl_sel_share") is not None:
        hfp["sel_share"] = float(req["home_fpl_sel_share"])
    if req.get("away_fpl_sel_share") is not None:
        afp["sel_share"] = float(req["away_fpl_sel_share"])
    if req.get("home_fpl_star_outflow") is not None:
        hfp["star_outflow"] = float(req["home_fpl_star_outflow"])
    elif req.get("home_injured"):
        # Каждая травма ключевого игрока повышает предматчевый отток звёзд
        hfp["star_outflow"] = min(0.5, hfp["star_outflow"] + 0.04 * h_inj["abs_mins_share"])
    if req.get("away_fpl_star_outflow") is not None:
        afp["star_outflow"] = float(req["away_fpl_star_outflow"])
    elif req.get("away_injured"):
        afp["star_outflow"] = min(0.5, afp["star_outflow"] + 0.04 * a_inj["abs_mins_share"])

    feat["has_fpl"] = 1.0
    for k in ("top11_val", "top15_val", "top3_val", "sel_share", "net_tr_share", "star_outflow", "star_inflow", "n_panic"):
        feat[f"h_fpl_{k}"] = float(hfp[k])
        feat[f"a_fpl_{k}"] = float(afp[k])
        feat[f"diff_fpl_{k}"] = float(hfp[k] - afp[k])
    feat["log_ratio_fpl_sel"] = log((hfp["sel_share"] + 1e-4) / (afp["sel_share"] + 1e-4))
    for k in ("bps", "ict", "threat", "creativity"):
        feat[f"h_fpl_lag_{k}_10"] = float(ht["fpl_lag"][k])
        feat[f"a_fpl_lag_{k}_10"] = float(at["fpl_lag"][k])
        feat[f"diff_fpl_lag_{k}_10"] = float(ht["fpl_lag"][k] - at["fpl_lag"][k])

    # 8. Погода и контекст стадиона
    temp_c = float(req["weather_temp_c"]) if req.get("weather_temp_c") is not None else 11.0
    prec_mm = float(req["weather_precip_mm"]) if req.get("weather_precip_mm") is not None else 0.0
    wind_kmh = float(req["weather_wind_kmh"]) if req.get("weather_wind_kmh") is not None else 14.0
    hum_pct = float(req["weather_humidity_pct"]) if req.get("weather_humidity_pct") is not None else 72.0
    severity = (
        min(1.0, prec_mm / 3.0)
        + min(1.0, max(0.0, wind_kmh - 15.0) / 25.0)
        + min(1.0, max(0.0, 6.0 - temp_c) / 8.0)
    )
    feat.update({
        "wx_temp_c": temp_c,
        "wx_humidity_pct": hum_pct,
        "wx_precip_mm": prec_mm,
        "wx_wind_kmh": wind_kmh,
        "wx_is_rain": float(prec_mm >= 0.4),
        "wx_is_heavy_rain": float(prec_mm >= 2.0),
        "wx_is_high_wind": float(wind_kmh >= 25.0),
        "wx_is_cold": float(temp_c <= 5.0),
        "wx_severity": severity,
        "wx_severity_x_poss_diff": severity * feat["diff_poss_10"],
        "wx_severity_x_elo_diff": severity * feat["diff_elo"] / 100.0,
        "op_weather_wet": float(prec_mm >= 0.4),
        "is_empty_stadium": float(is_empty),
        "is_night_match": float(bool(req.get("is_night_match", False))),
        "month_sin": 0.0,
        "month_cos": 1.0,
        "ref_home_win_rate": 0.45,
        "ref_cards_pg": 3.80,
    })

    # Выбор режима (V3-C при наличии составов/травм/схем, иначе V3-B)
    req_mode = str(req.get("mode") or "auto").lower()
    has_xi_or_inj = bool(
        req.get("home_xi") or req.get("away_xi")
        or req.get("home_injured") or req.get("away_injured")
        or req.get("home_formation") or req.get("away_formation")
    )
    if req_mode in ("v3_b", "v3_c"):
        mode_used = req_mode
    else:
        mode_used = "v3_c" if has_xi_or_inj else "v3_b"

    applied_context = {
        "home_team": h_name,
        "away_team": a_name,
        "mode_used": mode_used,
        "home_elo": round(h_eg, 1),
        "away_elo": round(a_eg, 1),
        "home_xg_elo": round(h_ex, 1),
        "away_xg_elo": round(a_ex, 1),
        "elo_home_win_prob": round(elo_prob_h * 100, 1),
        "expected_goals_home": round(lam_h, 2),
        "expected_goals_away": round(lam_a, 2),
        "home_formation": h_form,
        "away_formation": a_form,
        "is_neutral_venue": is_neutral,
        "is_empty_stadium": is_empty,
        "home_rest_days": round(h_ra, 1),
        "away_rest_days": round(a_ra, 1),
        "home_fpl_top11_val": round(hfp["top11_val"], 1),
        "away_fpl_top11_val": round(afp["top11_val"], 1),
        "weather": {
            "temp_c": round(temp_c, 1),
            "precip_mm": round(prec_mm, 1),
            "wind_kmh": round(wind_kmh, 1),
            "humidity_pct": round(hum_pct, 1),
            "severity": round(severity, 2),
        },
        "home_squad_summary": h_xi_sum,
        "away_squad_summary": a_xi_sum,
    }
    return feat, mode_used, applied_context
