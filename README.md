# Inkling

A handwritten E-ink wall calendar for Raspberry Pi. Flip between week and
month, tap a day, write an event with the pen, and Inkling reads your
handwriting, lets you check it, and saves it as text to Google Calendar.

Work in progress. Setup instructions are coming in `docs/`.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[sim,dev]"
inkling screens            # save every screen as a PNG
inkling run --recognizer demo --no-sync   # simulator window; mouse = pen
pytest
```
