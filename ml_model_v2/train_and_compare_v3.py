"""
Строгая абляция и честное сравнение ML v3 (Weather + Injuries/Absences + FPL)
против ML v2 и Legacy V1 на идентичных сплитах без data leakage.

Протокол оценки:
1. Подбор гиперпараметров, отбор признаковых групп, весов ансамбля и калибровки
   выполняется СТРОГО на Validation (2023/24, n=380).
2. Независимые held-out тесты:
   - Test-Overlap 2024/25 (ровно 350 матчей из ml_model/epl_final.csv)
   - Test-Full 2024/25–2025/26 (760 матчей OpenPlay)
3. 5-сезонная Walk-Forward проверка (2021/22–2025/26, 1 896 матчей)
   с парным тестом Мак-Немара и 95% бутстрэп-ДИ разницы Accuracy и Log Loss
   как против Legacy V1, так и напрямую против ML v2.
"""

import json
import pickle
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb

from features_v3 import build_v3_dataset
from train_and_compare import (
    CalibratedEnsembleModel,
    compute_metrics,
    eval_real_legacy_csv,
    paired_stats,
)

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS_DIR = ROOT / "ml_model_v2" / "artifacts"
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)


def get_curated_additions():
    """Высокосигнальные компактные подмножества новых признаков (меньше шума/переобучения)."""
    # Главные предматчевые сигналы FPL: рыночная сила состава + мудрость толпы + отток звёзд при травмах + лаговый BPS/ICT
    fpl_pre_core = [
        "h_fpl_top11_val", "a_fpl_top11_val", "diff_fpl_top11_val",
        "h_fpl_top15_val", "a_fpl_top15_val", "diff_fpl_top15_val",
        "diff_fpl_top3_val",
        "h_fpl_sel_share", "a_fpl_sel_share", "diff_fpl_sel_share", "log_ratio_fpl_sel",
        "diff_fpl_net_tr_share",
        "h_fpl_star_outflow", "a_fpl_star_outflow", "diff_fpl_star_outflow",
        "diff_fpl_star_inflow",
        "diff_fpl_lag_bps_10", "diff_fpl_lag_ict_10",
    ]
    # Главные сигналы FPL по стартовому XI
    fpl_xi_core = [
        "h_xi_fpl_val", "a_xi_fpl_val", "diff_xi_fpl_val",
        "h_xi_fpl_val_ratio", "a_xi_fpl_val_ratio", "diff_xi_fpl_val_ratio",
        "h_missing_fpl_val", "a_missing_fpl_val", "diff_missing_fpl_val",
        "diff_xi_fpl_sel_share",
    ]
    # Главные сигналы травм и дисквалификаций
    inj_pre_core = [
        "diff_red_susp_n", "diff_red_susp_share",
        "diff_prev_abs_share", "diff_prev_abs_xgxa",
    ]
    inj_xi_core = [
        "h_abs_mins_share", "a_abs_mins_share", "diff_abs_mins_share",
        "h_abs_xgxa", "a_abs_xgxa", "diff_abs_xgxa",
        "diff_abs_rapm", "h_abs_gk", "a_abs_gk",
        "diff_bench_mins_share", "diff_xi_core_share",
    ]
    # Главные сигналы погоды и контекста (без лишнего шума)
    wx_core = [
        "wx_temp_c", "wx_precip_mm", "wx_wind_kmh", "wx_severity",
        "wx_severity_x_poss_diff", "wx_severity_x_elo_diff",
        "is_empty_stadium", "is_night_match", "ref_home_win_rate",
    ]
    return {
        "fpl_pre_core": fpl_pre_core,
        "fpl_xi_core": fpl_xi_core,
        "inj_pre_core": inj_pre_core,
        "inj_xi_core": inj_xi_core,
        "wx_core": wx_core,
    }


