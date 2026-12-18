"""Command line: ``inkling run``, ``inkling google-login`` and friends."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import CONFIG_DIR, EXAMPLE, Settings


def make_recognizer(kind: str, settings: Settings):
    from .recognize.cloud import ClaudeRecognizer
    from .recognize.console import ConsoleRecognizer
    from .recognize.hybrid import HybridRecognizer
    from .recognize.local import TrOCRRecognizer

    if kind == "demo":
        return ConsoleRecognizer()
    if kind == "local":
        return TrOCRRecognizer()
    if kind == "cloud":
        return ClaudeRecognizer()
    local = TrOCRRecognizer()
    return HybridRecognizer(local if local.available() else None, ClaudeRecognizer(),
                            threshold=settings.cloud_threshold)


def make_sync(settings: Settings, store):
    try:
        from .sync.google import GoogleSync
        from .sync.google_auth import build_service
    except ImportError:
        return None
    return GoogleSync(store, lambda: build_service(settings.google_token_path), settings.tz,
                      interval_s=settings.sync_minutes * 60)


def cmd_run(args) -> int:
    from .app import App
    from .store import EventStore

    settings = Settings.load()
    store = EventStore(settings.db_path)
    if args.display == "sim":
        from .display.sim import PygameDisplay

        display = PygameDisplay(settings.width, settings.height, scale=args.scale,
                                simulate_timing=not args.no_eink_timing)
    elif args.display == "web":
        from .display.web import WebDisplay

        display = WebDisplay(settings.width, settings.height, port=args.port)
    elif args.display == "png":
        from .display.png import PngDisplay

        display = PngDisplay(settings.width, settings.height, args.out or "frames")
    else:
        print("The real-panel driver (Modos) arrives with the hardware; use --display sim for now.")
        return 2
    sync = None if args.no_sync else make_sync(settings, store)
    app = App(settings, store, display, make_recognizer(args.recognizer or settings.recognizer, settings),
              sync=sync)
    if args.display == "web":
        display.attach(app)
        print("\nInkling is running. On your iPad (same Wi-Fi), open:\n")
        for u in display.urls():
            print("   ", u)
        print("\nKeep this window open. Press Ctrl+C here to stop.\n", flush=True)
    polls = []
    if hasattr(display, "poll"):
        polls.append(display.poll)
    if args.input == "huion":
        from .input.calibration import Calibration
        from .input.evdev_pen import EvdevPen

        cal = Calibration.load(settings.calibration_path) if settings.calibration_path.exists() else None
        pen = EvdevPen(cal, screen_px=(settings.width, settings.height)).start()
        polls.append(pen.poll)
    if sync is not None:
        sync.start()
    try:
        app.run(polls)
    except KeyboardInterrupt:
        pass
    finally:
        display.close()
        if sync is not None:
            sync.stop()
    return 0


def cmd_screens(args) -> int:
    """Render every screen with sample events to PNG files."""
    from .demo import render_all

    out = Path(args.out)
    for p in render_all(out):
        print(p)
    return 0


def cmd_google_login(args) -> int:
    from .sync.google_auth import login

    s = Settings.load()
    login(s.google_client_path, s.google_token_path, open_browser=not args.no_browser, port=args.port)
    print(f"Signed in. Token saved to {s.google_token_path}")
    return 0


def cmd_sync(args) -> int:
    from .store import EventStore

    s = Settings.load()
    store = EventStore(s.db_path)
    sync = make_sync(s, store)
    if sync is None:
        print("Install inkling[google] first.")
        return 2
    ok = sync.sync_once()
    print(sync.status_text(s.tz) if ok else f"Sync failed: {sync.last_error}")
    for c in store.calendars():
        print(f"  {'*' if c.primary else ' '} {c.name}{' (read-only)' if c.read_only else ''}")
    return 0 if ok else 1


def cmd_calibrate(args) -> int:
    from .calibrate import run_calibration

    return run_calibration(Settings.load(), args.display)


def cmd_init(args) -> int:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    p = CONFIG_DIR / "config.toml"
    if p.exists():
        print(f"{p} already exists")
    else:
        p.write_text(EXAMPLE)
        print(f"Wrote {p}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="inkling", description="Handwritten E-ink calendar")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="start the calendar")
    r.add_argument("--display", choices=["sim", "png", "web", "modos"], default="sim",
                   help="sim: window on this computer; web: a tablet's browser on the same network")
    r.add_argument("--port", type=int, default=8080, help="port for --display web")
    r.add_argument("--input", choices=["mouse", "huion"], default="mouse",
                   help="mouse works in the simulator window; huion reads the pen tablet")
    r.add_argument("--recognizer", choices=["hybrid", "local", "cloud", "demo"])
    r.add_argument("--scale", type=float, help="simulator window scale (default: fit screen)")
    r.add_argument("--no-eink-timing", action="store_true", help="skip simulated refresh delays")
    r.add_argument("--no-sync", action="store_true")
    r.add_argument("--out", help="folder for --display png")
    r.set_defaults(fn=cmd_run)

    s = sub.add_parser("screens", help="save every screen as a PNG (with sample events)")
    s.add_argument("out", nargs="?", default="screens")
    s.set_defaults(fn=cmd_screens)

    g = sub.add_parser("google-login", help="sign in to Google Calendar (once)")
    g.add_argument("--no-browser", action="store_true")
    g.add_argument("--port", type=int, default=8765)
    g.set_defaults(fn=cmd_google_login)

    sy = sub.add_parser("sync", help="sync with Google Calendar once and list calendars")
    sy.set_defaults(fn=cmd_sync)

    c = sub.add_parser("calibrate", help="line the pen up with the screen (tap 4 targets)")
    c.add_argument("--display", choices=["sim"], default="sim")
    c.set_defaults(fn=cmd_calibrate)

    i = sub.add_parser("init", help="write an example config file")
    i.set_defaults(fn=cmd_init)

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
