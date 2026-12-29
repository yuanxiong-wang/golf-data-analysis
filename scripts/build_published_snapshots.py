#!/usr/bin/env python3
"""Build and verify the CSV snapshots published with the junior golf report."""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_golfstat_source_inventory import parse_eventlist_events  # noqa: E402
from build_junior_golf_deep_dive import (  # noqa: E402
    parse_event_detail_pages,
    parse_full_player_page,
    parse_miniboard_leaders,
)

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = ROOT / "docs" / "junior-golf-report" / "data"

# No pages were saved when these CSVs were first published. These copies were
# retrieved afterwards and match the published results.
SOURCES = ROOT / "raw" / "published_snapshots" / "retrieved_2026-12-29"
ELITE_SOURCES = SOURCES / "elite_invitational"
TOYOTA_SOURCES = SOURCES / "toyota"

ELITE_CAPTURED_ON = "2026-12-02"
ELITE_CSV = PUBLISHED / f"junior_golf_elite_invitational_{ELITE_CAPTURED_ON}.csv"
# Archive event ID -> (tournament ID, division).
ELITE_EVENTS = {"28295": ("29510", "Boys"), "28296": ("29511", "Girls")}
ROUNDS = ("r1", "r2", "r3")
ELITE_FIELDS = [
    "captured_on", "event", "event_dates", "division", "tournament_id", "position",
    "player", "status", "to_par", *ROUNDS, "total", "source_url",
]

TOYOTA_CSV = PUBLISHED / "junior_golf_miniboard_leaders_2026-08-09.csv"
# Tournament ID, board type, division, in published order.
TOYOTA_BOARDS = [
    ("29483", "team", "Junior Boys"),
    ("29483", "player", "Junior Boys"),
    ("29482", "team", "Junior Girls"),
    ("29482", "player", "Junior Girls"),
]


def iso_date_range(value: str) -> str:
    """Convert 'Nov 05 - Nov 07 2026' to '2026-11-05 to 2026-11-07'."""
    match = re.fullmatch(r"(\w{3} \d{1,2}) - (\w{3} \d{1,2}) (\d{4})", value.strip())
    if not match:
        raise ValueError(f"Unrecognized date range: {value!r}")
    start, end, year = match.groups()
    first, last = (datetime.strptime(f"{part} {year}", "%b %d %Y").date() for part in (start, end))
    if last < first:
        raise ValueError(f"Date range ends before it starts: {value!r}")
    return f"{first.isoformat()} to {last.isoformat()}"


def normalize_elite_row(row: dict[str, str]) -> dict[str, str]:
    """Map a parsed leaderboard row to the published score columns."""
    player = row["player"]
    rounds = [row[key] for key in ROUNDS]
    if row["r4"]:
        raise ValueError(f"{player}: unexpected fourth round {row['r4']!r}")

    markers = [index for index, value in enumerate(rounds) if value in {"W", "WD"}]
    if markers:
        cut = markers[0]
        played, rest = rounds[:cut], rounds[cut + 1:]
        if not all(value.isdigit() and int(value) > 0 for value in played) or any(
            value not in {"", "0"} for value in rest
        ):
            raise ValueError(f"{player}: unexpected rounds around withdrawal: {rounds}")
        if row["total"].isdigit() or row["to_par"] != "N/A":
            raise ValueError(f"{player}: withdrawn player has a score")
        kept = played + [""] * (len(ROUNDS) - cut)
        return {"position": "", "status": "withdrawn", "to_par": "", **dict(zip(ROUNDS, kept)), "total": ""}

    if not all(value.isdigit() and int(value) > 0 for value in [*rounds, row["total"]]):
        raise ValueError(f"{player}: incomplete or unrecognized scores: {rounds}, total {row['total']!r}")
    return {key: row[key] for key in ("position", "to_par", *ROUNDS, "total")} | {"status": "finished"}


