"""Configuration loading for the Bodytech cycling auto-scheduler.

Reads class criteria from a YAML file and credentials from environment
variables (a local .env file for development, GitHub Secrets in CI).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml


@dataclass
class BookingRules:
    opens_hours_before: float
    retry_window_seconds: int
    retry_interval_seconds: float
    lead_seconds: float


@dataclass
class SiteUrls:
    login_url: str
    agenda_url: str


@dataclass
class Config:
    sede: str
    discipline_keywords: list[str]
    instructor: str
    weekday: int
    start_time: str  # "HH:MM"
    timezone: str
    booking: BookingRules
    site: SiteUrls
    headed: bool

    # Credentials (from env, never from the YAML file)
    username: str = ""
    password: str = ""

    # Optional extra keywords the booking flow may need
    extra: dict = field(default_factory=dict)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def start_hour(self) -> int:
        return int(self.start_time.split(":")[0])

    @property
    def start_minute(self) -> int:
        return int(self.start_time.split(":")[1])


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (no external dependency).

    Only sets variables that are not already present in the environment, so
    real environment variables (e.g. GitHub Secrets) always win.
    """
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def load_config(config_path: str | os.PathLike | None = None) -> Config:
    """Load and validate configuration.

    Args:
        config_path: path to the YAML config. Defaults to ``config.yaml`` in the
            project root, falling back to ``config.example.yaml``.
    """
    root = Path(__file__).resolve().parent.parent
    _load_dotenv(root / ".env")

    if config_path is None:
        candidate = root / "config.yaml"
        config_path = candidate if candidate.exists() else root / "config.example.yaml"

    data = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}

    booking = data.get("booking", {}) or {}
    site = data.get("site", {}) or {}

    cfg = Config(
        sede=data.get("sede", ""),
        discipline_keywords=[k.lower() for k in data.get("discipline_keywords", [])],
        instructor=(data.get("instructor") or "").strip(),
        weekday=int(data.get("weekday", 0)),
        start_time=str(data.get("start_time", "00:00")),
        timezone=data.get("timezone", "America/Sao_Paulo"),
        booking=BookingRules(
            opens_hours_before=float(booking.get("opens_hours_before", 48)),
            retry_window_seconds=int(booking.get("retry_window_seconds", 120)),
            retry_interval_seconds=float(booking.get("retry_interval_seconds", 3)),
            lead_seconds=float(booking.get("lead_seconds", 2)),
        ),
        site=SiteUrls(
            login_url=site.get("login_url", "https://www.bodytech.com.br/login"),
            agenda_url=site.get("agenda_url", "https://www.bodytech.com.br/agenda"),
        ),
        headed=bool(data.get("headed", False)),
        username=os.environ.get("BODYTECH_USERNAME", ""),
        password=os.environ.get("BODYTECH_PASSWORD", ""),
    )

    _validate(cfg)
    return cfg


def _validate(cfg: Config) -> None:
    problems = []
    if not cfg.username or not cfg.password:
        problems.append(
            "Missing credentials. Set BODYTECH_USERNAME and BODYTECH_PASSWORD "
            "(in .env locally, or as GitHub Secrets in CI)."
        )
    if not cfg.discipline_keywords:
        problems.append("config: discipline_keywords must not be empty.")
    if not (0 <= cfg.weekday <= 6):
        problems.append("config: weekday must be 0 (Monday) .. 6 (Sunday).")
    if ":" not in cfg.start_time:
        problems.append("config: start_time must be HH:MM.")
    if problems:
        raise SystemExit("Configuration error:\n  - " + "\n  - ".join(problems))
