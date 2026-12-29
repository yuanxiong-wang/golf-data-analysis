"""Checks for the published junior golf report and its CSV snapshots.

Run with: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import csv
import io
import re
import sys
import unittest
from collections import Counter, defaultdict
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_published_snapshots as snapshots  # noqa: E402

REPORT_DIR = ROOT / "docs" / "junior-golf-report"
REPORT = REPORT_DIR / "index.html"
TO_PAR = re.compile(r"E|[+-][1-9]\d*")
POSITION = re.compile(r"T?[1-9]\d*")


def long_date(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


class ReportParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self.times: list[tuple[str, str]] = []
        self._open: tuple[str, str] | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href") is not None:
            self._open, self._text = ("a", attrs["href"]), []
        elif tag == "time":
            self._open, self._text = ("time", attrs.get("datetime") or ""), []

    def handle_data(self, data):
        if self._open:
            self._text.append(data)

    def handle_endtag(self, tag):
        if self._open and self._open[0] == tag:
            item = (self._open[1], " ".join("".join(self._text).split()))
            (self.links if tag == "a" else self.times).append(item)
            self._open = None

    def local_links(self) -> dict[str, str]:
        links = {}
        for href, text in self.links:
            parts = urlsplit(href)
            if not parts.scheme and not parts.netloc and parts.path:
                links[unquote(parts.path)] = text
        return links


def parse_report(markup: str) -> ReportParser:
    parser = ReportParser()
    parser.feed(markup)
    return parser


def read_rows(text: str) -> tuple[list[dict[str, str]], list[str]]:
    """Return the CSV rows and any structural problems."""
    problems = []
    if not text.endswith("\n"):
        problems.append("file does not end with a newline")
    records = list(csv.reader(io.StringIO(text, newline="")))
    if len(records) < 2:
        return [], problems + ["no data rows"]
    header, rows = records[0], []
    for line, record in enumerate(records[1:], start=2):
        if not record:
            problems.append(f"line {line}: blank line")
        elif len(record) != len(header):
            problems.append(f"line {line}: {len(record)} columns, expected {len(header)}")
        else:
            rows.append(dict(zip(header, record)))
    return rows, problems


def generated_date_problems(markup: str, newest: date) -> list[str]:
    found = [(stamp, text) for stamp, text in parse_report(markup).times if text.startswith("Generated")]
    if len(found) != 1:
        return [f'expected one <time> "Generated" date, found {len(found)}']
    stamp, text = found[0]
    problems = []
    if stamp != newest.isoformat():
        problems.append(f"Generated datetime is {stamp!r}, newest snapshot is {newest.isoformat()}")
    if text != f"Generated {long_date(newest)}":
        problems.append(f"Visible date is {text!r}, expected 'Generated {long_date(newest)}'")
    return problems


def link_problems(markup: str, report_dir: Path) -> list[str]:
    links = parse_report(markup).local_links()
    problems = [f"broken link: {link}" for link in links if not (report_dir / link).is_file()]
    for path in sorted((report_dir / "data").glob("*.csv")):
        if f"data/{path.name}" not in links:
            problems.append(f"published file is not linked: data/{path.name}")
    return problems


def position_problems(board: str, entries: list[tuple[str, str, int]]) -> list[str]:
    """Check (name, position, score) entries, where a lower score ranks higher."""
    scores = [score for _, _, score in entries]
    ties = Counter(scores)
    problems = []
    if scores != sorted(scores):
        problems.append(f"{board}: rows are not in score order")
    for name, position, score in entries:
        rank = 1 + sum(other < score for other in scores)
        expected = f"T{rank}" if ties[score] > 1 else str(rank)
        if position != expected:
            problems.append(f"{board}: {name} has position {position!r}, expected {expected}")
    return problems


def to_par_value(value: str) -> int:
    return 0 if value == "E" else int(value)


def duplicate_problems(keys: list[tuple[str, str]]) -> list[str]:
    return [f"{board}: duplicate entry {name}" for (board, name), n in Counter(keys).items() if n > 1]


def full_board_problems(rows: list[dict[str, str]]) -> list[str]:
    problems = duplicate_problems([(row["tournament_id"], row["player"]) for row in rows])
    rounds = [key for key in (rows[0] if rows else {}) if re.fullmatch(r"r\d", key)]
    boards = defaultdict(list)
    pars = defaultdict(set)
    for row in rows:
        tid, name = row["tournament_id"], row["player"]
        if urlsplit(row["source_url"]).query.split("&").count(f"tid={tid}") != 1:
            problems.append(f"{name}: source_url does not match tournament {tid}")
        played = [row[key] for key in rounds]
        if row["status"] == "withdrawn":
            if row["position"] or row["to_par"] or row["total"]:
                problems.append(f"{name}: withdrawn player has a position or score")
            if any(value and not value.isdigit() for value in played):
                problems.append(f"{name}: invalid round score")
            continue
        if row["status"] != "finished":
            problems.append(f"{name}: unknown status {row['status']!r}")
            continue
        if not all(value.isdigit() for value in [*played, row["total"]]) or not TO_PAR.fullmatch(row["to_par"]):
            problems.append(f"{name}: invalid or missing score")
            continue
        total = int(row["total"])
        if sum(map(int, played)) != total:
            problems.append(f"{name}: rounds add up to {sum(map(int, played))}, total is {total}")
        boards[tid].append((name, row["position"], total))
        pars[tid].add(total - to_par_value(row["to_par"]))
    for tid, entries in boards.items():
        problems += position_problems(tid, entries)
        if len(pars[tid]) != 1:
            problems.append(f"{tid}: to_par values imply different pars {sorted(pars[tid])}")
    return problems


def miniboard_problems(rows: list[dict[str, str]]) -> list[str]:
    keys, boards = [], defaultdict(list)
    problems = []
    for row in rows:
        board, name = f"{row['event_name']} {row['board_type']}", row["entity"]
        keys.append((board, name))
        if not TO_PAR.fullmatch(row["score_to_par"]) or not POSITION.fullmatch(row["displayed_position"]):
            problems.append(f"{name}: invalid score or position")
            continue
        boards[board].append((name, row["displayed_position"], to_par_value(row["score_to_par"])))
    for board, entries in boards.items():
        # A miniboard can cut off partway through its last tie.
        last_position, last_score = entries[-1][1:]
        if last_position.startswith("T") and sum(score == last_score for *_, score in entries) == 1:
            entries[-1] = (entries[-1][0], last_position[1:], last_score)
        problems += position_problems(board, entries)
    return problems + duplicate_problems(keys)


def load_published() -> dict[Path, list[dict[str, str]]]:
    return {
        path: read_rows(path.read_bytes().decode("utf-8"))[0]
        for path in sorted((REPORT_DIR / "data").glob("*.csv"))
    }


class PublishedReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.markup = REPORT.read_text(encoding="utf-8")
        cls.published = load_published()

    def test_generated_date_matches_newest_snapshot(self):
        newest = max(date.fromisoformat(row["captured_on"]) for rows in self.published.values() for row in rows)
        self.assertEqual(generated_date_problems(self.markup, newest), [])

    def test_download_links(self):
        self.assertEqual(link_problems(self.markup, REPORT_DIR), [])

    def test_csv_structure_and_scores(self):
        self.assertTrue(self.published)
        for path, rows in self.published.items():
            with self.subTest(path.name):
                self.assertEqual(read_rows(path.read_bytes().decode("utf-8"))[1], [])
                stamp = re.search(r"_(\d{4}-\d{2}-\d{2})\.csv$", path.name)
                self.assertIsNotNone(stamp, "file name must end with _YYYY-MM-DD.csv")
                self.assertEqual({row["captured_on"] for row in rows}, {stamp.group(1)})
                if {"status", "total"} <= rows[0].keys():
                    self.assertEqual(full_board_problems(rows), [])
                elif {"displayed_position", "score_to_par"} <= rows[0].keys():
                    self.assertEqual(miniboard_problems(rows), [])
                else:
                    self.fail("no score checks for this CSV layout")

    def test_report_text_matches_csvs(self):
        links = parse_report(self.markup).local_links()
        for path, rows in self.published.items():
            day = date.fromisoformat(rows[0]["captured_on"])
            self.assertIn(long_date(day), links[f"data/{path.name}"])

        elite = self.published[snapshots.ELITE_CSV]
        status = Counter(row["status"] for row in elite)
        self.assertIn(f"{len(elite)} entries across both boards, including {status['finished']} finishers", self.markup)
        words = "zero one two three four five six seven eight nine ten".split()
        self.assertIn(f"and {words[status['withdrawn']]} withdrawals", self.markup)
        for tid in ("29510", "29511"):
            winner, runner_up = [row for row in elite if row["tournament_id"] == tid][:2]
            margin = words[int(runner_up["total"]) - int(winner["total"])]
            score = winner["to_par"].replace("-", "−")
            self.assertIn(f"{winner['player']} won with {winner['total']} ({score}), {margin} strokes clear.", self.markup)
            self.assertIn(winner["source_url"], [href for href, _ in parse_report(self.markup).links])

        self.assertIn(f"{len(self.published[snapshots.TOYOTA_CSV])} leaderboard rows", self.markup)

    def test_snapshots_match_sources(self):
        self.assertEqual(
            set(self.published), {snapshots.ELITE_CSV, snapshots.TOYOTA_CSV},
            "add source pages and a check in scripts/build_published_snapshots.py for each published CSV",
        )
        self.assertEqual(snapshots.ELITE_CSV.read_bytes().decode("utf-8"), snapshots.render_elite_csv())
        self.assertEqual(snapshots.toyota_mismatches(), [])


class CheckBehaviourTest(unittest.TestCase):
    """Make sure the checks above reject bad input."""

    def row(self, **changes):
        row = {"tournament_id": "1", "position": "1", "player": "A", "status": "finished", "to_par": "-3",
               "r1": "70", "r2": "70", "r3": "70", "total": "210", "source_url": "https://example.test/?pg=player&tid=1"}
        return row | changes

    def test_missing_or_stale_generated_date(self):
        day = date(2026, 12, 2)
        self.assertTrue(generated_date_problems('<time datetime="2026-12-02">Corrected</time>', day))
        self.assertTrue(generated_date_problems('<time datetime="2026-12-01">Generated December 1, 2026</time>', day))
        self.assertTrue(generated_date_problems('<time datetime="2026-12-02">Generated December 1, 2026</time>', day))

    def test_broken_and_missing_links(self):
        problems = link_problems('<a href="data/missing.csv">x</a>', REPORT_DIR)
        self.assertIn("broken link: data/missing.csv", problems)
        self.assertTrue(any(problem.startswith("published file is not linked") for problem in problems))

    def test_bad_csv_structure(self):
        self.assertTrue(read_rows("a,b\n1,2\n\n")[1])
        self.assertTrue(read_rows("a,b\n1\n")[1])

    def test_bad_scores(self):
        self.assertEqual(full_board_problems([self.row()]), [])
        self.assertTrue(full_board_problems([self.row(r1="71")]))
        self.assertTrue(full_board_problems([self.row(position="2")]))
        self.assertTrue(full_board_problems([self.row(position="T1"), self.row(position="T1")]))
        self.assertTrue(full_board_problems([self.row(status="withdrawn")]))
        self.assertTrue(full_board_problems([
            self.row(), self.row(player="B", position="2", r1="71", total="211")]))

    def test_unknown_source_marker_is_rejected(self):
        source = {"player": "A", "position": "9", "to_par": "N/A", "r1": "70", "r2": "DQ", "r3": "", "r4": "", "total": "-"}
        with self.assertRaises(ValueError):
            snapshots.normalize_elite_row(source)
        self.assertEqual(snapshots.normalize_elite_row(source | {"r2": "W"})["r2"], "")


if __name__ == "__main__":
    unittest.main()
