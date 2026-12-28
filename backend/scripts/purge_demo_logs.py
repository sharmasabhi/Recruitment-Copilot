"""Safe Dev/Admin CLI helper to preview or purge stale demo voice screenings and ATS activity logs.

Never runs automatically during normal candidate deletion.
Usage:
  Dry-run (default):  python backend/scripts/purge_demo_logs.py
  Orphaned only:      python backend/scripts/purge_demo_logs.py --orphaned-only --confirm
  Full demo log wipe: python backend/scripts/purge_demo_logs.py --confirm
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.routes.admin import purge_demo_logs_in_db


def main() -> int:
    parser = argparse.ArgumentParser(description="Purge stale demo voice screenings and ATS activity logs.")
    parser.add_argument(
        "--orphaned-only",
        action="store_true",
        help="Only remove rows whose candidate account no longer exists in public.users.",
    )
    parser.add_argument(
        "--include-interviews",
        action="store_true",
        help="Also purge matching interview_reports/sessions.",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Execute deletion. Without --confirm, prints dry-run counts only.",
    )
    args = parser.parse_args()

    counts = purge_demo_logs_in_db(
        orphaned_only=args.orphaned_only,
        include_interviews=args.include_interviews,
        dry_run=not args.confirm,
    )
    mode = "PURGED" if args.confirm else "DRY-RUN"
    scope = "orphaned rows only" if args.orphaned_only else "all demo logs"
    print(f"[{mode} | {scope}] voice_screenings={counts['voice_screenings']}, ats_sync_logs={counts['ats_sync_logs']}, interview_reports={counts['interview_reports']}")
    if not args.confirm:
        print("Re-run with --confirm to execute deletion.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