def tune_on_val(df_tr: pd.DataFrame, df_val: pd.DataFrame, cols: list, quick: bool = False):
    """Подбирает регуляризацию LogReg + XGBoost + веса ансамбля + температуру СТРОГО на Val 2023/24."""
    y_tr = df_tr["target"].values
    y_val = df_val["target"].values
    c_grid = [0.005, 0.015] if quick else [0.003, 0.005, 0.015, 0.03]
    md_grid = [2, 3]
    mcw_grid = [25, 40] if quick else [20, 35, 50]

    best = None
    for c_val in c_grid:
        for md in md_grid:
            for mcw in mcw_grid:
                xgb_p = dict(
                    objective="multi:softprob",
                    eval_metric="mlogloss",
                    n_estimators=600,
                    learning_rate=0.02,
                    max_depth=md,
                    min_child_weight=mcw,
                    subsample=0.75,
                    colsample_bytree=0.40,
                    reg_lambda=15.0,
                    reg_alpha=3.0,
                    random_state=42,
                    n_jobs=4,
                    early_stopping_rounds=40,
                )
                ens = CalibratedEnsembleModel(cols, lr_c=c_val, xgb_params=xgb_p)
                comp_val = ens.fit_with_val(df_tr, y_tr, df_val, y_val, tune_blend=True)
                m_val = compute_metrics(y_val, comp_val["ens_val"])
                if best is None or m_val["log_loss"] < best["val_metrics"]["log_loss"]:
                    best = {
                        "cols": cols,
                        "lr_c": c_val,
                        "xgb_params": xgb_p,
                        "model": ens,
                        "val_metrics": m_val,
                        "val_probs": comp_val["ens_val"],
                    }
    return best


