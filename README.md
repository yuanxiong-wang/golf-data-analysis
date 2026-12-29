# Golf Data Analysis

Obsidian vault for golf leaderboard data, analysis scripts, and weekly reports.

## Current Contents

- `raw/` stores downloaded source pages.
- `data/` stores parsed datasets.
- `reports/` stores Markdown analysis reports.
- `scripts/` stores reproducible parsing and report-generation scripts.
- `docs/junior-golf-report/index.html` is the public HTML report page, showing
  aggregate results only.
- `tests/` checks the published report and its CSV snapshots.

## Start Here

- [Junior Golf HTML Report](docs/junior-golf-report/index.html)
- [GKZID Growth Targeting Brief](reports/gkzid_growth_targeting_2026-06-19.md)
- [Junior Golf Deep Dive](reports/junior_golf_deep_dive_2026-06-04.md)
- [Golfstat Source Inventory](reports/golfstat_data_inventory_2026-06-04.md)

## Rebuild Latest Report

```sh
python3 scripts/build_weekly_report.py
```

The current report uses Golfstat tournament ID `26416` for The Carolina Cup.

## Publish Report Snapshots

```sh
python3 scripts/build_published_snapshots.py
python3 -m unittest discover -s tests
```

Detailed snapshots stay in `data/`:

- `data/junior_golf_elite_invitational_2026-12-02.csv`
- `data/junior_golf_miniboard_leaders_2026-08-09.csv`

GitHub Pages serves `docs/`, so the report and its downloads contain only
aggregate results. The first command rebuilds the December 2, 2026 Elite
Invitational snapshot in `data/`. It also compares the August 9, 2026 Toyota
snapshot with its saved miniboards and leaves that file untouched, because its
tiebreak notes were entered by hand. It then writes one public summary CSV for
each snapshot to `docs/junior-golf-report/data/`, with one row per division or
leaderboard. Pass `--check` to verify without writing.

The source pages in `raw/published_snapshots/retrieved_2026-12-29/` were
downloaded after both snapshots were first recorded. Player hometowns were
removed from those Elite Invitational leaderboard copies, since the snapshot
CSV leaves them out.

GitHub Actions runs the tests on every pull request and every push to `main`.
When you add a snapshot, save its source pages and register it in
`scripts/build_published_snapshots.py` and register its public summary layout
in `tests/test_published_report.py`. The tests fail if a per-entry CSV or a
player name found in `data/` appears anywhere under `docs/`. They also compare
the summary tables in `index.html` with the computed figures, so update the
page whenever those figures change.

### Aggregate definitions

- `entrants`: every entry listed on a leaderboard.
- `finishers`: entries that have both a final total and a score to par.
- `did_not_finish`: all other entrants, such as withdrawals.
- `avg_total`, `median_total`, `avg_to_par`, `median_to_par`: calculated over
  finishers only, across all `rounds` of the event. Totals are the ones
  Golfstat displayed.
- `under_par` and `under_par_pct`: the number and percentage of finishers
  below par. Even par does not count.
- The Toyota miniboards list only the leading entries. `listed_entries` counts
  them, and the other columns in that file describe those entries alone.

Averages, medians, and percentages are rounded to one decimal place, with
halves rounded away from zero. The builder refuses to summarize fewer than
five finishers or listed entries. Summary files omit each board's best and
worst scores, since each of those describes a single entry.

## Import FlareMo Inbox (Local Only)

This script is kept locally and is excluded from Git by `.gitignore`. Fresh
clones do not include it. Where it is installed, run:

```sh
export FLAREMO_URL="https://your-flaremo.example.com"
export FLAREMO_TAGS="gkzid,wiaa"
export FLAREMO_ACCESS_CLIENT_ID="..."
export FLAREMO_ACCESS_CLIENT_SECRET="..."
python3 scripts/export_flaremo_inbox.py
```

Writes tagged notes to `Inbox/FlareMo YYYY-MM.md`. Set `OBSIDIAN_VAULT` to export into another vault.
