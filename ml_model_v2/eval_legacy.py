"""
Базовая оценка текущей (legacy) ML-модели из ml_model/ на:
1) её оригинальном 80/20 сплите epl_final.csv;
2) строгом сезонном сплите (train <= 2022/23, val = 2023/24, test = 2024/25 — 350 матчей);
3) проверке дубля в player_match_stats.parquet.
"""

import ctypes
from pathlib import Path

# Preload bundled libomp for xgboost on macOS without brew
ROOT = Path(__file__).resolve().parents[1]
_omp = ROOT / ".venv" / "lib" / "python3.9" / "site-packages" / "sklearn" / ".dylibs" / "libomp.dylib"
if _omp.exists():
    ctypes.CDLL(str(_omp))

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import accuracy_score, classification_report, f1_score, log_loss
from sklearn.preprocessing import LabelEncoder


def multiclass_brier(y_true, y_proba):
    n = len(y_true)
    oh = np.zeros_like(y_proba)
    oh[np.arange(n), y_true] = 1.0
    return float(np.mean(np.sum((y_proba - oh) ** 2, axis=1)))


def build_legacy_features(df_raw: pd.DataFrame, window_size: int = 5):
    df = df_raw.copy()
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

    stats_cols = [
        'GoalsScored', 'GoalsConceded', 'Shots', 'ShotsOnTarget',
        'Corners', 'Fouls', 'YellowCards', 'RedCards'
    ]
    team_stats = {team: [] for team in set(df['HomeTeam']).union(set(df['AwayTeam']))}
    new_features = []

    for _, row in df.iterrows():
        home = row['HomeTeam']
        away = row['AwayTeam']
        home_past = team_stats[home][-window_size:]
        away_past = team_stats[away][-window_size:]

        home_means = {
            f"Home_avg_{c}": (sum(x[c] for x in home_past) / len(home_past) if home_past else 0.0)
            for c in stats_cols
        }
        away_means = {
            f"Away_avg_{c}": (sum(x[c] for x in away_past) / len(away_past) if away_past else 0.0)
            for c in stats_cols
        }

        team_stats[home].append({
            'GoalsScored': row['FullTimeHomeGoals'], 'GoalsConceded': row['FullTimeAwayGoals'],
            'Shots': row['HomeShots'], 'ShotsOnTarget': row['HomeShotsOnTarget'],
            'Corners': row['HomeCorners'], 'Fouls': row['HomeFouls'],
            'YellowCards': row['HomeYellowCards'], 'RedCards': row['HomeRedCards']
        })
        team_stats[away].append({
            'GoalsScored': row['FullTimeAwayGoals'], 'GoalsConceded': row['FullTimeHomeGoals'],
            'Shots': row['AwayShots'], 'ShotsOnTarget': row['AwayShotsOnTarget'],
            'Corners': row['AwayCorners'], 'Fouls': row['AwayFouls'],
            'YellowCards': row['AwayYellowCards'], 'RedCards': row['AwayRedCards']
        })
        new_features.append({**home_means, **away_means})

    features_df = pd.DataFrame(new_features, index=df.index)
    df = pd.concat([df, features_df], axis=1)

    le = LabelEncoder()
    le.fit(np.unique(df[['HomeTeam', 'AwayTeam']].values))
    df['HomeTeam_encoded'] = le.transform(df['HomeTeam'])
    df['AwayTeam_encoded'] = le.transform(df['AwayTeam'])

    target_mapping = {'A': 0, 'D': 1, 'H': 2}
    df['Target'] = df['FullTimeResult'].map(target_mapping).astype(int)
    feature_cols = ['HomeTeam_encoded', 'AwayTeam_encoded'] + list(features_df.columns)
    return df, feature_cols


def eval_split(name, X_tr, y_tr, X_te, y_te):
    model = xgb.XGBClassifier(
        objective='multi:softprob',
        n_estimators=100,
        learning_rate=0.1,
        max_depth=5,
        random_state=42,
    )
    model.fit(X_tr, y_tr)
    proba = model.predict_proba(X_te)
    pred = np.argmax(proba, axis=1)
    acc = accuracy_score(y_te, pred)
    ll = log_loss(y_te, proba)
    brier = multiclass_brier(y_te, proba)
    mf1 = f1_score(y_te, pred, average='macro')
    home_base = np.mean(y_te == 2)
    print(f"\n[{name}] (n_train={len(y_tr)}, n_test={len(y_te)})")
    print(f"  Accuracy:     {acc:.4f} (Home-always baseline: {home_base:.4f})")
    print(f"  Log Loss:     {ll:.4f}")
    print(f"  Brier Score:  {brier:.4f}")
    print(f"  Macro F1:     {mf1:.4f}")
    print(classification_report(y_te, pred, target_names=['Away', 'Draw', 'Home'], digits=4))


def main():
    # Check duplicate in player_match_stats
    pms = pd.read_parquet(ROOT / "ml_model_v2" / "data" / "openplay" / "player_match_stats.parquet",
                          columns=["match_id", "comp", "season", "team_id", "player_id", "player", "minutes_played"])
    dups = pms[pms.duplicated(["match_id", "team_id", "player_id"], keep=False)]
    print("Дубликаты в player_match_stats (все турниры):")
    print(dups.to_string(index=False))

    # Legacy baseline evaluation
    df_raw = pd.read_csv(ROOT / "ml_model" / "epl_final.csv", sep=";")
    df, fcols = build_legacy_features(df_raw, window_size=5)

    # 1. Original 80/20 split
    split_idx = int(len(df) * 0.8)
    print(f"\nОригинальный 80/20 сплит: test начинается с {df.iloc[split_idx]['MatchDate_dt'].date()} ({df.iloc[split_idx]['Season']}) по {df.iloc[-1]['MatchDate_dt'].date()}")
    eval_split(
        "Legacy V1 — оригинальный 80/20 (2000/01..2024/25)",
        df[fcols].iloc[:split_idx], df['Target'].iloc[:split_idx].values,
        df[fcols].iloc[split_idx:], df['Target'].iloc[split_idx:].values,
    )

    # 2. Fair split: Train 2000/01..2022/23 -> Val 2023/24, Test 2024/25 (350 matches)
    tr_all = df[df['Season'] <= '2022/23']
    tr_14 = df[(df['Season'] >= '2014/15') & (df['Season'] <= '2022/23')]
    val_2324 = df[df['Season'] == '2023/24']
    te_2425 = df[df['Season'] == '2024/25']

    eval_split(
        "Legacy V1 (train 2000/01-22/23) -> Val 2023/24",
        tr_all[fcols], tr_all['Target'].values,
        val_2324[fcols], val_2324['Target'].values,
    )
    eval_split(
        "Legacy V1 (train 2000/01-22/23) -> Test 2024/25 (350 overlap)",
        tr_all[fcols], tr_all['Target'].values,
        te_2425[fcols], te_2425['Target'].values,
    )
    eval_split(
        "Legacy V1 (train 2014/15-22/23) -> Test 2024/25 (350 overlap)",
        tr_14[fcols], tr_14['Target'].values,
        te_2425[fcols], te_2425['Target'].values,
    )


if __name__ == "__main__":
    main()
