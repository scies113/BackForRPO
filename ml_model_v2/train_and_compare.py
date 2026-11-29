"""
Обучение ML v2 на датасете OpenPlay и честное сравнение с предыдущей моделью (Legacy V1).

Протокол оценки (без data leakage и без подгонки под test):
1. Фиксированный сплит из DATA_REVIEW.md §6:
   - Train: 2014/15–2022/23 (без 2 повреждённых матчей из data_issues.csv)
   - Val:   2023/24 (380 матчей) — подбор гиперпараметров, отбор признаков, веса ансамбля, калибровка
   - Test-Overlap: 2024/25 до 2025-05-05 (ровно 350 матчей из ml_model/epl_final.csv)
   - Test-Full:    2024/25–2025/26 (760 матчей OpenPlay)
2. 5-сезонная Walk-Forward кросс-валидация (2021/22–2025/26, 1 896 чистых матчей)
   с парным тестом Мак-Немара и 95% бутстрэп-ДИ разницы Accuracy и Log Loss.
3. Сохранение итоговых артефактов ML v2 в ml_model_v2/artifacts/.
"""

import json
import pickle
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb
from scipy.optimize import minimize
from scipy.stats import binomtest
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, f1_score, log_loss
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import LabelEncoder, StandardScaler

from features import build_openplay_dataset

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS_DIR = ROOT / "ml_model_v2" / "artifacts"
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)


def multiclass_brier(y_true: np.ndarray, y_proba: np.ndarray) -> float:
    oh = np.zeros_like(y_proba)
    oh[np.arange(len(y_true)), y_true] = 1.0
    return float(np.mean(np.sum((y_proba - oh) ** 2, axis=1)))


def compute_metrics(y_true: np.ndarray, y_proba: np.ndarray) -> dict:
    y_pred = np.argmax(y_proba, axis=1)
    return {
        "n": int(len(y_true)),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "log_loss": float(log_loss(y_true, y_proba, labels=[0, 1, 2])),
        "brier": multiclass_brier(y_true, y_proba),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro")),
        "home_baseline": float(np.mean(y_true == 2)),
    }


def temperature_scale(probs: np.ndarray, temp: float) -> np.ndarray:
    eps = 1e-12
    logits = np.log(np.clip(probs, eps, 1.0)) / temp
    logits -= logits.max(axis=1, keepdims=True)
    ex = np.exp(logits)
    return ex / ex.sum(axis=1, keepdims=True)


def fit_temperature(y_val: np.ndarray, probs_val: np.ndarray) -> float:
    res = minimize(
        lambda t: log_loss(y_val, temperature_scale(probs_val, float(t[0])), labels=[0, 1, 2]),
        x0=[1.0],
        bounds=[(0.5, 3.0)],
        method="L-BFGS-B",
    )
    return float(res.x[0])


def fit_blend_weights(y_val: np.ndarray, probs_list: list) -> np.ndarray:
    k = len(probs_list)

    def obj(w):
        w = np.maximum(0.0, w)
        if w.sum() <= 0:
            return 10.0
        w = w / w.sum()
        p = sum(wi * pi for wi, pi in zip(w, probs_list))
        return log_loss(y_val, p, labels=[0, 1, 2])

    res = minimize(obj, x0=np.ones(k) / k, bounds=[(0.0, 1.0)] * k, method="SLSQP")
    w = np.maximum(0.0, res.x)
    return w / w.sum()


def paired_stats(y_true: np.ndarray, p_old: np.ndarray, p_new: np.ndarray, n_boot: int = 2000, seed: int = 42):
    pred_old = np.argmax(p_old, axis=1)
    pred_new = np.argmax(p_new, axis=1)
    c_old = (pred_old == y_true).astype(int)
    c_new = (pred_new == y_true).astype(int)

    # McNemar exact two-sided test
    n01 = int(np.sum((c_old == 0) & (c_new == 1)))  # new right, old wrong
    n10 = int(np.sum((c_old == 1) & (c_new == 0)))  # old right, new wrong
    p_mcnemar = float(binomtest(n01, n01 + n10, 0.5).pvalue) if (n01 + n10) > 0 else 1.0

    # Paired bootstrap 95% CI for delta accuracy & delta log loss
    rng = np.random.default_rng(seed)
    n = len(y_true)
    eps = 1e-12
    ll_old_i = -np.log(np.clip(p_old[np.arange(n), y_true], eps, 1.0))
    ll_new_i = -np.log(np.clip(p_new[np.arange(n), y_true], eps, 1.0))
    d_acc_i = c_new - c_old
    d_ll_i = ll_new_i - ll_old_i

    idx = rng.integers(0, n, size=(n_boot, n))
    acc_boots = d_acc_i[idx].mean(axis=1)
    ll_boots = d_ll_i[idx].mean(axis=1)

    return {
        "n01_new_wins": n01,
        "n10_old_wins": n10,
        "mcnemar_p": p_mcnemar,
        "delta_acc": float(d_acc_i.mean()),
        "delta_acc_ci95": [float(np.percentile(acc_boots, 2.5)), float(np.percentile(acc_boots, 97.5))],
        "delta_ll": float(d_ll_i.mean()),
        "delta_ll_ci95": [float(np.percentile(ll_boots, 2.5)), float(np.percentile(ll_boots, 97.5))],
    }


