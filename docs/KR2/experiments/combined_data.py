"""Merge the local team history with FPL without duplicating fixtures."""

import hashlib
import json
from collections import Counter
from dataclasses import replace
from datetime import datetime, time, timezone
from decimal import Decimal
from pathlib import Path

from docs.KR2.data.audit_fpl import LEGACY_NAMES, index, read_csv
from docs.KR2.experiments.fpl_data import (
    MANIFEST, Appearance, Match, _cards, _read_appearances, _source_csv, load_matches,
)


FRESH_SEASON = "2026-27"
ALIASES = {**LEGACY_NAMES, "Coventry City": "Coventry", "Hull City": "Hull", "Ipswich Town": "Ipswich"}


def team_name(name):
    return ALIASES.get(name, name)


def day_key(day):
    # A common date-level clock. Noon is an internal convention, not a claimed kickoff.
    return datetime.combine(day, time(12), timezone.utc)


def _match_key(match):
    return (match.season, match.kickoff.date(), *match.clubs)


def _manifest():
    return dict(
        (path, digest)
        for digest, path in (
            line.split("  ", 1) for line in MANIFEST.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        )
    )


def _fresh_matches(source, manifest, hashes):
    folder = f"data/{FRESH_SEASON}"
    all_fixtures = _source_csv(source, f"{folder}/fixtures.csv", manifest, hashes)
    fixtures = index([row for row in all_fixtures if row["finished"] == "True"], "id")
    for fixture in fixtures.values():
        for field in ("team_h_score", "team_a_score"):
            score = Decimal(fixture[field])
            if not score.is_finite() or score < 0 or score != score.to_integral_value():
                raise ValueError(f"Invalid completed FPL score: {fixture['id']}, {field}")
            fixture[field] = str(int(score))
    team_rows = _source_csv(source, f"{folder}/teams.csv", manifest, hashes)
    teams = index(team_rows, "id")
    players = index(_source_csv(source, f"{folder}/players_raw.csv", manifest, hashes), "id")
    index(list(players.values()), "code")
    rows = _source_csv(source, f"{folder}/gws/merged_gw.csv", manifest, hashes)
    played, counts = _read_appearances(FRESH_SEASON, rows, players, fixtures)
    matches = []
    for fixture_id, fixture in fixtures.items():
        kickoff = datetime.fromisoformat(fixture["kickoff_time"])
        clubs = tuple(teams[fixture[f"team_{side}"]]["code"] for side in ("h", "a"))
        goals = tuple(int(fixture[f"team_{side}_score"]) for side in ("h", "a"))
        yellow, red = _cards(fixture)
        sides = dict(zip(("h", "a"), clubs))
        appearances = tuple(
            Appearance(player, sides[side], started, minutes, stats)
            for player, side, started, minutes, stats in played.get(fixture_id, ())
        )
        matches.append(Match(FRESH_SEASON, fixture_id, kickoff, clubs, goals, yellow, red, appearances))
    if len(matches) != 100:
        raise ValueError(f"Expected 100 finished fresh FPL fixtures, found {len(matches)}")
    positions = {"1": "GK", "2": "DEF", "3": "MID", "4": "FWD"}
    roster = {
        row["code"]: {"team_code": teams[row["team"]]["code"],
                      "name": f"{row['first_name']} {row['second_name']}",
                      "position": positions[row["element_type"]]}
        for row in players.values() if row["element_type"] in positions
    }
    return matches, team_rows, counts, roster


def load_combined(source, fresh, legacy):
    fpl, hashes, _ = load_matches(source)
    recent, fresh_teams, fresh_counts, roster = _fresh_matches(fresh, _manifest(), hashes)
    teams = {}
    previous_team_rows = [
        row for season in sorted({match.season for match in fpl})
        for row in read_csv(source / "data" / season / "teams.csv")[1]
    ]
    for row in previous_team_rows + fresh_teams:
        name = team_name(row["name"])
        if name in teams and teams[name] != row["code"]:
            raise ValueError(f"Conflicting FPL club codes: {name}")
        teams[name] = row["code"]
    legacy_digest = hashlib.sha256(legacy.read_bytes()).hexdigest()
    audit = Path(__file__).with_name("ml-v1-smoke.json")
    if legacy_digest != json.loads(audit.read_text(encoding="utf-8"))["sha256"]["epl_final.csv"]:
        raise ValueError("Legacy CSV differs from the audited version")
    hashes["legacy/epl_final.csv"] = legacy_digest
    _, rows = read_csv(legacy, ";")
    known_names = {row[key] for row in rows for key in ("HomeTeam", "AwayTeam")}
    for i, name in enumerate(sorted(known_names - teams.keys()), start=10000):
        teams[name] = str(i)
    if len(set(teams.values())) != len(teams):
        raise ValueError("Multiple canonical names have the same club code")
    lookup = {_match_key(match): match for match in (*fpl, *recent)}
    if len(lookup) != len(fpl) + len(recent):
        raise ValueError("Duplicate FPL match keys")
    seen = set()
    extra = []
    counts = Counter(legacy=len(rows), fpl_prior=len(fpl), fpl_fresh=len(recent))
    for i, row in enumerate(rows, start=1):
        day = datetime.strptime(row["MatchDate"], "%d.%m.%Y").date()
        clubs = tuple(teams[row[f"{side}Team"]] for side in ("Home", "Away"))
        goals = tuple(int(row[f"FullTime{side}Goals"]) for side in ("Home", "Away"))
        yellow = tuple(int(row[f"{side}YellowCards"]) for side in ("Home", "Away"))
        red = tuple(int(row[f"{side}RedCards"]) for side in ("Home", "Away"))
        season = row["Season"].replace("/", "-")
        outcome = "H" if goals[0] > goals[1] else "A" if goals[0] < goals[1] else "D"
        if outcome != row["FullTimeResult"] or clubs[0] == clubs[1] or min(*goals, *yellow, *red) < 0:
            raise ValueError(f"Bad legacy row: {i}")
        match = Match(season, f"legacy-{i}", day_key(day), clubs, goals, yellow, red)
        key = _match_key(match)
        if key in seen:
            raise ValueError(f"Duplicate legacy match key: {key}")
        seen.add(key)
        other = lookup.get(key)
        if other is None:
            extra.append(match)
        else:
            if goals != other.goals:
                raise ValueError(f"Conflicting score between sources: {key}")
            counts["matched_between_sources"] += 1
            counts["yellow_disagreements"] += yellow != other.yellows
            counts["red_disagreements"] += red != other.reds

    counts["legacy_only"] = len(extra)
    history = sorted(
        (replace(match, kickoff=day_key(match.kickoff.date())) for match in (*extra, *fpl, *recent)),
        key=lambda match: (match.kickoff, match.season, match.fixture),
    )
    if any(a.kickoff.date() >= datetime(2026, 8, 1).date() for a in extra):
        raise ValueError("Legacy data overlap independent evaluation dates")
    return history, teams, hashes, dict(counts), fresh_counts, roster
