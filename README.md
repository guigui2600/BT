# Bodytech cycling auto-scheduler 🚴

Automatically reserves your weekly **indoor cycling (Bike)** class on
[Bodytech Brasil](https://www.bodytech.com.br) the instant the booking window
opens — so you never lose your spot to a full class again.

It drives a real Chromium browser (via [Playwright](https://playwright.dev/))
to log into your account, open the agenda, find your class, and reserve it.
It runs on a schedule via **GitHub Actions**, so nothing needs to stay on at
home.

> **Status: working scaffold that needs one real test pass.**
> Bodytech's booking pages sit behind your personal login and bot protection,
> so the exact buttons couldn't be inspected while building this. The flow is
> written with resilient Portuguese text/role selectors and takes a screenshot
> at every step. Your first `dry-run` will show whether the selectors match;
> if any don't, they're all collected in one place (`SELECTORS` in
> [`src/booking.py`](src/booking.py)) to adjust. See
> [Finishing configuration](#finishing-configuration).

---

## How it works

1. **Timing** ([`src/scheduler.py`](src/scheduler.py)) computes the next
   occurrence of your configured weekly class and the exact moment its
   reservation window opens (`class time − opens_hours_before`).
2. **Wait** ([`src/main.py`](src/main.py)) sleeps until just before that moment
   (GitHub cron fires early on purpose; the precise wait happens here).
3. **Book** ([`src/booking.py`](src/booking.py)) logs in, opens the agenda,
   finds the class row by time + name (+ optional instructor), clicks
   **Reservar**, confirms, and retries for a couple of minutes in case spots
   appear a beat late.

## Setup

### 1. Configure your class

```bash
cp config.example.yaml config.yaml
```

Edit `config.yaml`:

| Field | Meaning |
|-------|---------|
| `sede` | Your Bodytech unit name, as shown on the site |
| `discipline_keywords` | Words to match the class name (`bike`, `cycling`, …) |
| `instructor` | Optional — only book if this instructor teaches |
| `weekday` | `0`=Mon … `6`=Sun |
| `start_time` | Class start, 24h `HH:MM`, gym local time |
| `timezone` | IANA tz, default `America/Sao_Paulo` |
| `booking.opens_hours_before` | **Confirm this for your unit** (often 24 or 48) |

`config.yaml` holds **no passwords** — it's safe to commit. Keep the repo
**private** anyway.

### 2. Provide your credentials

**Locally:**
```bash
cp .env.example .env      # then edit .env with your CPF + password
```

**On GitHub** (Settings → Secrets and variables → Actions → *New repository
secret*), add:
- `BODYTECH_USERNAME` — your CPF (digits only)
- `BODYTECH_PASSWORD` — your password

### 3. Install & test locally

```bash
pip install -r requirements.txt
python -m playwright install chromium

# Watch it run without booking anything (opens a real browser if headed: true):
python -m src.main --dry-run
```

Check the `screenshots/` folder to see exactly what it saw at each step.

### 4. Schedule it

Edit the `cron` in
[`.github/workflows/book-cycling.yml`](.github/workflows/book-cycling.yml) so
it fires **~15 minutes before your window opens** (the file has a worked
example). GitHub cron is in **UTC** and can run a few minutes late — that's why
we start early and wait precisely in code.

Push, then trigger a **dry-run** from the **Actions** tab to confirm login and
class-finding work end to end before relying on the schedule.

## Finishing configuration

Because the logged-in pages couldn't be seen from the build environment, expect
to adjust a few selectors after your first `--dry-run`:

1. Run `python -m src.main --dry-run` (locally with `headed: true` is easiest).
2. Open the numbered PNGs in `screenshots/`.
3. If login or class-finding failed, tweak the matching entries in the
   `SELECTORS` dict at the top of [`src/booking.py`](src/booking.py) — they're
   all in one block, using button text / ARIA roles.
4. Re-run until the dry-run reports it located your class, then do a real run.

If Bodytech turns out to allow booking **only** in the mobile app (not the
web agenda), the fallback is to reverse-engineer the app's API — tell me and
we'll go that route.

## Commands

```bash
python -m src.main            # wait for the window, then book (production)
python -m src.main --now      # skip the wait, try to book right now
python -m src.main --dry-run  # log in + locate the class, but DON'T book
```

## Project layout

```
config.example.yaml            # class criteria template -> copy to config.yaml
.env.example                   # credentials template     -> copy to .env
src/config.py                  # loads YAML + env/secrets
src/scheduler.py               # computes class time & window-open time
src/booking.py                 # Playwright automation (SELECTORS live here)
src/main.py                    # entry point: wait -> book
.github/workflows/book-cycling.yml   # scheduled GitHub Actions run
```

## Notes & etiquette

- This automates **your own** account for **your own** personal booking — the
  same actions you'd do by hand. Don't book classes you won't attend; repeated
  no-shows can get accounts penalized under Bodytech's reservation policy.
- Credentials live only in `.env` (git-ignored) or GitHub Secrets — never in
  code or `config.yaml`.
