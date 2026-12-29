#!/usr/bin/env python3
"""Build and verify the snapshots behind the junior golf report.

Detailed, per-entry snapshots live in data/. Only the aggregate summaries
derived from them are written under docs/junior-golf-report/data/.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
from fractions import Fraction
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
DATA = ROOT / "data"
PUBLISHED = ROOT / "docs" / "junior-golf-report" / "data"

# No pages were saved when these CSVs were first published. These copies were
# retrieved afterwards and match the published results.
SOURCES = ROOT / "raw" / "published_snapshots" / "retrieved_2026-12-29"
ELITE_SOURCES = SOURCES / "elite_invitational"
TOYOTA_SOURCES = SOURCES / "toyota"

ELITE_CAPTURED_ON = "2026-12-02"
ELITE_CSV = DATA / f"junior_golf_elite_invitational_{ELITE_CAPTURED_ON}.csv"
ELITE_SUMMARY_CSV = PUBLISHED / f"junior_golf_elite_invitational_summary_{ELITE_CAPTURED_ON}.csv"
# Archive event ID -> (tournament ID, division).
ELITE_EVENTS = {"28295": ("29510", "Boys"), "28296": ("29511", "Girls")}
ROUNDS = ("r1", "r2", "r3")
ELITE_FIELDS = [
    "captured_on", "event", "event_dates", "division", "tournament_id", "position",
    "player", "status", "to_par", *ROUNDS, "total", "source_url",
]

TOYOTA_CAPTURED_ON = "2026-08-09"
TOYOTA_CSV = DATA / f"junior_golf_miniboard_leaders_{TOYOTA_CAPTURED_ON}.csv"
TOYOTA_SUMMARY_CSV = PUBLISHED / f"junior_golf_miniboard_summary_{TOYOTA_CAPTURED_ON}.csv"
# Tournament ID, board type, division, in snapshot order.
TOYOTA_BOARDS = [
    ("29483", "team", "Junior Boys"),
    ("29483", "player", "Junior Boys"),
    ("29482", "team", "Junior Girls"),
    ("29482", "player", "Junior Girls"),
]

BASELINE_CSV = DATA / "junior_golf_full_player_leaderboards_current.csv"

# Refuse to summarize groups so small that the figures describe one entry.
MIN_GROUP_SIZE = 5
SUMMARY_KEY_FIELDS = ["captured_on", "event", "event_dates", "division", "tournament_id"]
TO_PAR_FIELDS = ["avg_to_par", "median_to_par", "under_par", "under_par_pct"]
FULL_BOARD_STAT_FIELDS = [
    "entrants", "finishers", "did_not_finish", "rounds", "avg_total", "median_total", *TO_PAR_FIELDS,
]
ELITE_SUMMARY_FIELDS = [*SUMMARY_KEY_FIELDS, *FULL_BOARD_STAT_FIELDS, "source_url"]
TOYOTA_SUMMARY_FIELDS = [
    *SUMMARY_KEY_FIELDS, "board_type", "listed_entries", *TO_PAR_FIELDS, "source_url",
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
    """Map a parsed leaderboard row to the snapshot score columns."""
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


def render_csv(fields: list[str], rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def render_elite_csv(sources: Path = ELITE_SOURCES) -> str:
    return render_csv(ELITE_FIELDS, build_elite_rows(sources))


def toyota_mismatches(sources: Path = TOYOTA_SOURCES, csv_path: Path = TOYOTA_CSV) -> list[str]:
    """Compare the Toyota snapshot rows with the saved miniboards.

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
        problems.append(f"{csv_path.name}: {len(actual)} rows in snapshot, {len(expected)} in saved miniboards")
    for line, (want, got) in enumerate(zip(expected, actual), start=2):
        if want != got:
            problems.append(f"{csv_path.name}:{line}: snapshot has {got}, source has {want}")
    return problems


def to_par_value(value: str) -> int:
    if value == "E":
        return 0
    if not re.fullmatch(r"[+-]?\d+", value):
        raise ValueError(f"Unrecognized score to par: {value!r}")
    return int(value)


def one_decimal(value: Fraction, signed: bool = False) -> str:
    """Round to one decimal place, halves away from zero."""
    tenths = int(abs(value) * 10 + Fraction(1, 2))  # int() truncates toward zero
    text = f"{tenths // 10}.{tenths % 10}"
    if value < 0 and tenths:
        text = f"-{text}"
    return f"+{text}" if signed and not text.startswith("-") and text != "0.0" else text


def mean(values: list[int]) -> Fraction:
    return Fraction(sum(values), len(values))


def median(values: list[int]) -> Fraction:
    ordered, middle = sorted(values), len(values) // 2
    if len(ordered) % 2:
        return Fraction(ordered[middle])
    return Fraction(ordered[middle - 1] + ordered[middle], 2)


