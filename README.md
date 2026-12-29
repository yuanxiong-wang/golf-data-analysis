# Golf Data Analysis

Obsidian vault for golf leaderboard data, analysis scripts, and weekly reports.

## Current Contents

- `raw/` stores downloaded source pages.
- `data/` stores parsed datasets.
- `reports/` stores Markdown analysis reports.
- `scripts/` stores reproducible parsing and report-generation scripts.
- `docs/junior-golf-report/index.html` is the boss-facing HTML report page.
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

The first command rebuilds the December 2, 2026 Elite Invitational CSV. It also
compares the August 9, 2026 Toyota CSV with its saved miniboards and leaves that
file untouched, because its tiebreak notes were entered by hand. Pass `--check`
to verify without writing.

The source pages in `raw/published_snapshots/retrieved_2026-12-29/` were
downloaded after both snapshots were published. Player hometowns were removed
from those Elite Invitational leaderboard copies, since the published CSV
leaves them out.

GitHub Actions runs the tests on every pull request and every push to `main`.
When you add a snapshot, save its source pages and register it in
`scripts/build_published_snapshots.py`.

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