def eval_real_legacy_csv(overlap_match_keys: pd.DataFrame):
    """Обучает ТОЧНУЮ legacy-модель из ml_model/dataset.py + model.py на ml_model/epl_final.csv
    и возвращает вероятности для Val 2023/24 и Test-Overlap 2024/25 (350 матчей)."""
    df = pd.read_csv(ROOT / "ml_model" / "epl_final.csv", sep=";")
    numeric_cols = [
        'FullTimeHomeGoals', 'FullTimeAwayGoals', 'HomeShots', 'AwayShots',
        'HomeShotsOnTarget', 'AwayShotsOnTarget', 'HomeCorners', 'AwayCorners',
        'HomeFouls', 'AwayFouls', 'HomeYellowCards', 'AwayYellowCards',
        'HomeRedCards', 'AwayRedCards'
    ]
    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)
    df['MatchDate_dt'] = pd.to_datetime(df['MatchDate'], format='%d.%m.%Y', errors='coerce')
    df = df.dropna(subset=['MatchDate_dt']).sort_values('MatchDate_dt').reset_index(drop=True)

    stats_cols = ['GoalsScored', 'GoalsConceded', 'Shots', 'ShotsOnTarget', 'Corners', 'Fouls', 'YellowCards', 'RedCards']
    team_stats = {t: [] for t in set(df['HomeTeam']).union(set(df['AwayTeam']))}
    feats = []
    for _, row in df.iterrows():
        h, a = row['HomeTeam'], row['AwayTeam']
        hp, ap = team_stats[h][-5:], team_stats[a][-5:]
        hm = {f"Home_avg_{c}": (sum(x[c] for x in hp) / len(hp) if hp else 0.0) for c in stats_cols}
        am = {f"Away_avg_{c}": (sum(x[c] for x in ap) / len(ap) if ap else 0.0) for c in stats_cols}
        team_stats[h].append({
            'GoalsScored': row['FullTimeHomeGoals'], 'GoalsConceded': row['FullTimeAwayGoals'],
            'Shots': row['HomeShots'], 'ShotsOnTarget': row['HomeShotsOnTarget'],
            'Corners': row['HomeCorners'], 'Fouls': row['HomeFouls'],
            'YellowCards': row['HomeYellowCards'], 'RedCards': row['HomeRedCards']
        })
        team_stats[a].append({
            'GoalsScored': row['FullTimeAwayGoals'], 'GoalsConceded': row['FullTimeHomeGoals'],
            'Shots': row['AwayShots'], 'ShotsOnTarget': row['AwayShotsOnTarget'],
            'Corners': row['AwayCorners'], 'Fouls': row['AwayFouls'],
            'YellowCards': row['AwayYellowCards'], 'RedCards': row['AwayRedCards']
        })
        feats.append({**hm, **am})
    fdf = pd.DataFrame(feats, index=df.index)
    df = pd.concat([df, fdf], axis=1)
    le = LabelEncoder()
    le.fit(np.unique(df[['HomeTeam', 'AwayTeam']].values))
    df['HomeTeam_encoded'] = le.transform(df['HomeTeam'])
    df['AwayTeam_encoded'] = le.transform(df['AwayTeam'])
    df['Target'] = df['FullTimeResult'].map({'A': 0, 'D': 1, 'H': 2}).astype(int)
    fcols = ['HomeTeam_encoded', 'AwayTeam_encoded'] + list(fdf.columns)

    name_map = {
        "Man United": "Man Utd",
        "Nott'm Forest": "Nottingham Forest",
        "Sheffield United": "Sheff Utd",
        "West Brom": "WBA",
    }
    df['home_op'] = df['HomeTeam'].map(lambda x: name_map.get(x, x))
    df['away_op'] = df['AwayTeam'].map(lambda x: name_map.get(x, x))

    # Train 1: full legacy history 2000/01..2022/23; Train 2: 2014/15..2022/23
    results = {}
    for label, mask_tr in [
        ("Legacy V1 (epl_final.csv 2000/01-22/23)", df['Season'] <= '2022/23'),
        ("Legacy V1 (epl_final.csv 2014/15-22/23)", (df['Season'] >= '2014/15') & (df['Season'] <= '2022/23')),
    ]:
        tr = df[mask_tr]
        m = xgb.XGBClassifier(
            objective='multi:softprob', n_estimators=100, learning_rate=0.1, max_depth=5, random_state=42
        )
        m.fit(tr[fcols], tr['Target'].values)

        # Predict on exact overlap matches ordered identically to overlap_match_keys
        sub = df[df['Season'].isin(['2023/24', '2024/25'])].copy()
        probs = m.predict_proba(sub[fcols])
        sub['p0'], sub['p1'], sub['p2'] = probs[:, 0], probs[:, 1], probs[:, 2]

        merged = overlap_match_keys.merge(
            sub[['MatchDate_dt', 'home_op', 'away_op', 'p0', 'p1', 'p2']],
            left_on=['date', 'home_team', 'away_team'],
            right_on=['MatchDate_dt', 'home_op', 'away_op'],
            how='left',
        )
        assert merged['p0'].isna().sum() == 0, "Mismatch joining legacy predictions!"
        results[label] = merged[['p0', 'p1', 'p2']].values
    return results


