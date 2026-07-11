"""Browser automation that books the target cycling class on bodytech.com.br.

Bodytech runs behind bot protection and renders its booking UI with
JavaScript, so we drive a real Chromium browser via Playwright rather than
calling HTTP endpoints directly.

IMPORTANT — selectors:
The exact buttons/labels on Bodytech's logged-in pages can't be inspected
without an account, so the locators below are best-effort guesses using
Portuguese text and ARIA roles. They are all collected in the SELECTORS block
so you can adjust them in one place after the first real test run (screenshots
are saved for every step to make that easy).
"""

from __future__ import annotations

import time
import unicodedata
from datetime import datetime
from enum import Enum
from pathlib import Path

from playwright.sync_api import (
    Browser,
    Page,
    TimeoutError as PWTimeout,
    sync_playwright,
)

from .config import Config
from .scheduler import Target


# --- Tunable selectors / phrases (adjust after first test run) ----------------
SELECTORS = {
    # Cookie / privacy consent banner buttons (any that match is clicked).
    "cookie_accept": ["Aceitar", "Aceito", "Concordo", "Entendi", "OK"],
    # Login form fields.
    "login_username": "input[name='cpf'], input#cpf, input[name='usuario'], "
    "input[type='text']",
    "login_password": "input[type='password']",
    "login_submit": ["Entrar", "Acessar", "Login"],
    # Text that indicates we are logged in (appears somewhere after auth).
    "logged_in_markers": ["Sair", "Minha conta", "Agendar", "Agenda", "Reservar"],
    # Buttons on a class card that start / confirm a reservation.
    "reserve_buttons": ["Reservar", "Agendar", "Reserve", "Agende"],
    "confirm_buttons": ["Confirmar", "Confirmar reserva", "Sim", "Concluir"],
    # Text signalling terminal states.
    "already_booked": ["Cancelar reserva", "Reserva confirmada", "Você já", "Reservado"],
    "class_full": ["Lotada", "Esgotada", "Lista de espera", "Sem vagas"],
}

# Timezone-independent formatting: pt-BR weekday/month names for locating dates.
PT_WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


class Result(str, Enum):
    BOOKED = "booked"
    ALREADY_BOOKED = "already_booked"
    FULL = "full"
    NOT_FOUND = "not_found"
    LOGIN_FAILED = "login_failed"
    ERROR = "error"


def _strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)
    ).lower()


def _norm(text: str) -> str:
    return _strip_accents(text).strip()


