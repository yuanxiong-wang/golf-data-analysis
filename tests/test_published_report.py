"""Checks for the published junior golf report and its CSV snapshots.

Run with: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import csv
import html
import io
import math
import re
import statistics
import sys
import unicodedata
import unittest
from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_published_snapshots as snapshots  # noqa: E402

DOCS = ROOT / "docs"
REPORT_DIR = DOCS / "junior-golf-report"
# Detailed per-entry snapshot -> the public summary built from it.
DETAIL_FOR = {
    snapshots.ELITE_SUMMARY_CSV: snapshots.ELITE_CSV,
    snapshots.TOYOTA_SUMMARY_CSV: snapshots.TOYOTA_CSV,
}
PLAYER_COLUMNS = {"player", "player_name", "name", "entity", "athlete", "golfer", "team", "leader",
                  "position", "displayed_position", "pos", "rank", "to_par", "score", "score_to_par",
                  "total", "status", "affiliation", "home", "hometown", "r1", "r2", "r3", "r4"}
# Approved public layouts -> (columns that identify one board, column holding the group size).
PUBLIC_LAYOUTS = {
    tuple(snapshots.ELITE_SUMMARY_FIELDS): (("tournament_id",), "finishers"),
    tuple(snapshots.TOYOTA_SUMMARY_FIELDS): (("tournament_id", "board_type"), "listed_entries"),
}
BASELINE_LABELS = {
    "29296": "WIAA Girls D1 (2024)", "29297": "WIAA Girls D2 (2024)",
    "29330": "Elite Invitational Boys (2024)", "29331": "Elite Invitational Girls (2024)",
    "29417": "WIAA Boys D1 (2025)", "29418": "WIAA Boys D2 (2025)", "29422": "WIAA Boys D3 (2025)",
    "29433": "Toyota Junior Boys (2025)", "29434": "Toyota Junior Girls (2025)",
    "29467": "Elite Invitational Boys (2025)", "29468": "Elite Invitational Girls (2025)",
}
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
        self.tables: dict[str, list[list[str]]] = {}
        self._table: list[list[str]] | None = None
        self._cell: list[str] | None = None
        self._open: tuple[str, str] | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            self._table = self.tables.setdefault(attrs["id"], []) if attrs.get("id") else None
        elif tag == "tr" and self._table is not None:
            self._table.append([])
        elif tag in {"td", "th"} and self._table is not None:
            self._cell = []
        if tag == "a" and attrs.get("href") is not None:
            self._open, self._text = ("a", attrs["href"]), []
        elif tag == "time":
            self._open, self._text = ("time", attrs.get("datetime") or ""), []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)
        if self._open:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self._cell is not None:
            self._table[-1].append(" ".join("".join(self._cell).split()).replace("−", "-"))
            self._cell = None
        elif tag == "table":
            self._table = None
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
    site = report_dir.parent.resolve()
    problems += [f"link leaves the site: {link}" for link in links
                 if not (report_dir / link).resolve().is_relative_to(site)]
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


def load_details() -> dict[Path, list[dict[str, str]]]:
    return {path: read_rows(path.read_bytes().decode("utf-8"))[0] for path in DETAIL_FOR.values()}


def same_tenth(shown: str, exact: Fraction) -> bool:
    """Whether `shown` is `exact` rounded to one decimal, halves away from zero."""
    if not re.fullmatch(r"[+-]?\d+\.\d", shown):
        return False
    rounded = Fraction(math.floor(abs(exact) * 10 + Fraction(1, 2)), 10)
    return Fraction(shown) == (rounded if exact >= 0 else -rounded)


def aggregate_problems(row: dict[str, str], to_par: list[int], totals: list[int] | None = None) -> list[str]:
    """Recompute one summary row independently of the builder."""
    label = row.get("tournament_id", "row")
    under = sum(score < 0 for score in to_par)
    counts = {"under_par": under}
    exact = {
        "avg_to_par": Fraction(sum(to_par), len(to_par)),
        "median_to_par": Fraction(statistics.median_low(to_par) + statistics.median_high(to_par), 2),
        "under_par_pct": Fraction(100 * under, len(to_par)),
    }
    if totals is None:
        counts["listed_entries"] = len(to_par)
    else:
        counts |= {"finishers": len(totals), "did_not_finish": int(row["entrants"]) - len(totals)}
        exact |= {"avg_total": Fraction(sum(totals), len(totals)),
                  "median_total": Fraction(statistics.median_low(totals) + statistics.median_high(totals), 2)}
    problems = [f"{label}: {key} is {row[key]}, expected {want}" for key, want in counts.items() if row[key] != str(want)]
    problems += [f"{label}: {key} is {row[key]}, expected about {float(want):.2f}"
                 for key, want in exact.items() if not same_tenth(row[key], want)]
    return problems


def public_csv_problems(text: str) -> list[str]:
    """Accept only approved aggregate layouts with one row per board."""
    records = list(csv.reader(io.StringIO(text.lstrip("\ufeff"), newline="")))
    header = tuple(records[0]) if records else ()
    leaked = sorted({column.strip().lower() for column in header} & PLAYER_COLUMNS)
    if leaked:
        return [f"player-level columns: {', '.join(leaked)}"]
    if header not in PUBLIC_LAYOUTS:
        return ["CSV is not an approved aggregate layout"]
    keys, size = PUBLIC_LAYOUTS[header]
    rows, problems = read_rows(text)
    seen = Counter(tuple(row[key] for key in keys) for row in rows)
    problems += [f"more than one row for board {' '.join(board)}" for board, n in seen.items() if n > 1]
    problems += [f"{size} is {row[size]!r}, too small to publish" for row in rows
                 if not row[size].isdigit() or int(row[size]) < snapshots.MIN_GROUP_SIZE]
    return problems


def known_player_names(data_dir: Path = ROOT / "data") -> set[str]:
    names = set()
    for path in sorted(data_dir.rglob("*.csv")):
        with path.open(newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                name = row.get("player") or row.get("player_name")
                if not name and row.get("board_type", "").lower() in {"player", "individual"}:
                    name = row.get("name") or row.get("entity")
                if name and name.strip():
                    names.add(name.strip())
    return names


def words(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", folded))


def exposure_problems(files: dict[str, bytes], names: set[str]) -> list[str]:
    """Find per-entry CSVs and known player names in a map of site paths to contents."""
    full, truncated = set(), set()
    for name in names:
        # Miniboards cut long names short with an ellipsis.
        (truncated if name.endswith(("…", "...")) else full).add(words(name))
    full.discard("")
    truncated.discard("")
    longest = max((len(name.split()) for name in full), default=0)

    problems = []
    for path, content in sorted(files.items()):
        text = content.decode("utf-8", errors="replace")
        if path.lower().endswith(".csv"):
            problems += [f"{path}: {problem}" for problem in public_csv_problems(text)]
        # Search the raw source and the visible text, so tags or entities cannot hide a name.
        visible = re.sub(r"<[^>]*>", "", text)
        haystack = words(" | ".join([unquote(path), html.unescape(text), html.unescape(visible)]))
        tokens = haystack.split()
        found = {" ".join(tokens[i:i + n]) for n in range(1, longest + 1) for i in range(len(tokens) - n + 1)} & full
        found |= {name for name in truncated if f" {name}" in f" {haystack}"}
        problems += [f"{path}: player name {name!r}" for name in sorted(found)]
    return problems


def shown_stats(row: dict[str, str]) -> list[str]:
    return [row["entrants"], row["finishers"], row["avg_total"], row["median_total"], row["avg_to_par"],
            f"{row['under_par']} ({row['under_par_pct']}%)"]


SHOWN_STATS = ["Entrants", "Finishers", "Avg. total", "Median total", "Avg. to par", "Under par"]


class PublishedReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.markup = REPORT.read_text(encoding="utf-8")
        cls.published = load_published()
        cls.details = load_details()

    def test_generated_date_matches_newest_snapshot(self):
        newest = max(date.fromisoformat(row["captured_on"])
                     for rows in (self.published | self.details).values() for row in rows)
        self.assertEqual(generated_date_problems(self.markup, newest), [])

    def test_download_links(self):
        self.assertEqual(link_problems(self.markup, REPORT_DIR), [])

    def test_csv_structure_and_dates(self):
        self.assertTrue(self.published)
        for path, rows in (self.published | self.details).items():
            with self.subTest(path.name):
                self.assertEqual(read_rows(path.read_bytes().decode("utf-8"))[1], [])
                stamp = re.search(r"_(\d{4}-\d{2}-\d{2})\.csv$", path.name)
                self.assertIsNotNone(stamp, "file name must end with _YYYY-MM-DD.csv")
                self.assertEqual({row["captured_on"] for row in rows}, {stamp.group(1)})
        for public, detail in DETAIL_FOR.items():
            self.assertEqual(self.published[public][0]["captured_on"], self.details[detail][0]["captured_on"])

    def test_scores_and_positions(self):
        for path, rows in self.details.items():
            with self.subTest(path.name):
                if {"status", "total"} <= rows[0].keys():
                    self.assertEqual(full_board_problems(rows), [])
                elif {"displayed_position", "score_to_par"} <= rows[0].keys():
                    self.assertEqual(miniboard_problems(rows), [])
                else:
                    self.fail("no score checks for this CSV layout")

    def test_aggregates_match_details(self):
        elite = self.details[snapshots.ELITE_CSV]
        summary = self.published[snapshots.ELITE_SUMMARY_CSV]
        self.assertEqual(len(summary), len({row["tournament_id"] for row in elite}))
        for row in summary:
            board = [entry for entry in elite if entry["tournament_id"] == row["tournament_id"]]
            done = [entry for entry in board if entry["status"] == "finished"]
            self.assertEqual(row["entrants"], str(len(board)))
            self.assertEqual(aggregate_problems(
                row, [to_par_value(e["to_par"]) for e in done], [int(e["total"]) for e in done]), [])

        toyota = self.details[snapshots.TOYOTA_CSV]
        summary = self.published[snapshots.TOYOTA_SUMMARY_CSV]
        self.assertEqual(len(summary), len({(row["event_name"], row["board_type"]) for row in toyota}))
        for row in summary:
            board = [e for e in toyota if (e["event_name"], e["board_type"]) == (row["event"], row["board_type"])]
            self.assertEqual(aggregate_problems(row, [to_par_value(e["score_to_par"]) for e in board]), [])

        baseline = snapshots.read_csv(snapshots.BASELINE_CSV)
        summary = snapshots.build_baseline_summary(baseline)
        self.assertEqual([row["tournament_id"] for row in summary], list(BASELINE_LABELS))
        self.assertEqual(sum(int(row["entrants"]) for row in summary), len(baseline))
        for row in summary:
            done = [e for e in baseline if e["tournament_id"] == row["tournament_id"] and e["to_par"] != "N/A"]
            self.assertEqual(aggregate_problems(
                row, [to_par_value(e["to_par"]) for e in done], [int(e["total"]) for e in done]), [])

    def test_site_has_no_player_level_data(self):
        names = known_player_names()
        for path, column in ((snapshots.ELITE_CSV, "player"), (snapshots.BASELINE_CSV, "player"),
                             (snapshots.TOYOTA_CSV, "entity")):
            self.assertIn(snapshots.read_csv(path)[-1][column], names)
        self.assertEqual([str(path) for path in DOCS.rglob("*") if path.is_symlink()], [])
        files = {str(path.relative_to(DOCS)): path.read_bytes() for path in DOCS.rglob("*") if path.is_file()}
        self.assertIn("junior-golf-report/index.html", {Path(name).as_posix() for name in files})
        self.assertEqual(exposure_problems(files, names), [])

    def test_report_text_matches_csvs(self):
        report = parse_report(self.markup)
        links = report.local_links()
        for path, rows in self.published.items():
            day = date.fromisoformat(rows[0]["captured_on"])
            self.assertIn(long_date(day), links[f"data/{path.name}"])

        elite = self.details[snapshots.ELITE_CSV]
        status = Counter(row["status"] for row in elite)
        self.assertIn(f"{len(elite)} entries across both boards, including {status['finished']} finishers", self.markup)
        number_words = "zero one two three four five six seven eight nine ten".split()
        self.assertIn(f"and {number_words[status['withdrawn']]} withdrawals", self.markup)
        self.assertEqual(report.tables["elite-summary"], [["Division", *SHOWN_STATS, "Golfstat"]] + [
            [row["division"], *shown_stats(row), f"{row['division']}' leaderboard"]
            for row in self.published[snapshots.ELITE_SUMMARY_CSV]])
        for row in self.published[snapshots.ELITE_SUMMARY_CSV]:
            self.assertIn(row["source_url"], [href for href, _ in report.links])

        self.assertIn(f"{len(self.details[snapshots.TOYOTA_CSV])} leaderboard rows", self.markup)
        self.assertEqual(report.tables["toyota-summary"], [
            ["Division", "Board", "Listed entries", "Avg. to par", "Median to par", "Under par"]] + [
            [row["division"], row["board_type"], row["listed_entries"], row["avg_to_par"], row["median_to_par"],
             f"{row['under_par']} ({row['under_par_pct']}%)"]
            for row in self.published[snapshots.TOYOTA_SUMMARY_CSV]])

        self.assertEqual(report.tables["baseline-summary"], [["Event", "Rounds", *SHOWN_STATS]] + [
            [BASELINE_LABELS[row["tournament_id"]], row["rounds"], *shown_stats(row)]
            for row in snapshots.build_baseline_summary(snapshots.read_csv(snapshots.BASELINE_CSV))])

    def test_snapshots_match_sources(self):
        self.assertEqual(
            set(self.published), set(DETAIL_FOR),
            "add source pages and a check in scripts/build_published_snapshots.py for each published CSV",
        )
        self.assertEqual(snapshots.ELITE_CSV.read_bytes().decode("utf-8"), snapshots.render_elite_csv())
        self.assertEqual(snapshots.toyota_mismatches(), [])
        for path, rendered in snapshots.render_outputs(snapshots.read_csv(snapshots.TOYOTA_CSV)).items():
            self.assertEqual(path.read_bytes(), rendered, path.name)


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

    def test_link_outside_site_is_rejected(self):
        self.assertIn("link leaves the site: ../../README.md",
                      link_problems('<a href="../../README.md">x</a>', REPORT_DIR))

    def test_aggregates_exclude_withdrawals(self):
        base = {"captured_on": "2026-12-02", "event": "E", "event_dates": "d", "division": "Boys"}
        rows = [self.row(**base, player=str(n), total=str(211 + n), to_par=score)
                for n, score in enumerate(["-2", "-1", "E", "+1", "+2"])]
        rows.append(self.row(**base, status="withdrawn", position="", to_par="", r1="90", r2="", r3="", total=""))
        [summary] = snapshots.build_elite_summary(rows)
        self.assertEqual({key: summary[key] for key in snapshots.FULL_BOARD_STAT_FIELDS}, {
            "entrants": "6", "finishers": "5", "did_not_finish": "1", "rounds": "3", "avg_total": "213.0",
            "median_total": "213.0", "avg_to_par": "0.0", "median_to_par": "0.0", "under_par": "2",
            "under_par_pct": "40.0"})
        self.assertEqual(aggregate_problems(summary, [-2, -1, 0, 1, 2], [211, 212, 213, 214, 215]), [])
        self.assertTrue(aggregate_problems(summary | {"avg_total": "214.0"}, [-2, -1, 0, 1, 2],
                                           [211, 212, 213, 214, 215]))

    def test_small_groups_are_not_summarized(self):
        with self.assertRaises(ValueError):
            snapshots.full_board_stats(2, 3, [(210, -3)])
        with self.assertRaises(ValueError):
            snapshots.to_par_stats([-1] * (snapshots.MIN_GROUP_SIZE - 1))

    def test_player_level_csv_is_rejected(self):
        # Checked without names so that anonymized per-entry rows still fail.
        for path in (ROOT / "data").glob("*.csv"):
            with self.subTest(path.name):
                self.assertTrue(exposure_problems({f"nested/{path.name}": path.read_bytes()}, set()))
        public = snapshots.ELITE_SUMMARY_CSV.read_text(encoding="utf-8")
        self.assertEqual(public_csv_problems(public), [])
        self.assertTrue(public_csv_problems(public + public.splitlines(keepends=True)[1]))
        self.assertTrue(public_csv_problems(public.replace("tournament_id", "tournament_id,player", 1)))

    def test_known_player_name_is_rejected(self):
        names = {"Zoë O'Neill", "K. Example…"}
        for leaked in ("<p>ZOË\n O&#39;NEILL</p>", "<b>Zoe</b> O'Neill", "<!-- zoe o neill -->", "K. Exampleson"):
            with self.subTest(leaked):
                self.assertTrue(exposure_problems({"page.html": leaked.encode("utf-8")}, names))
        self.assertTrue(exposure_problems({"zoe-o-neill.png": b""}, names))
        self.assertEqual(exposure_problems({"page.html": b"<p>Zoe and O'Neill</p>"}, names), [])


if __name__ == "__main__":
    unittest.main()