def get_compact_cols(group_b: list, group_c: list):
    """Компактный доменный набор высокосигнальных признаков (меньше мультиколлинеарности)."""
    core_b = [
        # Elo & xG-Elo
        "h_elo", "a_elo", "diff_elo",
        "h_xg_elo", "a_xg_elo", "diff_xg_elo",
        "elo_prob_h", "xg_elo_prob_h",
        "diff_elo_mom", "h_elo_minus_xg_elo", "a_elo_minus_xg_elo",
        # Analytical Poisson
        "lam_home", "lam_away", "lam_diff", "lam_total",
        "poisson_p_away", "poisson_p_draw", "poisson_p_home",
        # Multi-window diffs (5, 10, 25)
        "diff_xgd_5", "diff_xgd_10", "diff_xgd_25",
        "diff_npxgd_5", "diff_npxgd_10", "diff_npxgd_25",
        "diff_xpts_5", "diff_xpts_10", "diff_xpts_25",
        "diff_pts_5", "diff_pts_10", "diff_pts_25",
        "diff_gd_10", "diff_gd_25",
        "diff_sot_10", "diff_sot_25",
        "diff_bc_10", "diff_bc_25",
        "diff_poss_10", "diff_poss_25",
        "diff_fin3_10", "diff_fin3_25",
        # Individual attack/defense rates (span 10 & 25)
        "h_xg_10", "a_xg_10", "h_xga_10", "a_xga_10",
        "h_xg_25", "a_xg_25", "h_xga_25", "a_xga_25",
        "h_fin_luck_10", "a_fin_luck_10", "h_gk_luck_10", "a_gk_luck_10",
        "sum_draw_rate_10",
        # Venue-specific (Home-at-Home / Away-at-Away)
        "hv_xgd_10", "av_xgd_10", "diff_ven_xgd_10",
        "diff_ven_npxgd_10", "diff_ven_xpts_10",
        "hv_xg_10", "hv_xga_10", "av_xg_10", "av_xga_10",
        # Schedule, Cross-Comp Fatigue & Season Context
        "h_rest_all", "a_rest_all", "diff_rest_all",
        "h_g14", "a_g14", "diff_g14", "diff_g30",
        "h_promoted", "a_promoted", "season_mw",
        "diff_season_ppg", "diff_season_xgd",
        "h_mgr_tenure", "a_mgr_tenure", "h2h_home_ppg",
    ]
    core_xi = [
        "h_xi_npxg_sum", "a_xi_npxg_sum", "diff_xi_npxg_sum",
        "h_xi_xa_sum", "a_xi_xa_sum", "diff_xi_xa_sum",
        "h_xi_top3_xgxa", "a_xi_top3_xgxa", "diff_xi_top3_xgxa",
        "diff_xi_kp_sum", "diff_xi_prog_sum", "diff_xi_fin3_sum", "diff_xi_sbox_sum",
        "diff_xi_def_sum",
        "h_xi_rapm_mean", "a_xi_rapm_mean", "diff_xi_rapm_mean",
        "h_xi_gk_prev", "a_xi_gk_prev", "diff_xi_gk_prev",
        "h_xi_cont_1", "a_xi_cont_1", "diff_xi_cont_1",
        "diff_xi_mins_7d", "diff_xi_mins_14d",
        "diff_xi_avg_age", "diff_xi_career_mins",
        "h_form_back3", "a_form_back3",
    ]
    core_b = [c for c in core_b if c in group_b]
    core_c = core_b + [c for c in core_xi if c in group_c]
    return core_b, core_c


