# Inkling

A handwritten E-ink wall calendar for Raspberry Pi. Flip between week and
month, tap a day, write an event with the pen, and Inkling reads your
handwriting, lets you check it, and saves it as text to Google Calendar.

| Month | Week |
| --- | --- |
| ![Month view](docs/screenshots/1-month.png) | ![Week view](docs/screenshots/2-week.png) |
| **Writing on a day** | **Checking what it read** |
| ![Day page with writing](docs/screenshots/4-day-writing.png) | ![Review screen](docs/screenshots/5-review.png) |

## How it works

- **Screens:** month and week views (swipe or arrows to move), a day page you write on,
  and a review screen with suggestions for words it wasn't sure of. Handwriting
  only appears while you write: saved events are text.
- **Handwriting:** read on the Pi with Microsoft's TrOCR model; when it isn't sure
  (often about times), Claude reads it instead. Times like "3pm", "10-11:30"
  or "at 7" become the event time.
- **Google Calendar:** two-way sync. Shows all your calendars and saves new
  events to the main one. Works offline and catches up later.
- **E-ink:** only the changed parts of the screen are refreshed, with a full
  refresh now and then to clear ghosting; pen strokes are drawn straight to the
  screen for low lag.
- **Hardware:** 10.3" ED103TC2 panel on a Modos board, with a Huion Inspiroy 2 L
  pen sensor behind it. Until the panel arrives, a simulator window on a normal
  monitor stands in for it.

## Setup

See **[docs/setup.md](docs/setup.md)** for the Pi, the pen, Google sign-in and
starting on boot.

Quick try on any computer:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[sim,dev]"
inkling run --recognizer demo --no-sync   # mouse = pen; type what you wrote in the terminal
inkling screens                           # save every screen as a PNG
```

## Tests

```bash
pip install -e ".[all,local]"
pytest
```

Google is tested against a fake Google Calendar, the cloud reader against a
mocked API, and the on-device model for real (that test is skipped until the
model has been downloaded once).

## Layout

```
inkling/
  app.py            screens, gestures and the write → review → save flow
  ui/               drawing each screen
  ink.py            strokes, splitting writing into lines
  timeparse.py      "Dentist 3pm" → title + time
  recognize/        on-device (TrOCR), cloud (Claude), hybrid, clean-up
  sync/             Google Calendar sign-in and sync
  input/            Huion pen (evdev) and calibration
  display/          refresh planning, simulator, PNG output
  store.py          SQLite event store
tools/eval_trocr.py measure handwriting accuracy and speed
```
