"""Entry point: wait for the reservation window, then book the cycling class.

Usage:
    python -m src.main                # normal run
    python -m src.main --dry-run      # log in, find the class, but DON'T book
    python -m src.main --now          # skip the wait, attempt immediately
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime

from .booking import BodytechBooker, Result
from .config import load_config
from .scheduler import compute_target


def _wait_until_window(cfg, target, skip_wait: bool) -> None:
    """Sleep until just before the reservation window opens.

    GitHub Actions cron can fire several minutes late, so the workflow is
    scheduled a bit early and we do the precise waiting here.
    """
    now = datetime.now(cfg.tz)
    seconds = target.seconds_until_open(now) - cfg.booking.lead_seconds

    print(f"[plan] class starts   : {target.class_dt:%Y-%m-%d %H:%M %Z}")
    print(f"[plan] window opens at : {target.window_opens_at:%Y-%m-%d %H:%M:%S %Z}")
    print(f"[plan] now             : {now:%Y-%m-%d %H:%M:%S %Z}")
    print(f"[plan] seconds to open : {seconds:.0f}")

    if skip_wait:
        print("[plan] --now given: attempting immediately, not waiting.")
        return

    if seconds <= 0:
        print("[plan] window already open — attempting immediately.")
        return

    # A very long wait usually means the workflow fired for the wrong class
    # occurrence; guard against sleeping for hours in CI.
    max_wait = 30 * 60
    if seconds > max_wait:
        print(
            f"[plan] window opens in {seconds/60:.1f} min (> {max_wait/60:.0f} min). "
            "Exiting; schedule the workflow closer to the open time."
        )
        sys.exit(0)

    print(f"[wait] sleeping {seconds:.0f}s until the window opens...")
    time.sleep(seconds)


def main() -> int:
    parser = argparse.ArgumentParser(description="Bodytech cycling auto-scheduler")
    parser.add_argument("--config", default=None, help="path to config YAML")
    parser.add_argument(
        "--now", action="store_true", help="skip waiting; attempt booking now"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="log in and locate the class but do not reserve",
    )
    args = parser.parse_args()

    cfg = load_config(args.config)
    target = compute_target(cfg)

    if args.dry_run:
        # Force a harmless run: no waiting, and swap reserve/confirm labels so
        # nothing is actually clicked to book.
        from . import booking

        booking.SELECTORS["reserve_buttons"] = ["__dry_run_never_matches__"]
        print("[dry-run] will locate the class but NOT reserve it.")

    _wait_until_window(cfg, target, skip_wait=args.now or args.dry_run)

    booker = BodytechBooker(cfg)
    result = booker.run(target)

    print(f"\n=== RESULT: {result.value} ===")
    # Exit non-zero on outcomes that need attention, so CI surfaces them.
    if result in (Result.BOOKED, Result.ALREADY_BOOKED):
        return 0
    if args.dry_run and result == Result.NOT_FOUND:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