def main():
    print("1. Построение полного point-in-time датасета ML v3...")
    df, groups = build_v3_dataset()
    cur = get_curated_additions()

    # Хронологические сплиты (идентичные ML v2)
    train_seasons_all = ["1415", "1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223"]
    train_seasons_fpl = ["1617", "1718", "1819", "1920", "2021", "2122", "2223"]

    df_tr_all = df[(df["season"].isin(train_seasons_all)) & (df["is_data_issue"] == 0) & ~((df["season"] == "1415") & (df["season_mw"] < 5.0))].copy()
    df_tr_fpl = df[(df["season"].isin(train_seasons_fpl)) & (df["is_data_issue"] == 0)].copy()
    df_tr_leg = df[(df["season"].isin(train_seasons_all)) & (df["is_data_issue"] == 0)].copy()

    df_val = df[df["season"] == "2324"].copy()
    df_te_ov = df[(df["season"] == "2425") & (df["date"] <= "2025-05-05")].copy()
    df_te_full = df[df["season"].isin(["2425", "2526"])].copy()

    y_val = df_val["target"].values
    y_ov = df_te_ov["target"].values
    y_full = df_te_full["target"].values

    assert len(df_te_ov) == 350 and len(df_te_full) == 760

    # --- 2. Реальная Legacy V1 (на epl_final.csv и на OpenPlay) ---
    ov_keys = pd.concat([
        df_val[["date", "home_team", "away_team"]],
        df_te_ov[["date", "home_team", "away_team"]],
    ], ignore_index=True)
    real_leg = eval_real_legacy_csv(ov_keys)
    p_leg_csv_ov = real_leg["Legacy V1 (epl_final.csv 2000/01-22/23)"][len(df_val):]
    p_leg_csv_val = real_leg["Legacy V1 (epl_final.csv 2000/01-22/23)"][:len(df_val)]

    leg_op = xgb.XGBClassifier(objective="multi:softprob", n_estimators=100, learning_rate=0.1, max_depth=5, random_state=42)
    leg_op.fit(df_tr_leg[groups["legacy_v1"]], df_tr_leg["target"].values)

    # --- 3. Полная абляция по группам признаков (B-mode и C-mode) ---
    variants = [
        # --- B-mode (ранний прогноз ДО объявления стартовых XI) ---
        ("V2-B (baseline, 208)",             groups["group_b"], df_tr_all),
        ("V2-B + Weather/Ctx (+18)",         groups["v3_b_weather"], df_tr_all),
        ("V2-B + Injuries-Pre (+15)",        groups["v3_b_inj"], df_tr_all),
        ("V2-B + FPL-Pre (all 14-23)",       groups["v3_b_fpl"], df_tr_all),
        ("V2-B + FPL-Pre (16-23 pure FPL)",  groups["v3_b_fpl"], df_tr_fpl),
        ("V3-B Full (Wx+Inj+FPL, 14-23)",    groups["v3_b_all"], df_tr_all),
        ("V3-B Curated (core Wx+Inj+FPL)",   groups["group_b"] + cur["wx_core"] + cur["inj_pre_core"] + cur["fpl_pre_core"], df_tr_all),
        ("V3-B Curated (FPL+Inj, 16-23)",    groups["group_b"] + cur["inj_pre_core"] + cur["fpl_pre_core"], df_tr_fpl),

        # --- C-mode (предматчевый прогноз со стартовыми XI и заявкой) ---
        ("V2-C (baseline, 269)",             groups["group_c"], df_tr_all),
        ("V2-C + Weather/Ctx (+18)",         groups["v3_c_weather"], df_tr_all),
        ("V2-C + Injuries (Pre+Squad, +37)", groups["v3_c_inj"], df_tr_all),
        ("V2-C + FPL (Pre+XI, 14-23)",       groups["v3_c_fpl"], df_tr_all),
        ("V2-C + FPL (Pre+XI, 16-23 pure)",  groups["v3_c_fpl"], df_tr_fpl),
        ("V3-C Full (Wx+Inj+FPL, 14-23)",    groups["v3_c_all"], df_tr_all),
        ("V3-C Curated (core Wx+Inj+FPL)",   groups["group_c"] + cur["wx_core"] + cur["inj_pre_core"] + cur["inj_xi_core"] + cur["fpl_pre_core"] + cur["fpl_xi_core"], df_tr_all),
        ("V3-C Curated (FPL+Inj, 16-23)",    groups["group_c"] + cur["inj_pre_core"] + cur["inj_xi_core"] + cur["fpl_pre_core"] + cur["fpl_xi_core"], df_tr_fpl),
    ]

    print("\n2. Запуск абляции (подбор параметров СТРОГО на Validation 2023/24)...")
    trained = {}
    ablation_table = []

    # Сначала добавляем Legacy V1 в таблицу
    ablation_table.append({
        "name": "Legacy V1 (epl_final.csv 2000-23)",
        "n_feat": 18,
        "val": compute_metrics(y_val, p_leg_csv_val),
        "test_ov": compute_metrics(y_ov, p_leg_csv_ov),
        "test_full": None,
    })
    ablation_table.append({
        "name": "Legacy V1-OP (OpenPlay 18 фич)",
        "n_feat": 18,
        "val": compute_metrics(y_val, leg_op.predict_proba(df_val[groups["legacy_v1"]])),
        "test_ov": compute_metrics(y_ov, leg_op.predict_proba(df_te_ov[groups["legacy_v1"]])),
        "test_full": compute_metrics(y_full, leg_op.predict_proba(df_te_full[groups["legacy_v1"]])),
    })

    for name, cols, dtr in variants:
        best = tune_on_val(dtr, df_val, cols, quick=True)
        ens = best["model"]
        p_ov = ens.predict_proba(df_te_ov)
        p_fu = ens.predict_proba(df_te_full)
        m_val = best["val_metrics"]
        m_ov = compute_metrics(y_ov, p_ov)
        m_fu = compute_metrics(y_full, p_fu)
        trained[name] = {
            **best,
            "train_from_1617": (dtr is df_tr_fpl),
            "p_ov": p_ov,
            "p_full": p_fu,
            "m_ov": m_ov,
            "m_full": m_fu,
        }
        ablation_table.append({
            "name": name,
            "n_feat": len(cols),
            "lr_c": best["lr_c"],
            "xgb_md": best["xgb_params"]["max_depth"],
            "xgb_mcw": best["xgb_params"]["min_child_weight"],
            "weights": [round(float(x), 3) for x in ens.weights],
            "temp": round(float(ens.temperature), 3),
            "val": m_val,
            "test_ov": m_ov,
            "test_full": m_fu,
        })
        print(
            f"  {name:35s} ({len(cols):3d}) | "
            f"Val: {m_val['accuracy']*100:5.2f}% / {m_val['log_loss']:.4f} | "
            f"Ov350: {m_ov['accuracy']*100:5.2f}% / {m_ov['log_loss']:.4f} | "
            f"Full760: {m_fu['accuracy']*100:5.2f}% / {m_fu['log_loss']:.4f}"
        )

    # Выбираем лучшего кандидата B-mode и C-mode СТРОГО по Validation Log Loss!
    b_cands = [k for k in trained if ("-B" in k) and k != "V2-B (baseline, 208)"]
    c_cands = [k for k in trained if ("-C" in k) and k != "V2-C (baseline, 269)"]
    best_b_name = min(b_cands, key=lambda k: trained[k]["val_metrics"]["log_loss"])
    best_c_name = min(c_cands, key=lambda k: trained[k]["val_metrics"]["log_loss"])

    print(f"\nЛучший кандидат по Validation 2023/24 Log Loss:")
    print(f"  B-mode: {best_b_name} (Val LL={trained[best_b_name]['val_metrics']['log_loss']:.4f} vs V2-B {trained['V2-B (baseline, 208)']['val_metrics']['log_loss']:.4f})")
    print(f"  C-mode: {best_c_name} (Val LL={trained[best_c_name]['val_metrics']['log_loss']:.4f} vs V2-C {trained['V2-C (baseline, 269)']['val_metrics']['log_loss']:.4f})")

    # Также обязательно включим полные и FPL-варианты в 5-сезонную Walk-Forward проверку!
    wf_models_to_eval = [
        ("V2-B", "V2-B (baseline, 208)"),
        ("V2-B+Wx", "V2-B + Weather/Ctx (+18)"),
        ("V2-B+Inj", "V2-B + Injuries-Pre (+15)"),
        ("V2-B+FPL", "V2-B + FPL-Pre (all 14-23)"),
        ("V3-B-BestVal", best_b_name),
        ("V2-C", "V2-C (baseline, 269)"),
        ("V2-C+Wx", "V2-C + Weather/Ctx (+18)"),
        ("V2-C+Inj", "V2-C + Injuries (Pre+Squad, +37)"),
        ("V2-C+FPL", "V2-C + FPL (Pre+XI, 14-23)"),
        ("V3-C-BestVal", best_c_name),
    ]
    # Убираем дубли, если BestVal совпал с одним из уже перечисленных
    seen_targets = {}
    wf_unique = []
    for short, full_name in wf_models_to_eval:
        if full_name not in seen_targets:
            seen_targets[full_name] = short
            wf_unique.append((short, full_name))

    print("\n" + "=" * 100)
    print("3. 5-СЕЗОННАЯ WALK-FORWARD ПРОВЕРКА (2021/22–2025/26, n=1 896): АБЛЯЦИЯ V2 vs V3")
    print("=" * 100)
    all_seasons = ["1415", "1516", "1617", "1718", "1819", "1920", "2021", "2122", "2223", "2324", "2425", "2526"]
    wf_test_seasons = ["2122", "2223", "2324", "2425", "2526"]

    wf_y_list = []
    wf_preds = {"Legacy V1-OP": []}
    for short, _ in wf_unique:
        wf_preds[short] = []
    wf_per_season = []

    for s in wf_test_seasons:
        idx_s = all_seasons.index(s)
        tr_s_all = all_seasons[: idx_s - 1]
        va_s = all_seasons[idx_s - 1]

        d_tr_leg_s = df[(df["season"].isin(tr_s_all + [va_s])) & (df["is_data_issue"] == 0)]
        d_tr_all_s = df[(df["season"].isin(tr_s_all)) & (df["is_data_issue"] == 0) & ~((df["season"] == "1415") & (df["season_mw"] < 5.0))]
        d_tr_fpl_s = df[(df["season"].isin([x for x in tr_s_all if x >= "1617"])) & (df["is_data_issue"] == 0)]
        d_va_s = df[(df["season"] == va_s) & (df["is_data_issue"] == 0)]
        d_te_s = df[(df["season"] == s) & (df["is_data_issue"] == 0)]
        ys = d_te_s["target"].values
        wf_y_list.append(ys)

        # Legacy V1-OP
        lm = xgb.XGBClassifier(objective="multi:softprob", n_estimators=100, learning_rate=0.1, max_depth=5, random_state=42)
        lm.fit(d_tr_leg_s[groups["legacy_v1"]], d_tr_leg_s["target"].values)
        p_leg = lm.predict_proba(d_te_s[groups["legacy_v1"]])
        wf_preds["Legacy V1-OP"].append(p_leg)

        s_rec = {"season": s, "n": int(len(ys)), "Legacy": compute_metrics(ys, p_leg)}
        for short, full_name in wf_unique:
            cfg = trained[full_name]
            dtr_use = d_tr_fpl_s if cfg["train_from_1617"] else d_tr_all_s
            ens = CalibratedEnsembleModel(cfg["cols"], lr_c=cfg["lr_c"], xgb_params=cfg["xgb_params"])
            ens.fit_with_val(dtr_use, dtr_use["target"].values, d_va_s, d_va_s["target"].values, tune_blend=True)
            ps = ens.predict_proba(d_te_s)
            wf_preds[short].append(ps)
            s_rec[short] = compute_metrics(ys, ps)
        wf_per_season.append(s_rec)

        b_best_short = seen_targets[best_b_name]
        c_best_short = seen_targets[best_c_name]
        print(
            f"  Сезон {s} (n={len(ys)}): "
            f"V2-B={s_rec['V2-B']['accuracy']*100:5.2f}%/{s_rec['V2-B']['log_loss']:.4f} -> "
            f"{b_best_short}={s_rec[b_best_short]['accuracy']*100:5.2f}%/{s_rec[b_best_short]['log_loss']:.4f} | "
            f"V2-C={s_rec['V2-C']['accuracy']*100:5.2f}%/{s_rec['V2-C']['log_loss']:.4f} -> "
            f"{c_best_short}={s_rec[c_best_short]['accuracy']*100:5.2f}%/{s_rec[c_best_short]['log_loss']:.4f}"
        )

    wf_y = np.concatenate(wf_y_list)
    wf_pooled = {k: np.vstack(v) for k, v in wf_preds.items()}

    print(f"\n--- Walk-Forward Pooled (5 сезонов 2021/22–2025/26, n={len(wf_y)}) ---")
    print(f"{'Модель':22s} | {'Full Name':35s} | {'Acc':>7s} | {'LogLoss':>7s} | {'Brier':>7s} | {'MacroF1':>7s}")
    print("-" * 98)
    wf_summary = {}
    rev_map = {short: fn for short, fn in wf_unique}
    rev_map["Legacy V1-OP"] = "Legacy V1-OP (OpenPlay 18 фич)"
    for short, p in wf_pooled.items():
        m = compute_metrics(wf_y, p)
        wf_summary[short] = {"full_name": rev_map[short], **m}
        print(f"{short:22s} | {rev_map[short]:35s} | {m['accuracy']*100:6.2f}% | {m['log_loss']:7.4f} | {m['brier']:7.4f} | {m['macro_f1']:7.4f}")

    # Парная статистика: лучший V3 vs V2 и vs Legacy V1
    b_best_short = seen_targets[best_b_name]
    c_best_short = seen_targets[best_c_name]
    sig = {
        "wf_b_best_vs_v2b": paired_stats(wf_y, wf_pooled["V2-B"], wf_pooled[b_best_short]),
        "wf_c_best_vs_v2c": paired_stats(wf_y, wf_pooled["V2-C"], wf_pooled[c_best_short]),
        "wf_b_fpl_vs_v2b": paired_stats(wf_y, wf_pooled["V2-B"], wf_pooled["V2-B+FPL"]),
        "wf_c_fpl_vs_v2c": paired_stats(wf_y, wf_pooled["V2-C"], wf_pooled["V2-C+FPL"]),
        "wf_c_inj_vs_v2c": paired_stats(wf_y, wf_pooled["V2-C"], wf_pooled["V2-C+Inj"]),
        "wf_b_wx_vs_v2b": paired_stats(wf_y, wf_pooled["V2-B"], wf_pooled["V2-B+Wx"]),
        "wf_b_best_vs_legacy": paired_stats(wf_y, wf_pooled["Legacy V1-OP"], wf_pooled[b_best_short]),
        "wf_c_best_vs_legacy": paired_stats(wf_y, wf_pooled["Legacy V1-OP"], wf_pooled[c_best_short]),
        "ov350_c_best_vs_legacy": paired_stats(y_ov, p_leg_csv_ov, trained[best_c_name]["p_ov"]),
        "ov350_c_best_vs_v2c": paired_stats(y_ov, trained["V2-C (baseline, 269)"]["p_ov"], trained[best_c_name]["p_ov"]),
        "full760_c_best_vs_v2c": paired_stats(y_full, trained["V2-C (baseline, 269)"]["p_full"], trained[best_c_name]["p_full"]),
        "full760_b_best_vs_v2b": paired_stats(y_full, trained["V2-B (baseline, 208)"]["p_full"], trained[best_b_name]["p_full"]),
    }

    print("\nСтатистическая значимость (Walk-Forward n=1,896):")
    for k in ["wf_b_wx_vs_v2b", "wf_c_inj_vs_v2c", "wf_b_fpl_vs_v2b", "wf_c_fpl_vs_v2c", "wf_b_best_vs_v2b", "wf_c_best_vs_v2c", "wf_c_best_vs_legacy"]:
        s = sig[k]
        print(
            f"  {k:22s}: ΔAcc={s['delta_acc']*100:+5.2f} п.п. [{s['delta_acc_ci95'][0]*100:+5.2f}; {s['delta_acc_ci95'][1]*100:+5.2f}], "
            f"ΔLL={s['delta_ll']:+.4f} [{s['delta_ll_ci95'][0]:+.4f}; {s['delta_ll_ci95'][1]:+.4f}], "
            f"McNemar p={s['mcnemar_p']:.4g} ({s['n01_new_wins']} vs {s['n10_old_wins']})"
        )

    # Топ-20 признаков лучшей V3-C модели (XGBoost importance)
    xgb_best_c = trained[best_c_name]["model"].xgb
    imp_c = pd.Series(xgb_best_c.feature_importances_, index=trained[best_c_name]["cols"]).sort_values(ascending=False).head(20)
    print(f"\nТоп-20 признаков {best_c_name} (XGBoost gain):")
    print(imp_c.round(4).to_string())

    # Сохраняем итоговые артефакты V3 (обучены на <2526, откалиброваны на 2526)
    print("\n4. Сохранение артефактов ML v3 и отчёта абляции...")
    prod_tr_all = df[(df["season"] < "2526") & (df["is_data_issue"] == 0) & ~((df["season"] == "1415") & (df["season_mw"] < 5.0))]
    prod_tr_fpl = df[(df["season"] >= "1617") & (df["season"] < "2526") & (df["is_data_issue"] == 0)]
    prod_va = df[(df["season"] == "2526") & (df["is_data_issue"] == 0)]

    cfg_b = trained[best_b_name]
    dtr_pb = prod_tr_fpl if cfg_b["train_from_1617"] else prod_tr_all
    prod_b = CalibratedEnsembleModel(cfg_b["cols"], lr_c=cfg_b["lr_c"], xgb_params=cfg_b["xgb_params"])
    prod_b.fit_with_val(dtr_pb, dtr_pb["target"].values, prod_va, prod_va["target"].values, tune_blend=True)

    cfg_c = trained[best_c_name]
    dtr_pc = prod_tr_fpl if cfg_c["train_from_1617"] else prod_tr_all
    prod_c = CalibratedEnsembleModel(cfg_c["cols"], lr_c=cfg_c["lr_c"], xgb_params=cfg_c["xgb_params"])
    prod_c.fit_with_val(dtr_pc, dtr_pc["target"].values, prod_va, prod_va["target"].values, tune_blend=True)

    with open(ARTIFACTS_DIR / "model_v3_b.pkl", "wb") as f:
        pickle.dump(prod_b, f)
    with open(ARTIFACTS_DIR / "model_v3_c.pkl", "wb") as f:
        pickle.dump(prod_c, f)
    with open(ARTIFACTS_DIR / "feature_cols_v3.json", "w", encoding="utf-8") as f:
        json.dump({
            "best_b_name": best_b_name,
            "best_c_name": best_c_name,
            "v3_b": cfg_b["cols"],
            "v3_c": cfg_c["cols"],
        }, f, indent=2)

    out_json = {
        "best_val_selection": {"b_mode": best_b_name, "c_mode": best_c_name},
        "ablation_fixed_split": ablation_table,
        "walk_forward_pooled_1896": wf_summary,
        "walk_forward_per_season": wf_per_season,
        "significance": sig,
        "top_20_features_v3c_xgb": {k: float(v) for k, v in imp_c.items()},
    }
    with open(ARTIFACTS_DIR / "metrics_v3_ablation.json", "w", encoding="utf-8") as f:
        json.dump(out_json, f, indent=2, ensure_ascii=False)
    print(f"   Готово! Сохранено в {ARTIFACTS_DIR / 'metrics_v3_ablation.json'}")


if __name__ == "__main__":
    main()
