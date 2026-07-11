"""Timing logic for the booking race.

Given the configured weekly class and the booking-window rule, this computes:
  * the concrete datetime of the *next* occurrence of the target class, and
  * the moment its reservation window opens.

The runner uses these to wait until the window opens and then race to book.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import Config


@dataclass
class Target:
    class_dt: datetime          # when the class starts (tz-aware, gym local time)
    window_opens_at: datetime   # when reservations open (tz-aware)

    def seconds_until_open(self, now: datetime | None = None) -> float:
        now = now or datetime.now(self.window_opens_at.tzinfo)
        return (self.window_opens_at - now).total_seconds()


def next_class_datetime(cfg: Config, now: datetime | None = None) -> datetime:
    """Return the next occurrence of the configured weekly class.

    Picks the soonest future class whose reservation window has not already
    fully closed — i.e. we never target a class that already started.
    """
    tz = cfg.tz
    now = now or datetime.now(tz)

    # Start from today at the class start time, then walk forward to the right
    # weekday, choosing the first occurrence still in the future.
    candidate = now.replace(
        hour=cfg.start_hour, minute=cfg.start_minute, second=0, microsecond=0
    )
    days_ahead = (cfg.weekday - candidate.weekday()) % 7
    candidate = candidate + timedelta(days=days_ahead)
    if candidate <= now:
        candidate = candidate + timedelta(days=7)
    return candidate


def compute_target(cfg: Config, now: datetime | None = None) -> Target:
    class_dt = next_class_datetime(cfg, now=now)
    window_opens_at = class_dt - timedelta(hours=cfg.booking.opens_hours_before)
    return Target(class_dt=class_dt, window_opens_at=window_opens_at)