def build_elite_rows(sources: Path = ELITE_SOURCES) -> list[dict[str, str]]:
    archive = {
        event["event_id"]: event
        for event in parse_eventlist_events(
            (sources / "eventlist_junior_golf.html").read_text(encoding="utf-8", errors="replace"), "I"
        )
    }
    details = {detail["event_id"]: detail for detail in parse_event_detail_pages(sources)}

    rows: list[dict[str, str]] = []
    for event_id, (tid, division) in ELITE_EVENTS.items():
        if event_id not in archive or details.get(event_id, {}).get("tournament_id") != tid:
            raise ValueError(f"Event {event_id} is not linked to tournament {tid} in the saved archive pages")
        event_dates = iso_date_range(archive[event_id]["dates"])
        if iso_date_range(details[event_id]["dates"]) != event_dates:
            raise ValueError(f"Event {event_id} dates differ between the archive and detail pages")

        page = sources / f"player_{tid}.html"
        parsed = parse_full_player_page(page)
        on_page = len(re.findall(r'<div id="Player\d+"', page.read_text(encoding="utf-8", errors="replace")))
        if not parsed or len(parsed) != on_page:
            raise ValueError(f"{page.name}: parsed {len(parsed)} of {on_page} players")

        for row in parsed:
            if row["tournament_id"] != tid or row["event"] != archive[event_id]["event"]:
                raise ValueError(f"{page.name}: unexpected event {row['tournament_id']} {row['event']!r}")
            rows.append(
                {
                    "captured_on": ELITE_CAPTURED_ON,
                    "event": row["event"],
                    "event_dates": event_dates,
                    "division": division,
                    "tournament_id": tid,
                    "player": row["player"],
                    **normalize_elite_row(row),
                    "source_url": details[event_id]["full_player_url"],
                }
            )
    return rows


def render_elite_csv(sources: Path = ELITE_SOURCES) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=ELITE_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(build_elite_rows(sources))
    return buffer.getvalue()


def toyota_mismatches(sources: Path = TOYOTA_SOURCES, csv_path: Path = TOYOTA_CSV) -> list[str]:
    """Compare the published Toyota rows with the saved miniboards.

    official_note holds hand-entered tiebreak outcomes, so this file is
    verified against its sources and is never regenerated.
    """
    leaders = parse_miniboard_leaders({tid for tid, _, _ in TOYOTA_BOARDS}, sources)
    expected = []
    for tid, board, division in TOYOTA_BOARDS:
        for row in leaders:
            if row["tournament_id"] == tid and row["board_type"] == board:
                expected.append(
                    (row["event"], iso_date_range(row["dates"]), division,
                     "Team" if board == "team" else "Individual",
                     row["position"], row["name"], row["score"])
                )
    with csv_path.open(newline="", encoding="utf-8") as fh:
        actual = [
            (row["event_name"], row["event_dates"], row["division"], row["board_type"],
             row["displayed_position"], row["entity"], row["score_to_par"])
            for row in csv.DictReader(fh)
        ]
    if not expected:
        return [f"No Toyota miniboard rows found in {sources}"]
    problems = []
    if len(expected) != len(actual):
        problems.append(f"{csv_path.name}: {len(actual)} rows published, {len(expected)} in saved miniboards")
    for line, (want, got) in enumerate(zip(expected, actual), start=2):
        if want != got:
            problems.append(f"{csv_path.name}:{line}: published {got}, source has {want}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify without writing")
    args = parser.parse_args()

    problems = toyota_mismatches()
    rendered = render_elite_csv().encode("utf-8")
    if args.check:
        if not ELITE_CSV.exists() or ELITE_CSV.read_bytes() != rendered:
            problems.append(f"{ELITE_CSV.name} differs from the saved source pages")
    elif not problems:
        ELITE_CSV.write_bytes(rendered)
        print(f"wrote {ELITE_CSV.relative_to(ROOT)}")

    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems and args.check:
        print("Published snapshots match their saved source pages.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