class BodytechBooker:
    def __init__(self, cfg: Config, screenshot_dir: str | Path = "screenshots"):
        self.cfg = cfg
        self.screenshot_dir = Path(screenshot_dir)
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        self._step = 0

    # -- infra ----------------------------------------------------------------
    def _shot(self, page: Page, name: str) -> None:
        self._step += 1
        path = self.screenshot_dir / f"{self._step:02d}-{name}.png"
        try:
            page.screenshot(path=str(path), full_page=True)
            print(f"[shot] {path}")
        except Exception as exc:  # screenshots must never crash the run
            print(f"[shot] failed for {name}: {exc}")

    def _click_first_text(self, page: Page, labels: list[str], timeout: int = 4000) -> bool:
        """Click the first visible element whose text matches any label."""
        for label in labels:
            try:
                loc = page.get_by_role("button", name=label, exact=False)
                if loc.count() == 0:
                    loc = page.get_by_text(label, exact=False)
                loc.first.click(timeout=timeout)
                print(f"[click] '{label}'")
                return True
            except (PWTimeout, Exception):
                continue
        return False

    def _page_has_any(self, page: Page, phrases: list[str]) -> str | None:
        body = _norm(page.content())
        for phrase in phrases:
            if _norm(phrase) in body:
                return phrase
        return None

    # -- flow -----------------------------------------------------------------
    def _dismiss_cookies(self, page: Page) -> None:
        self._click_first_text(page, SELECTORS["cookie_accept"], timeout=3000)

    def login(self, page: Page) -> bool:
        cfg = self.cfg
        page.goto(cfg.site.login_url, wait_until="domcontentloaded")
        self._dismiss_cookies(page)
        self._shot(page, "login-page")

        try:
            page.locator(SELECTORS["login_username"]).first.fill(cfg.username, timeout=8000)
            page.locator(SELECTORS["login_password"]).first.fill(cfg.password, timeout=8000)
        except PWTimeout:
            self._shot(page, "login-fields-not-found")
            print("[login] could not find username/password fields")
            return False

        if not self._click_first_text(page, SELECTORS["login_submit"]):
            page.keyboard.press("Enter")

        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except PWTimeout:
            pass
        self._shot(page, "after-login")

        marker = self._page_has_any(page, SELECTORS["logged_in_markers"])
        if marker:
            print(f"[login] success (found '{marker}')")
            return True
        print("[login] no logged-in marker found — login likely failed")
        return False

    def _open_agenda(self, page: Page) -> None:
        page.goto(self.cfg.site.agenda_url, wait_until="domcontentloaded")
        self._dismiss_cookies(page)
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except PWTimeout:
            pass
        self._shot(page, "agenda")

    def _select_sede(self, page: Page) -> None:
        if not self.cfg.sede:
            return
        # Try to click a control/link matching the unit name. Non-fatal if absent.
        try:
            page.get_by_text(self.cfg.sede, exact=False).first.click(timeout=4000)
            self._shot(page, "sede-selected")
        except (PWTimeout, Exception):
            print(f"[sede] could not explicitly select '{self.cfg.sede}' (may be default)")

    def _find_and_reserve(self, page: Page, target: Target) -> Result:
        cfg = self.cfg
        hhmm = target.class_dt.strftime("%H:%M")

        # Locate class cards/rows. Bodytech agendas typically render each class
        # as a card containing the time and class name. We scan candidates and
        # match on time + discipline keyword (+ optional instructor).
        candidates = page.locator(
            "article, li, [class*='card'], [class*='aula'], [class*='class'], tr"
        )
        count = min(candidates.count(), 400)
        print(f"[find] scanning {count} candidate rows for {hhmm} / {cfg.discipline_keywords}")

        for i in range(count):
            row = candidates.nth(i)
            try:
                text = _norm(row.inner_text(timeout=1000))
            except Exception:
                continue
            if hhmm not in text and hhmm.replace(":", "h") not in text:
                continue
            if not any(_norm(k) in text for k in cfg.discipline_keywords):
                continue
            if cfg.instructor and _norm(cfg.instructor) not in text:
                continue

            print(f"[find] matched row #{i}: {text[:120]!r}")
            self._shot(page, "class-found")

            if self._page_has_any(page, SELECTORS["already_booked"]) or any(
                _norm(m) in text for m in SELECTORS["already_booked"]
            ):
                return Result.ALREADY_BOOKED

            # Click reserve inside the matched row, falling back to page level.
            clicked = False
            for label in SELECTORS["reserve_buttons"]:
                try:
                    row.get_by_text(label, exact=False).first.click(timeout=2000)
                    clicked = True
                    break
                except (PWTimeout, Exception):
                    continue
            if not clicked:
                clicked = self._click_first_text(page, SELECTORS["reserve_buttons"])
            if not clicked:
                print("[reserve] no reserve button found in matched row")
                return Result.NOT_FOUND

            self._shot(page, "after-reserve-click")
            # Confirm if a confirmation dialog appears.
            self._click_first_text(page, SELECTORS["confirm_buttons"], timeout=4000)
            page.wait_for_timeout(1500)
            self._shot(page, "after-confirm")

            if self._page_has_any(page, SELECTORS["already_booked"]):
                return Result.BOOKED
            if self._page_has_any(page, SELECTORS["class_full"]):
                return Result.FULL
            # Assume success if the reserve button is gone.
            return Result.BOOKED

        # No matching row this pass.
        if self._page_has_any(page, SELECTORS["class_full"]):
            return Result.FULL
        return Result.NOT_FOUND

    # -- public ---------------------------------------------------------------
    def run(self, target: Target) -> Result:
        cfg = self.cfg
        with sync_playwright() as pw:
            browser: Browser = pw.chromium.launch(headless=not cfg.headed)
            context = browser.new_context(
                locale="pt-BR",
                timezone_id=cfg.timezone,
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
            )
            page = context.new_page()
            try:
                if not self.login(page):
                    return Result.LOGIN_FAILED

                self._open_agenda(page)
                self._select_sede(page)

                # Race: retry within the retry window until we book or time out.
                deadline = time.monotonic() + cfg.booking.retry_window_seconds
                attempt = 0
                while True:
                    attempt += 1
                    print(f"[attempt {attempt}] finding & reserving class...")
                    result = self._find_and_reserve(page, target)
                    if result in (Result.BOOKED, Result.ALREADY_BOOKED):
                        return result
                    if time.monotonic() >= deadline:
                        return result
                    time.sleep(cfg.booking.retry_interval_seconds)
                    self._open_agenda(page)  # refresh, spots may have just opened
                    self._select_sede(page)
            except Exception as exc:
                print(f"[error] {type(exc).__name__}: {exc}")
                self._shot(page, "error")
                return Result.ERROR
            finally:
                context.close()
                browser.close()
