# Inkling

A handwritten E-ink wall calendar for Raspberry Pi. Flip between week and
month, tap a day, write an event with the pen, and Inkling reads your
handwriting, lets you check it, and saves it as text to Google Calendar.

| Month | Week |
| --- | --- |
| ![Month view](docs/screenshots/1-month.png) | ![Week view](docs/screenshots/2-week.png) |
| **Writing on a day** | **Checking what it read** |
| ![Day page with writing](docs/screenshots/4-day-writing.png) | ![Review screen](docs/screenshots/5-review.png) |
| **A multi-day event** | **Its review** |
| ![Week with a vacation bar](docs/screenshots/8-week-multi-day.png) | ![Review of a multi-day event](docs/screenshots/7-review-multi-day.png) |

## What you can write

| You write | You get |
| --- | --- |
| `Dentist 3pm` | Dentist at 3:00 PM, with no set length |
| `Lunch with Sam 12-1pm` | 12:00 – 1:00 PM |
| `Dinner at 7` | 7:00 PM (1–7 with no am/pm means evening) |
| `Pay rent` | An all-day event |
| `Vacation Dec 20-27` | A bar across Dec 20 – 27 |
| `Trip until Friday`, `Camp for 5 days`, `Visit 20th-27th` | A bar from the day you wrote on |
| `Party Jan 3 at 7` | Moves it to Jan 3, 7:00 PM |
| A second line | Becomes the note |

On the review screen you can nudge the time or length, make it all day, or add
and remove days. Set `default_event_minutes` in the config if you'd rather a
single time got a length.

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

To try it on an iPad, run `inkling run --display web` and open the printed link in Safari
(see docs/setup.md).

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