def to_par_stats(scores: list[int]) -> dict[str, str]:
    if len(scores) < MIN_GROUP_SIZE:
        raise ValueError(f"Cannot summarize {len(scores)} scores; at least {MIN_GROUP_SIZE} are required")
    under = sum(score < 0 for score in scores)
    return {
        "avg_to_par": one_decimal(mean(scores), signed=True),
        "median_to_par": one_decimal(median(scores), signed=True),
        "under_par": str(under),
        "under_par_pct": one_decimal(Fraction(100 * under, len(scores))),
    }


def full_board_stats(entrants: int, rounds: int, finished: list[tuple[int, int]]) -> dict[str, str]:
    """Summarize one full leaderboard. `finished` holds (total, to_par) for finishers only."""
    if len({total - score for total, score in finished}) > 1:
        raise ValueError("Finishers on one board imply different pars")
    totals = [total for total, _ in finished]
    stats = to_par_stats([score for _, score in finished])
    return {
        "entrants": str(entrants),
        "finishers": str(len(finished)),
        "did_not_finish": str(entrants - len(finished)),
        "rounds": str(rounds),
        "avg_total": one_decimal(mean(totals)),
        "median_total": one_decimal(median(totals)),
        **stats,
    }


def group_rows(rows: list[dict[str, str]], *keys: str) -> list[list[dict[str, str]]]:
    groups: dict[tuple[str, ...], list[dict[str, str]]] = {}
    for row in rows:
        groups.setdefault(tuple(row[key] for key in keys), []).append(row)
    return list(groups.values())


def build_elite_summary(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    summary = []
    for board in group_rows(rows, "tournament_id"):
        unknown = {row["status"] for row in board} - {"finished", "withdrawn"}
        if unknown:
            raise ValueError(f"Unknown status values: {sorted(unknown)}")
        finished = [(int(row["total"]), to_par_value(row["to_par"])) for row in board if row["status"] == "finished"]
        first = board[0]
        summary.append(
            {key: first[key] for key in SUMMARY_KEY_FIELDS}
            | full_board_stats(len(board), len(ROUNDS), finished)
            | {"source_url": first["source_url"]}
        )
    return summary


def build_toyota_summary(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Summarize the leading entries shown on each miniboard."""
    boards = {(kind, division): tid for tid, kind, division in TOYOTA_BOARDS}
    summary = []
    for board in group_rows(rows, "event_name", "board_type"):
        first = board[0]
        kind = {"Team": "team", "Individual": "player"}[first["board_type"]]
        summary.append(
            {
                "captured_on": first["captured_on"],
                "event": first["event_name"],
                "event_dates": first["event_dates"],
                "division": first["division"],
                "tournament_id": boards[(kind, first["division"])],
                "board_type": first["board_type"],
                "listed_entries": str(len(board)),
                **to_par_stats([to_par_value(row["score_to_par"]) for row in board]),
                "source_url": first["source_url"],
            }
        )
    return summary


def build_baseline_summary(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Summarize each baseline event from the displayed totals.

    An entry finished only if it has both a numeric total and a score to par.
    """
    summary = []
    for board in group_rows(rows, "tournament_id"):
        finished, round_counts = [], set()
        for row in board:
            if row["to_par"] == "N/A" and row["total"] in {"N/A", "-", ""}:
                continue
            if not row["total"].isdigit():
                raise ValueError(f"{row['tournament_id']}: unexpected total {row['total']!r}")
            finished.append((int(row["total"]), to_par_value(row["to_par"])))
            round_counts.add(sum(row[f"r{n}"].isdigit() and int(row[f"r{n}"]) > 0 for n in range(1, 5)))
        if len(round_counts) != 1:
            raise ValueError(f"{board[0]['tournament_id']}: finishers played different numbers of rounds")
        summary.append(
            {key: board[0][key] for key in ("tournament_id", "event", "dates")}
            | full_board_stats(len(board), round_counts.pop(), finished)
        )
    return summary


def render_outputs(toyota_rows: list[dict[str, str]]) -> dict[Path, bytes]:
    """Return every file this script generates."""
    elite_rows = build_elite_rows()
    outputs = {
        ELITE_CSV: render_csv(ELITE_FIELDS, elite_rows).encode("utf-8"),
        ELITE_SUMMARY_CSV: render_csv(ELITE_SUMMARY_FIELDS, build_elite_summary(elite_rows)).encode("utf-8"),
    }
    if toyota_rows:
        toyota = render_csv(TOYOTA_SUMMARY_FIELDS, build_toyota_summary(toyota_rows))
        outputs[TOYOTA_SUMMARY_CSV] = toyota.encode("utf-8")
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify without writing")
    args = parser.parse_args()

    problems = toyota_mismatches()
    for path, rendered in render_outputs(read_csv(TOYOTA_CSV) if not problems else []).items():
        if args.check:
            if not path.exists() or path.read_bytes() != rendered:
                problems.append(f"{path.name} differs from the saved source pages")
        elif not problems:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(rendered)
            print(f"wrote {path.relative_to(ROOT)}")

    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems and args.check:
        print("Snapshots and published summaries match their saved source pages.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
