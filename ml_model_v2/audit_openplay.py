"""
Независимый аудит репозитория OpenPlay (data-v0.1.0) и сверка с текущим датасетом ml_model/epl_final.csv.
Закрывает проверки этапа M1 из DATA_REVIEW.md:
- сверка SHA-256 по SHA256SUMS.txt и checksums.json;
- фактические размеры, пропуски, дубликаты по таблицам;
- покрытие АПЛ (comp='eng') по сезонам, known_gaps и data_issues;
- проверка ровно 11 стартовых игроков на сторону, формаций, позиций и score_matches_events;
- кросс-сверка матчей и счёта с ml_model/epl_final.csv.
"""

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OPENPLAY_DIR = ROOT / "ml_model_v2" / "data" / "openplay"
LEGACY_CSV = ROOT / "ml_model" / "epl_final.csv"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_checksums():
    print("=" * 80)
    print("1. ПРОВЕРКА КОНТРОЛЬНЫХ СУММ (SHA-256)")
    print("=" * 80)
    sums_txt = {}
    with open(OPENPLAY_DIR / "SHA256SUMS.txt", "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            digest, fname = line.split(None, 1)
            sums_txt[fname.strip()] = digest.strip().lower()

    with open(OPENPLAY_DIR / "checksums.json", "r", encoding="utf-8") as f:
        cj = json.load(f)
    # Inspect structure of checksums.json
    if isinstance(cj, dict) and "files" in cj:
        cj_files = cj["files"]
    else:
        cj_files = cj

    checked = 0
    matched = 0
    mismatched = []
    for p in sorted(OPENPLAY_DIR.iterdir()):
        name = p.name
        if name in sums_txt:
            actual = sha256_file(p)
            expected = sums_txt[name]
            ok = actual == expected
            checked += 1
            if ok:
                matched += 1
            else:
                mismatched.append((name, expected, actual))
            # Check consistency with checksums.json if present
            cj_ok = None
            if isinstance(cj_files, dict) and name in cj_files:
                val = cj_files[name]
                cj_hash = val["sha256"] if isinstance(val, dict) else val
                cj_ok = (cj_hash.lower() == actual)
            print(f"  [ {'OK' if ok else 'FAIL'} ] {name:30s} sha256={actual[:16]}... json_match={cj_ok}")
    print(f"Итого проверено файлов из манифеста: {checked}, совпало: {matched}, расхождений: {len(mismatched)}")


def audit_tables():
    print("\n" + "=" * 80)
    print("2. ОБЩАЯ СТАТИСТИКА ТАБЛИЦ OPENPLAY")
    print("=" * 80)
    tables = [
        "competitions", "teams", "players", "matches",
        "team_match_stats", "formations", "lineups", "player_match_stats"
    ]
    dfs = {}
    for t in tables:
        df = pd.read_parquet(OPENPLAY_DIR / f"{t}.parquet")
        dfs[t] = df
        null_cells = int(df.isna().sum().sum())
        total_cells = df.shape[0] * df.shape[1]
        print(f"  {t:20s}: rows={df.shape[0]:9,d} | cols={df.shape[1]:3d} | nulls={null_cells:9,d} ({100*null_cells/total_cells:.2f}%)")

    # Duplicates check on primary keys
    print("\n  Проверка уникальности ключей:")
    print(f"    matches.match_id duplicates: {dfs['matches']['match_id'].duplicated().sum()}")
    print(f"    teams.team_id duplicates:    {dfs['teams']['team_id'].duplicated().sum()}")
    print(f"    players.player_id dupes:     {dfs['players']['player_id'].duplicated().sum()}")
    print(f"    team_match_stats (match_id, team_id) dupes: {dfs['team_match_stats'].duplicated(['match_id', 'team_id']).sum()}")
    print(f"    lineups (match_id, team_id, player_id) dupes: {dfs['lineups'].duplicated(['match_id', 'team_id', 'player_id']).sum()}")
    print(f"    player_match_stats (match_id, team_id, player_id) dupes: {dfs['player_match_stats'].duplicated(['match_id', 'team_id', 'player_id']).sum()}")

    return dfs


def audit_epl(dfs):
    print("\n" + "=" * 80)
    print("3. АУДИТ АНГЛИЙСКОЙ ПРЕМЬЕР-ЛИГИ (comp == 'eng')")
    print("=" * 80)
    matches = dfs["matches"]
    epl_m = matches[matches["comp"] == "eng"].copy()
    epl_m["date"] = pd.to_datetime(epl_m["date"])
    print(f"Всего матчей АПЛ в matches.parquet: {len(epl_m)}")
    print(f"Период дат: {epl_m['date'].min().date()} — {epl_m['date'].max().date()}")
    print(f"Уникальных команд АПЛ: {len(set(epl_m['home_team_id']).union(set(epl_m['away_team_id'])))}")
    print(f"score_matches_events == False: {(~epl_m['score_matches_events']).sum()}")
    print(f"in_v1_scope == False: {(~epl_m['in_v1_scope']).sum()}")

    # Season breakdown
    print("\n  Покрытие по сезонам АПЛ:")
    by_season = epl_m.groupby("season", observed=True).agg(
        matches=("match_id", "count"),
        date_min=("date", "min"),
        date_max=("date", "max"),
        score_mismatch=("score_matches_events", lambda s: (~s).sum()),
        home_wins=("home_score", lambda s: (s > epl_m.loc[s.index, "away_score"]).sum()),
        draws=("home_score", lambda s: (s == epl_m.loc[s.index, "away_score"]).sum()),
        away_wins=("home_score", lambda s: (s < epl_m.loc[s.index, "away_score"]).sum()),
    )
    print(by_season.to_string())

    # Outcome distribution overall
    h = (epl_m["home_score"] > epl_m["away_score"]).sum()
    d = (epl_m["home_score"] == epl_m["away_score"]).sum()
    a = (epl_m["home_score"] < epl_m["away_score"]).sum()
    n = len(epl_m)
    print(f"\n  Итого исходы АПЛ: H={h} ({100*h/n:.2f}%), D={d} ({100*d/n:.2f}%), A={a} ({100*a/n:.2f}%)")

    # known_gaps and data_issues for EPL
    gaps = pd.read_csv(OPENPLAY_DIR / "known_gaps.csv")
    issues = pd.read_csv(OPENPLAY_DIR / "data_issues.csv")
    cov = pd.read_csv(OPENPLAY_DIR / "coverage.csv")

    epl_gaps = gaps[gaps["comp"] == "eng"]
    epl_issues = issues[issues["comp"] == "eng"]
    print(f"\n  known_gaps.csv для АПЛ ({len(epl_gaps)}):")
    if len(epl_gaps) > 0:
        print(epl_gaps[["match_id", "season", "date", "home_team", "away_team", "home_score", "away_score", "reason"]].to_string(index=False))

    print(f"\n  data_issues.csv для АПЛ ({len(epl_issues)}):")
    if len(epl_issues) > 0:
        print(epl_issues[["match_id", "season", "date", "home_team", "away_team", "issue", "detail"]].to_string(index=False))

    # Check team_match_stats for EPL
    tms = dfs["team_match_stats"]
    epl_tms = tms[tms["comp"] == "eng"]
    tms_counts = epl_tms.groupby("match_id").size()
    print(f"\n  team_match_stats для АПЛ: {len(epl_tms)} строк, уникальных матчей={len(tms_counts)}, ровно 2 команды={(tms_counts == 2).sum()}/{len(epl_m)}")
    print(f"  Nulls в ключевых полях team_match_stats (АПЛ):")
    key_cols = ["goals_for", "goals_against", "xg", "npxg", "xg_against", "npxg_against", "xa", "shots", "shots_on_target", "possession_pct", "passes_final_third", "progressive_passes", "big_chances"]
    print("   ", epl_tms[key_cols].isna().sum().to_dict())

    # Check lineups: 11 starters per side!
    lu = dfs["lineups"]
    epl_lu = lu[lu["comp"] == "eng"]
    starters = epl_lu[epl_lu["is_starter"]].groupby(["match_id", "side"], observed=True)["player_id"].nunique().unstack(fill_value=0)
    both_11 = ((starters.get("home", 0) == 11) & (starters.get("away", 0) == 11)).sum()
    not_11 = starters[(starters.get("home", 0) != 11) | (starters.get("away", 0) != 11)]
    print(f"\n  lineups для АПЛ: {len(epl_lu):,d} строк, матчей в lineups={len(starters)}")
    print(f"  Матчей с ровно 11 уникальными стартовыми игроками с ОБЕИХ сторон: {both_11}/{len(epl_m)} ({100*both_11/len(epl_m):.2f}%)")
    if len(not_11) > 0:
        print("  Матчи, где стартовый состав != 11:")
        print(not_11.head(15).to_string())

    # Check formations
    fm = dfs["formations"]
    epl_fm = fm[fm["match_id"].isin(epl_m["match_id"])]
    init_fm = epl_fm[epl_fm["start_expanded_minute"] == 0]
    print(f"\n  formations для АПЛ: {len(epl_fm):,d} строк, стартовых (min=0)={len(init_fm)} (матчей с обеими стартовыми={init_fm.groupby('match_id').size().eq(2).sum()}/{len(epl_m)})")
    print(f"  matches.home_formation nulls={epl_m['home_formation'].isna().sum()}, away_formation nulls={epl_m['away_formation'].isna().sum()}")
    print(f"  matches.home_manager nulls={epl_m['home_manager'].isna().sum()}, referee nulls={epl_m['referee'].isna().sum()}")

    # Check player_match_stats for EPL & cross-comp
    pms = dfs["player_match_stats"]
    epl_pms = pms[pms["comp"] == "eng"]
    print(f"\n  player_match_stats для АПЛ: {len(epl_pms):,d} строк, уникальных матчей={epl_pms['match_id'].nunique()}, уникальных игроков={epl_pms['player_id'].nunique()}")
    epl_player_ids = set(epl_lu["player_id"].unique())
    all_pms_for_epl_players = pms[pms["player_id"].isin(epl_player_ids)]
    print(f"  Всего записей player_match_stats (ВСЕ турниры) для игроков АПЛ: {len(all_pms_for_epl_players):,d} (в т.ч. не-АПЛ: {len(all_pms_for_epl_players) - len(epl_pms):,d})")

    # Check how many EPL teams play other competitions in OpenPlay (UCL/UEL etc.)
    epl_team_ids = set(epl_m["home_team_id"]).union(set(epl_m["away_team_id"]))
    other_matches_epl_teams = matches[(matches["comp"] != "eng") & (matches["home_team_id"].isin(epl_team_ids) | matches["away_team_id"].isin(epl_team_ids))]
    print(f"  Матчи команд АПЛ в других турнирах OpenPlay (UCL/UEL/CWC/SuperCup): {len(other_matches_epl_teams)}")
    print("  Распределение по турнирам:", other_matches_epl_teams["comp"].value_counts().to_dict())

    return epl_m


def cross_check_legacy(epl_m):
    print("\n" + "=" * 80)
    print("4. КРОСС-СВЕРКА OPENPLAY С ТЕКУЩИМ ml_model/epl_final.csv")
    print("=" * 80)
    leg = pd.read_csv(LEGACY_CSV, sep=";")
    leg["MatchDate_dt"] = pd.to_datetime(leg["MatchDate"], format="%d.%m.%Y")

    # Filter legacy to OpenPlay date range (2014-08-01 .. 2025-06-01)
    leg_sub = leg[leg["MatchDate_dt"] >= "2014-08-01"].copy()
    op_sub = epl_m[epl_m["date"] <= leg_sub["MatchDate_dt"].max()].copy()

    print(f"Legacy (epl_final.csv) всего строк: {len(leg)}, с 2014/15: {len(leg_sub)} (сезоны: {sorted(leg_sub['Season'].unique())})")
    print(f"OpenPlay до {leg_sub['MatchDate_dt'].max().date()}: {len(op_sub)}")

    # Print unique teams in both to build exact crosswalk
    leg_teams = sorted(set(leg_sub["HomeTeam"]).union(set(leg_sub["AwayTeam"])))
    op_teams = sorted(set(op_sub["home_team"]).union(set(op_sub["away_team"])))
    print(f"Уникальных команд в периоде пересечения: Legacy={len(leg_teams)}, OpenPlay={len(op_teams)}")

    # Crosswalk dictionary (Legacy epl_final.csv -> OpenPlay team name)
    name_map = {
        "Man United": "Man Utd",
        "Nott'm Forest": "Nottingham Forest",
        "Sheffield United": "Sheff Utd",
        "West Brom": "WBA",
    }
    # Check exact OpenPlay names for any non-matching legacy names
    op_set = set(op_teams)
    unmapped = []
    for t in leg_teams:
        if t in op_set:
            continue
        if t in name_map and name_map[t] in op_set:
            continue
        unmapped.append(t)
    if unmapped:
        print("  Команды Legacy без точного совпадения в OpenPlay:", unmapped)
        print("  Все команды OpenPlay:", op_teams)
        # Try building mapping automatically by printing pairs
        for t in op_teams:
            if t not in set(leg_teams) and t not in name_map.values():
                print("    OpenPlay only:", t)

    # Fix any remaining names dynamically for verification
    # Let's see actual op_teams first if unmapped
    leg_sub["home_op"] = leg_sub["HomeTeam"].map(lambda x: x if x in op_set else name_map.get(x, x))
    leg_sub["away_op"] = leg_sub["AwayTeam"].map(lambda x: x if x in op_set else name_map.get(x, x))

    merged = pd.merge(
        leg_sub,
        op_sub,
        left_on=["MatchDate_dt", "home_op", "away_op"],
        right_on=["date", "home_team", "away_team"],
        how="outer",
        indicator=True,
    )
    print("\n  Результат join по (date, home_team, away_team):")
    print(merged["_merge"].value_counts().to_string())

    both = merged[merged["_merge"] == "both"]
    if len(both) > 0:
        exact_score = (
            (both["FullTimeHomeGoals"] == both["home_score"]) &
            (both["FullTimeAwayGoals"] == both["away_score"])
        )
        leg_res = both["FullTimeResult"]
        op_res = np.where(both["home_score"] > both["away_score"], "H",
                 np.where(both["home_score"] < both["away_score"], "A", "D"))
        exact_1x2 = (leg_res == op_res)
        print(f"  Совпавших матчей: {len(both)} / {len(leg_sub)} ({100*len(both)/len(leg_sub):.2f}% от legacy)")
        print(f"  Точное совпадение счёта: {exact_score.sum()} / {len(both)} ({100*exact_score.mean():.2f}%)")
        print(f"  Точное совпадение исхода 1X2: {exact_1x2.sum()} / {len(both)} ({100*exact_1x2.mean():.2f}%)")
        if (~exact_score).any():
            print("  Расхождения по счёту:")
            print(both.loc[~exact_score, ["Season", "MatchDate", "HomeTeam", "AwayTeam", "FullTimeHomeGoals", "FullTimeAwayGoals", "home_score", "away_score"]].to_string(index=False))

    left_only = merged[merged["_merge"] == "left_only"]
    if len(left_only) > 0:
        print(f"\n  Только в Legacy ({len(left_only)}), первые 10:")
        print(left_only[["Season", "MatchDate", "HomeTeam", "AwayTeam", "home_op", "away_op"]].head(10).to_string(index=False))

    right_only = merged[merged["_merge"] == "right_only"]
    if len(right_only) > 0:
        print(f"\n  Только в OpenPlay до {leg_sub['MatchDate_dt'].max().date()} ({len(right_only)}), первые 10:")
        print(right_only[["season", "date", "home_team", "away_team"]].head(10).to_string(index=False))


if __name__ == "__main__":
    verify_checksums()
    dfs = audit_tables()
    epl_m = audit_epl(dfs)
    cross_check_legacy(epl_m)