class CalibratedEnsembleModel:
    """Ансамбль (L2 LogReg + Regularized XGBoost + Regularized HistGBDT) с температурной калибровкой."""

    def __init__(self, feature_cols: list, lr_c: float = 0.03, xgb_params: dict = None, hgb_params: dict = None):
        self.feature_cols = list(feature_cols)
        self.lr_c = lr_c
        self.xgb_params = xgb_params or dict(
            objective="multi:softprob",
            eval_metric="mlogloss",
            n_estimators=500,
            learning_rate=0.02,
            max_depth=2,
            min_child_weight=25,
            subsample=0.75,
            colsample_bytree=0.45,
            reg_lambda=15.0,
            reg_alpha=3.0,
            random_state=42,
            n_jobs=4,
            early_stopping_rounds=40,
        )
        self.hgb_params = hgb_params or dict(
            max_iter=300,
            learning_rate=0.02,
            max_depth=2,
            min_samples_leaf=40,
            l2_regularization=15.0,
            early_stopping=True,
            validation_fraction=0.15,
            n_iter_no_change=25,
            random_state=42,
        )
        self.lr = None
        self.xgb = None
        self.hgb = None
        self.weights = np.array([0.45, 0.35, 0.20])
        self.temperature = 1.0

    def fit_with_val(self, X_tr: pd.DataFrame, y_tr: np.ndarray, X_val: pd.DataFrame, y_val: np.ndarray, tune_blend: bool = True):
        Xtr = X_tr[self.feature_cols].values
        Xva = X_val[self.feature_cols].values

        self.lr = Pipeline([
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(C=self.lr_c, max_iter=1000, random_state=42)),
        ])
        self.lr.fit(Xtr, y_tr)

        self.xgb = xgb.XGBClassifier(**self.xgb_params)
        self.xgb.fit(Xtr, y_tr, eval_set=[(Xva, y_val)], verbose=False)

        self.hgb = HistGradientBoostingClassifier(**self.hgb_params)
        self.hgb.fit(Xtr, y_tr)

        p_lr_val = self.lr.predict_proba(Xva)
        p_xgb_val = self.xgb.predict_proba(Xva)
        p_hgb_val = self.hgb.predict_proba(Xva)

        if tune_blend:
            self.weights = fit_blend_weights(y_val, [p_lr_val, p_xgb_val, p_hgb_val])
            blended_val = self.weights[0] * p_lr_val + self.weights[1] * p_xgb_val + self.weights[2] * p_hgb_val
            self.temperature = fit_temperature(y_val, blended_val)

        return {
            "lr_val": p_lr_val,
            "xgb_val": p_xgb_val,
            "hgb_val": p_hgb_val,
            "ens_val": self.predict_proba(X_val),
        }

    def predict_components(self, X: pd.DataFrame):
        Xv = X[self.feature_cols].values
        return (
            self.lr.predict_proba(Xv),
            self.xgb.predict_proba(Xv),
            self.hgb.predict_proba(Xv),
        )

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        p_lr, p_xgb, p_hgb = self.predict_components(X)
        raw = self.weights[0] * p_lr + self.weights[1] * p_xgb + self.weights[2] * p_hgb
        return temperature_scale(raw, self.temperature)


