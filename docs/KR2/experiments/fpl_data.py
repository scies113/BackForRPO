"""Load the audited FPL seasons into match and player records."""

import ast
import hashlib
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from docs.KR2.data.audit_fpl import PLAYING_POSITIONS, SEASONS, index, read_csv
from ml_model.lineup_features import PLAYER_FIELDS


WARMUP_SEASON = "2022-23"
SOURCE_COMMIT = "7ca01d3821a68ced454cd1f2195be40ed697629b"
MANIFEST = Path(__file__).resolve().parents[1] / "data" / "fpl-source.sha256"


@dataclass(frozen=True)
class Appearance:
    player: str
    club: str
    started: bool
    minutes: int
    stats: tuple[float, ...]


@dataclass(frozen=True)
class Match:
    season: str
    fixture: str
    kickoff: datetime
    clubs: tuple[str, str]
    goals: tuple[int, int]
    yellows: tuple[int, int]
    reds: tuple[int, int]
    appearances: tuple[Appearance, ...] = ()

    def xi(self, club):
        return frozenset(row.player for row in self.appearances if row.started and row.club == club)


def _source_csv(source, relative, manifest, hashes):
    path = source / relative
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if manifest[relative] != digest:
        raise ValueError(f"FPL checksum mismatch: {relative}")
    hashes[relative] = digest
    return read_csv(path)[1]


def _cards(fixture):
    events = {event["identifier"]: event for event in ast.literal_eval(fixture["stats"])}
    return tuple(
        tuple(sum(int(card["value"]) for card in events[identifier][side]) for side in ("h", "a"))
        for identifier in ("yellow_cards", "red_cards")
    )


def _read_appearances(season, rows, players, fixtures):
    seen = {}
    records = defaultdict(list)
    counts = Counter(raw_rows=len(rows), exact_duplicates=0, assistant_manager_rows=0)
    for row in rows:
        fixture = fixtures[row["fixture"]]
        identity = (row["fixture"], row["element"])
        if identity in seen:
            if seen[identity] != row:
                raise ValueError(f"Conflicting FPL rows: {season}, {identity}")
            counts["exact_duplicates"] += 1
            continue
        seen[identity] = row
        player = players[row["element"]]
        if row["position"] == "AM" and player["element_type"] == "5":
            counts["assistant_manager_rows"] += 1
            continue
        if row["position"] not in PLAYING_POSITIONS or row["starts"] not in {"0", "1"}:
            raise ValueError(f"Invalid FPL starter or position: {season}, {identity}")
        side = {"True": "h", "False": "a"}[row["was_home"]]
        other = "a" if side == "h" else "h"
        if (
            row["opponent_team"] != fixture[f"team_{other}"]
            or row["kickoff_time"] != fixture["kickoff_time"]
            or any(row[f"team_{side}_score"] != fixture[f"team_{side}_score"] for side in ("h", "a"))
        ):
            raise ValueError(f"FPL appearance disagrees with fixture: {season}, {identity}")
        minutes = int(row["minutes"])
        stats = tuple(float(row[field]) for field in PLAYER_FIELDS)
        if minutes < 0 or any(not math.isfinite(stat) or stat < 0 for stat in stats):
            raise ValueError(f"Invalid FPL statistics: {season}, {identity}")
        if minutes > 0 or row["starts"] == "1":
            records[row["fixture"]].append(
                (player["code"], side, row["starts"] == "1", minutes, stats)
            )
            counts["retained_players"] += 1
    counts["unused_player_rows"] = (
        counts["raw_rows"] - counts["exact_duplicates"] - counts["assistant_manager_rows"]
        - counts["retained_players"]
    )
    return records, dict(counts)


def load_matches(source):
    manifest = {
        path: digest
        for line in MANIFEST.read_text(encoding="utf-8").splitlines() if not line.startswith("#")
        for digest, path in [line.split("  ", 1)]
    }
    hashes = {}
    summary = {}
    matches = []
    for season in (WARMUP_SEASON, *SEASONS):
        folder = f"data/{season}"
        fixtures = index(_source_csv(source, f"{folder}/fixtures.csv", manifest, hashes), "id")
        teams = index(_source_csv(source, f"{folder}/teams.csv", manifest, hashes), "id")
        index(list(teams.values()), "code")
        appearances = {}
        counts = {"matches": len(fixtures)}
        if season != WARMUP_SEASON:
            players = index(_source_csv(source, f"{folder}/players_raw.csv", manifest, hashes), "id")
            index(list(players.values()), "code")
            rows = _source_csv(source, f"{folder}/gws/merged_gw.csv", manifest, hashes)
            appearances, appearance_counts = _read_appearances(season, rows, players, fixtures)
            counts.update(appearance_counts)
        for fixture_id, fixture in fixtures.items():
            kickoff = datetime.fromisoformat(fixture["kickoff_time"])
            if fixture["finished"] != "True" or kickoff.tzinfo is None:
                raise ValueError(f"Fixture is incomplete: {season}, {fixture_id}")
            kickoff = kickoff.astimezone(timezone.utc)
            clubs = tuple(teams[fixture[f"team_{side}"]]["code"] for side in ("h", "a"))
            goals = tuple(int(fixture[f"team_{side}_score"]) for side in ("h", "a"))
            yellows, reds = _cards(fixture)
            club_from_side = dict(zip(("h", "a"), clubs))
            played = tuple(
                Appearance(player, club_from_side[side], started, minutes, stats)
                for player, side, started, minutes, stats in appearances.get(fixture_id, ())
            )
            match = Match(season, fixture_id, kickoff, clubs, goals, yellows, reds, played)
            home, away = map(match.xi, clubs)
            if season != WARMUP_SEASON and (len(home) != 11 or len(away) != 11 or home & away):
                raise ValueError(f"Incomplete FPL starting XI: {season}, {fixture_id}")
            matches.append(match)
        summary[season] = counts
    return sorted(matches, key=lambda match: (match.kickoff, match.season, int(match.fixture))), hashes, summary