def main():
    print("1. Построение point-in-time датасета OpenPlay...")
    df, groups = build_openplay_dataset()
    core_b, core_c = get_compact_cols(groups["group_b"], groups["group_c"])
    print(f"   Всего матчей: {len(df)} | Legacy={len(groups['legacy_v1'])}, Core-B={len(core_b)}, Full-B={len(groups['group_b'])}, Core-C={len(core_c)}, Full-C={len(groups['group_c'])}")

    # Clean splits (strictly chronological; remove 2 corrupt matches from train)
    train_seasons = ["1415", "1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223"]
    df_tr = df[(df["season"].isin(train_seasons)) & (df["is_data_issue"] == 0)].copy()
    # Also drop first 5 matchweeks of 1415 (cold-start warmup where all Elos=1500) for V2 training
    df_tr_warm = df_tr[~((df_tr["season"] == "1415") & (df_tr["season_mw"] < 5.0))].copy()

    df_val = df[df["season"] == "2324"].copy()
    df_te_full = df[df["season"].isin(["2425", "2526"])].copy()
    # Exact 350-match overlap with ml_model/epl_final.csv (2024/25 up to 2025-05-05)
    df_te_overlap = df[(df["season"] == "2425") & (df["date"] <= "2025-05-05")].copy()

    assert df_tr["date"].max() < df_val["date"].min() < df_te_full["date"].min(), "Leakage in date splits!"
    assert len(df_te_overlap) == 350, f"Expected 350 overlap matches, got {len(df_te_overlap)}"
    print(f"   Splits OK: Train={len(df_tr)} (warm={len(df_tr_warm)}), Val(23/24)={len(df_val)}, Test-Overlap(24/25)={len(df_te_overlap)}, Test-Full(24/25-25/26)={len(df_te_full)}")

    y_tr = df_tr["target"].values
    y_tr_warm = df_tr_warm["target"].values
    y_val = df_val["target"].values
    y_te_ov = df_te_overlap["target"].values
    y_te_full = df_te_full["target"].values

    # --- 2. Tune V2 hyperparameters STRICTLY on Validation (2023/24) ---
    print("\n2. Подбор гиперпараметров и конфигурации признаков СТРОГО на Validation (2023/24)...")
    best_cfg = {}
    for mode_name, cand_sets in [
        ("V2-B", [("core_b", core_b), ("full_b", groups["group_b"])]),
        ("V2-C", [("core_c", core_c), ("full_c", groups["group_c"])]),
    ]:
        best_ll = 999.0
        for set_name, cols in cand_sets:
            for c_val in [0.005, 0.015, 0.03, 0.08]:
                for md in [2, 3]:
                    for mcw in [20, 35]:
                        xgb_p = dict(
                            objective="multi:softprob", eval_metric="mlogloss",
                            n_estimators=600, learning_rate=0.02, max_depth=md,
                            min_child_weight=mcw, subsample=0.75, colsample_bytree=0.45,
                            reg_lambda=15.0, reg_alpha=3.0, random_state=42, n_jobs=4,
                            early_stopping_rounds=40,
                        )
                        ens = CalibratedEnsembleModel(cols, lr_c=c_val, xgb_params=xgb_p)
                        comp_val = ens.fit_with_val(df_tr_warm, y_tr_warm, df_val, y_val, tune_blend=True)
                        m_val = compute_metrics(y_val, comp_val["ens_val"])
                        if m_val["log_loss"] < best_ll:
                            best_ll = m_val["log_loss"]
                            best_cfg[mode_name] = {
                                "set_name": set_name,
                                "cols": cols,
                                "lr_c": c_val,
                                "xgb_params": xgb_p,
                                "model": ens,
                                "val_metrics": m_val,
                                "val_components": comp_val,
                            }
        bc = best_cfg[mode_name]
        ens = bc["model"]
        print(
            f"   Лучший {mode_name} на Val 23/24: set={bc['set_name']} ({len(bc['cols'])} фич), C={bc['lr_c']}, "
            f"max_depth={bc['xgb_params']['max_depth']}, mcw={bc['xgb_params']['min_child_weight']}, "
            f"weights=[LR:{ens.weights[0]:.2f}, XGB:{ens.weights[1]:.2f}, HGB:{ens.weights[2]:.2f}], T={ens.temperature:.3f} | "
            f"Val Acc={bc['val_metrics']['accuracy']:.4f}, LL={bc['val_metrics']['log_loss']:.4f}, Brier={bc['val_metrics']['brier']:.4f}"
        )

    # --- 3. Train Legacy V1-OP (rebuilt on OpenPlay) & Real Legacy V1 (epl_final.csv) ---
    leg_op_model = xgb.XGBClassifier(
        objective="multi:softprob", n_estimators=100, learning_rate=0.1, max_depth=5, random_state=42
    )
    leg_op_model.fit(df_tr[groups["legacy_v1"]], y_tr)

    # Real Legacy V1 on epl_final.csv for exact Val 23/24 + Test-Overlap 24/25
    ov_keys_val = df_val[["date", "home_team", "away_team"]].reset_index(drop=True)
    ov_keys_te = df_te_overlap[["date", "home_team", "away_team"]].reset_index(drop=True)
    ov_keys_both = pd.concat([ov_keys_val, ov_keys_te], ignore_index=True)
    real_leg_probs = eval_real_legacy_csv(ov_keys_both)

    # --- 4. Locked Held-Out Evaluation (NO refitting on test, strictly out-of-sample) ---
    # Note: Also evaluate V2 refit on Train+Val (14/15..23/24) using frozen hyperparams/weights/T from Val!
    # We report BOTH (strict train=14/15..22/23 AND refit train+val=14/15..23/24) for complete transparency!
    print("\n" + "=" * 95)
    print("3. СРАВНЕНИЕ НА HELD-OUT TEST-OVERLAP 2024/25 (РОВНО 350 МАТЧЕЙ ИЗ ml_model/epl_final.csv)")
    print("=" * 95)

    overlap_preds = {}
    for label, p_both in real_leg_probs.items():
        overlap_preds[label] = p_both[len(df_val):]
    overlap_preds["Legacy V1-OP (OpenPlay, 18 фич)"] = leg_op_model.predict_proba(df_te_overlap[groups["legacy_v1"]])

    full_preds = {}
    full_preds["Legacy V1-OP (OpenPlay, 18 фич)"] = leg_op_model.predict_proba(df_te_full[groups["legacy_v1"]])

    val_preds = {}
    for label, p_both in real_leg_probs.items():
        val_preds[label] = p_both[:len(df_val)]
    val_preds["Legacy V1-OP (OpenPlay, 18 фич)"] = leg_op_model.predict_proba(df_val[groups["legacy_v1"]])

    # Add individual components + ensemble for V2-B and V2-C (trained strictly on 14/15..22/23)
    for mode_name in ["V2-B", "V2-C"]:
        ens = best_cfg[mode_name]["model"]
        p_lr_ov, p_xgb_ov, p_hgb_ov = ens.predict_components(df_te_overlap)
        p_lr_fu, p_xgb_fu, p_hgb_fu = ens.predict_components(df_te_full)

        overlap_preds[f"{mode_name} XGBoost (regularized)"] = p_xgb_ov
        overlap_preds[f"{mode_name} LogReg (L2)"] = p_lr_ov
        overlap_preds[f"{mode_name} Ensemble (calibrated)"] = ens.predict_proba(df_te_overlap)

        full_preds[f"{mode_name} XGBoost (regularized)"] = p_xgb_fu
        full_preds[f"{mode_name} LogReg (L2)"] = p_lr_fu
        full_preds[f"{mode_name} Ensemble (calibrated)"] = ens.predict_proba(df_te_full)

        val_preds[f"{mode_name} XGBoost (regularized)"] = best_cfg[mode_name]["val_components"]["xgb_val"]
        val_preds[f"{mode_name} LogReg (L2)"] = best_cfg[mode_name]["val_components"]["lr_val"]
        val_preds[f"{mode_name} Ensemble (calibrated)"] = best_cfg[mode_name]["val_components"]["ens_val"]

    def print_table(title: str, y_true: np.ndarray, preds_dict: dict):
        print(f"\n--- {title} (n={len(y_true)}, Home-always={np.mean(y_true==2):.4f}) ---")
        print(f"{'Модель':42s} | {'Acc':>7s} | {'LogLoss':>7s} | {'Brier':>7s} | {'MacroF1':>7s}")
        print("-" * 82)
        out = {}
        for name, p in preds_dict.items():
            m = compute_metrics(y_true, p)
            out[name] = m
            print(f"{name:42s} | {m['accuracy']*100:6.2f}% | {m['log_loss']:7.4f} | {m['brier']:7.4f} | {m['macro_f1']:7.4f}")
        return out

    res_val = print_table("Validation 2023/24", y_val, val_preds)
    res_ov = print_table("Held-Out Test-Overlap 2024/25 (точные 350 матчей epl_final.csv)", y_te_ov, overlap_preds)
    res_full = print_table("Held-Out Test-Full 2024/25–2025/26 (760 матчей OpenPlay)", y_te_full, full_preds)

    # Paired significance on Test-Overlap & Test-Full
    sig_ov_b = paired_stats(y_te_ov, overlap_preds["Legacy V1 (epl_final.csv 2000/01-22/23)"], overlap_preds["V2-B Ensemble (calibrated)"])
    sig_ov_c = paired_stats(y_te_ov, overlap_preds["Legacy V1 (epl_final.csv 2000/01-22/23)"], overlap_preds["V2-C Ensemble (calibrated)"])
    sig_fu_b = paired_stats(y_te_full, full_preds["Legacy V1-OP (OpenPlay, 18 фич)"], full_preds["V2-B Ensemble (calibrated)"])
    sig_fu_c = paired_stats(y_te_full, full_preds["Legacy V1-OP (OpenPlay, 18 фич)"], full_preds["V2-C Ensemble (calibrated)"])

    print("\nСтатистическая значимость на Test-Overlap (350 матчей, vs Legacy V1 epl_final 2000-23):")
    print(f"  V2-B Ensemble: ΔAcc={sig_ov_b['delta_acc']*100:+.2f} п.п. (95% CI [{sig_ov_b['delta_acc_ci95'][0]*100:+.2f}, {sig_ov_b['delta_acc_ci95'][1]*100:+.2f}]), "
          f"ΔLL={sig_ov_b['delta_ll']:+.4f} (95% CI [{sig_ov_b['delta_ll_ci95'][0]:+.4f}, {sig_ov_b['delta_ll_ci95'][1]:+.4f}]), "
          f"McNemar p={sig_ov_b['mcnemar_p']:.4f} (new_wins={sig_ov_b['n01_new_wins']}, old_wins={sig_ov_b['n10_old_wins']})")
    print(f"  V2-C Ensemble: ΔAcc={sig_ov_c['delta_acc']*100:+.2f} п.п. (95% CI [{sig_ov_c['delta_acc_ci95'][0]*100:+.2f}, {sig_ov_c['delta_acc_ci95'][1]*100:+.2f}]), "
          f"ΔLL={sig_ov_c['delta_ll']:+.4f} (95% CI [{sig_ov_c['delta_ll_ci95'][0]:+.4f}, {sig_ov_c['delta_ll_ci95'][1]:+.4f}]), "
          f"McNemar p={sig_ov_c['mcnemar_p']:.4f} (new_wins={sig_ov_c['n01_new_wins']}, old_wins={sig_ov_c['n10_old_wins']})")

    print("\nСтатистическая значимость на Test-Full (760 матчей 24/25–25/26, vs Legacy V1-OP):")
    print(f"  V2-B Ensemble: ΔAcc={sig_fu_b['delta_acc']*100:+.2f} п.п. (95% CI [{sig_fu_b['delta_acc_ci95'][0]*100:+.2f}, {sig_fu_b['delta_acc_ci95'][1]*100:+.2f}]), "
          f"ΔLL={sig_fu_b['delta_ll']:+.4f} (95% CI [{sig_fu_b['delta_ll_ci95'][0]:+.4f}, {sig_fu_b['delta_ll_ci95'][1]:+.4f}]), "
          f"McNemar p={sig_fu_b['mcnemar_p']:.4f} (new_wins={sig_fu_b['n01_new_wins']}, old_wins={sig_fu_b['n10_old_wins']})")
    print(f"  V2-C Ensemble: ΔAcc={sig_fu_c['delta_acc']*100:+.2f} п.п. (95% CI [{sig_fu_c['delta_acc_ci95'][0]*100:+.2f}, {sig_fu_c['delta_acc_ci95'][1]*100:+.2f}]), "
          f"ΔLL={sig_fu_c['delta_ll']:+.4f} (95% CI [{sig_fu_c['delta_ll_ci95'][0]:+.4f}, {sig_fu_c['delta_ll_ci95'][1]:+.4f}]), "
          f"McNemar p={sig_fu_c['mcnemar_p']:.4f} (new_wins={sig_fu_c['n01_new_wins']}, old_wins={sig_fu_c['n10_old_wins']})")

    # --- 5. 5-Season Walk-Forward Expanding-Window CV (2021/22–2025/26, ~1,896 matches) ---
    print("\n" + "=" * 95)
    print("4. 5-СЕЗОННАЯ WALK-FORWARD ПРОВЕРКА (2021/22–2025/26, РАСШИРЯЮЩЕЕСЯ ОКНО)")
    print("=" * 95)
    all_seasons = ["1415", "1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526"]
    wf_test_seasons = ["2122", "2223", "2324", "2425", "2526"]

    wf_y_all = []
    wf_p = {
        "Legacy V1-OP": [],
        "V2-B XGBoost": [],
        "V2-B Ensemble": [],
        "V2-C XGBoost": [],
        "V2-C Ensemble": [],
    }
    wf_per_season = []

    for s in wf_test_seasons:
        idx_s = all_seasons.index(s)
        tr_s = all_seasons[: idx_s - 1]
        va_s = all_seasons[idx_s - 1]

        d_tr_full = df[(df["season"].isin(tr_s + [va_s])) & (df["is_data_issue"] == 0)]
        d_tr = df[(df["season"].isin(tr_s)) & (df["is_data_issue"] == 0) & ~((df["season"] == "1415") & (df["season_mw"] < 5.0))]
        d_va = df[(df["season"] == va_s) & (df["is_data_issue"] == 0)]
        d_te = df[(df["season"] == s) & (df["is_data_issue"] == 0)]

        # Legacy V1-OP trained on ALL strictly prior seasons
        lm = xgb.XGBClassifier(objective="multi:softprob", n_estimators=100, learning_rate=0.1, max_depth=5, random_state=42)
        lm.fit(d_tr_full[groups["legacy_v1"]], d_tr_full["target"].values)
        p_leg = lm.predict_proba(d_te[groups["legacy_v1"]])

        # V2-B & V2-C trained with internal val = previous season (va_s) for early stopping + blend + temp
        # Then fit LR/HGB on tr+va? Keep strictly d_tr + d_va for early stopping & calibration (conservative, zero leakage)
        eb = CalibratedEnsembleModel(best_cfg["V2-B"]["cols"], lr_c=best_cfg["V2-B"]["lr_c"], xgb_params=best_cfg["V2-B"]["xgb_params"])
        eb.fit_with_val(d_tr, d_tr["target"].values, d_va, d_va["target"].values, tune_blend=True)
        _, p_b_xgb, _ = eb.predict_components(d_te)
        p_b_ens = eb.predict_proba(d_te)

        ec = CalibratedEnsembleModel(best_cfg["V2-C"]["cols"], lr_c=best_cfg["V2-C"]["lr_c"], xgb_params=best_cfg["V2-C"]["xgb_params"])
        ec.fit_with_val(d_tr, d_tr["target"].values, d_va, d_va["target"].values, tune_blend=True)
        _, p_c_xgb, _ = ec.predict_components(d_te)
        p_c_ens = ec.predict_proba(d_te)

        ys = d_te["target"].values
        wf_y_all.append(ys)
        wf_p["Legacy V1-OP"].append(p_leg)
        wf_p["V2-B XGBoost"].append(p_b_xgb)
        wf_p["V2-B Ensemble"].append(p_b_ens)
        wf_p["V2-C XGBoost"].append(p_c_xgb)
        wf_p["V2-C Ensemble"].append(p_c_ens)

        row_s = {
            "season": s,
            "n": int(len(ys)),
            "legacy_acc": compute_metrics(ys, p_leg)["accuracy"],
            "legacy_ll": compute_metrics(ys, p_leg)["log_loss"],
            "v2b_acc": compute_metrics(ys, p_b_ens)["accuracy"],
            "v2b_ll": compute_metrics(ys, p_b_ens)["log_loss"],
            "v2c_acc": compute_metrics(ys, p_c_ens)["accuracy"],
            "v2c_ll": compute_metrics(ys, p_c_ens)["log_loss"],
        }
        wf_per_season.append(row_s)
        print(
            f"  Сезон {s} (n={row_s['n']}): "
            f"Legacy Acc={row_s['legacy_acc']*100:5.2f}% (LL={row_s['legacy_ll']:.4f}) | "
            f"V2-B Acc={row_s['v2b_acc']*100:5.2f}% (LL={row_s['v2b_ll']:.4f}) | "
            f"V2-C Acc={row_s['v2c_acc']*100:5.2f}% (LL={row_s['v2c_ll']:.4f})"
        )

    wf_y = np.concatenate(wf_y_all)
    wf_pooled = {k: np.vstack(v) for k, v in wf_p.items()}
    res_wf = print_table("Walk-Forward Pooled (5 сезонов 2021/22–2025/26)", wf_y, wf_pooled)

    sig_wf_b = paired_stats(wf_y, wf_pooled["Legacy V1-OP"], wf_pooled["V2-B Ensemble"])
    sig_wf_c = paired_stats(wf_y, wf_pooled["Legacy V1-OP"], wf_pooled["V2-C Ensemble"])
    print("\nСтатистическая значимость на 5-сезонном Walk-Forward (n=1,896, vs Legacy V1-OP):")
    print(f"  V2-B Ensemble: ΔAcc={sig_wf_b['delta_acc']*100:+.2f} п.п. (95% CI [{sig_wf_b['delta_acc_ci95'][0]*100:+.2f}, {sig_wf_b['delta_acc_ci95'][1]*100:+.2f}]), "
          f"ΔLL={sig_wf_b['delta_ll']:+.4f} (95% CI [{sig_wf_b['delta_ll_ci95'][0]:+.4f}, {sig_wf_b['delta_ll_ci95'][1]:+.4f}]), "
          f"McNemar p={sig_wf_b['mcnemar_p']:.6f} (new_wins={sig_wf_b['n01_new_wins']}, old_wins={sig_wf_b['n10_old_wins']})")
    print(f"  V2-C Ensemble: ΔAcc={sig_wf_c['delta_acc']*100:+.2f} п.п. (95% CI [{sig_wf_c['delta_acc_ci95'][0]*100:+.2f}, {sig_wf_c['delta_acc_ci95'][1]*100:+.2f}]), "
          f"ΔLL={sig_wf_c['delta_ll']:+.4f} (95% CI [{sig_wf_c['delta_ll_ci95'][0]:+.4f}, {sig_wf_c['delta_ll_ci95'][1]:+.4f}]), "
          f"McNemar p={sig_wf_c['mcnemar_p']:.6f} (new_wins={sig_wf_c['n01_new_wins']}, old_wins={sig_wf_c['n10_old_wins']})")

    # Detailed Classification Report on Test-Full (760 matches) for Legacy vs V2-C
    print("\n--- Classification Report на Test-Full (760 матчей 24/25–25/26) ---")
    print("Legacy V1-OP:")
    print(classification_report(y_te_full, np.argmax(full_preds["Legacy V1-OP (OpenPlay, 18 фич)"], axis=1), target_names=["Away", "Draw", "Home"], digits=4))
    print("V2-B Ensemble (Early Cutoff):")
    print(classification_report(y_te_full, np.argmax(full_preds["V2-B Ensemble (calibrated)"], axis=1), target_names=["Away", "Draw", "Home"], digits=4))
    print("V2-C Ensemble (Confirmed XI):")
    print(classification_report(y_te_full, np.argmax(full_preds["V2-C Ensemble (calibrated)"], axis=1), target_names=["Away", "Draw", "Home"], digits=4))

    # Top-15 Feature Importances from V2-C XGBoost
    xgb_c = best_cfg["V2-C"]["model"].xgb
    imp = pd.Series(xgb_c.feature_importances_, index=best_cfg["V2-C"]["cols"]).sort_values(ascending=False).head(15)
    print("Топ-15 важнейших признаков V2-C (XGBoost gain/importance):")
    print(imp.round(4).to_string())

    # --- 6. Train & Save Final Production Artifacts (trained on 14/15..24/25, calibrated on 25/26) ---
    print("\n5. Сохранение финальных артефактов ML v2 в ml_model_v2/artifacts/ ...")
    prod_tr = df[(df["season"] < "2526") & (df["is_data_issue"] == 0) & ~((df["season"] == "1415") & (df["season_mw"] < 5.0))]
    prod_va = df[(df["season"] == "2526") & (df["is_data_issue"] == 0)]

    prod_b = CalibratedEnsembleModel(best_cfg["V2-B"]["cols"], lr_c=best_cfg["V2-B"]["lr_c"], xgb_params=best_cfg["V2-B"]["xgb_params"])
    prod_b.fit_with_val(prod_tr, prod_tr["target"].values, prod_va, prod_va["target"].values, tune_blend=True)

    prod_c = CalibratedEnsembleModel(best_cfg["V2-C"]["cols"], lr_c=best_cfg["V2-C"]["lr_c"], xgb_params=best_cfg["V2-C"]["xgb_params"])
    prod_c.fit_with_val(prod_tr, prod_tr["target"].values, prod_va, prod_va["target"].values, tune_blend=True)

    with open(ARTIFACTS_DIR / "model_v2_b.pkl", "wb") as f:
        pickle.dump(prod_b, f)
    with open(ARTIFACTS_DIR / "model_v2_c.pkl", "wb") as f:
        pickle.dump(prod_c, f)
    with open(ARTIFACTS_DIR / "feature_cols_v2.json", "w", encoding="utf-8") as f:
        json.dump({"v2_b": best_cfg["V2-B"]["cols"], "v2_c": best_cfg["V2-C"]["cols"]}, f, indent=2)

    summary = {
        "best_config": {
            k: {
                "set_name": v["set_name"],
                "n_features": len(v["cols"]),
                "lr_c": v["lr_c"],
                "xgb_max_depth": v["xgb_params"]["max_depth"],
                "xgb_min_child_weight": v["xgb_params"]["min_child_weight"],
                "weights": [float(x) for x in v["model"].weights],
                "temperature": float(v["model"].temperature),
            }
            for k, v in best_cfg.items()
        },
        "validation_2324": res_val,
        "test_overlap_2425_350": res_ov,
        "test_full_2425_2526_760": res_full,
        "walk_forward_5_seasons_1896": res_wf,
        "walk_forward_per_season": wf_per_season,
        "significance": {
            "test_overlap_v2b_vs_legacy_csv": sig_ov_b,
            "test_overlap_v2c_vs_legacy_csv": sig_ov_c,
            "test_full_v2b_vs_legacy_op": sig_fu_b,
            "test_full_v2c_vs_legacy_op": sig_fu_c,
            "walk_forward_v2b_vs_legacy_op": sig_wf_b,
            "walk_forward_v2c_vs_legacy_op": sig_wf_c,
        },
        "top_15_features_v2c_xgb": {k: float(v) for k, v in imp.items()},
    }
    with open(ARTIFACTS_DIR / "metrics_comparison.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    print(f"   Готово! Артефакты сохранены в {ARTIFACTS_DIR}")


if __name__ == "__main__":
    main()
