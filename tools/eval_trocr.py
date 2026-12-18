"""Measure the on-device handwriting model on sample event lines.

Renders each sample with handwriting-style fonts (a stand-in for real pen ink),
runs TrOCR on it, and prints what it read, its confidence, and how long it took.
Useful for picking ``cloud_threshold``: lines the model gets wrong should mostly
fall below it so the cloud gets a second look.

    python tools/eval_trocr.py --fonts ~/hwfonts [--height 96]
"""

from __future__ import annotations

import argparse
import statistics
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from inkling.recognize.local import TrOCRRecognizer

SAMPLES = [
    "Dentist 3pm", "Lunch with Sam 12-1pm", "Dinner at 7", "Soccer practice 5:30",
    "Call mom", "Dr appointment 10am", "Pick up groceries", "Team meeting 9-10",
    "Haircut 2pm", "Pay rent", "Movie night 8pm", "Flight to Denver 6am",
]


def render(text: str, font_path: Path, height: int) -> Image.Image:
    font = ImageFont.truetype(str(font_path), 64)
    l, t, r, b = font.getbbox(text)
    img = Image.new("L", (r - l + 24, b - t + 24), 255)
    ImageDraw.Draw(img).text((12 - l, 12 - t), text, font=font, fill=0)
    w = round(img.width * height / img.height)
    return img.resize((w, height), Image.LANCZOS).convert("RGB")


def norm(s: str) -> str:
    return " ".join(s.lower().split())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fonts", type=Path, required=True)
    ap.add_argument("--height", type=int, default=96)
    ap.add_argument("--beams", type=int, default=4)
    args = ap.parse_args()

    rec = TrOCRRecognizer(num_beams=args.beams, line_height=args.height)
    t0 = time.perf_counter()
    processor, model = rec._load()
    print(f"model load {time.perf_counter() - t0:.1f}s")

    rows = []
    for font in sorted(args.fonts.glob("*.ttf")):
        for text in SAMPLES:
            img = render(text, font, args.height)
            t = time.perf_counter()
            res = rec._read_line(processor, model, img)
            dt = time.perf_counter() - t
            ok = norm(res.text) == norm(text)
            rows.append((font.stem, text, res.text, res.confidence, dt, ok))
            print(f"{'OK ' if ok else 'BAD'} {res.confidence:.2f} {dt*1000:5.0f}ms "
                  f"{font.stem:18} {text!r:28} -> {res.text!r}")

    good = [r for r in rows if r[5]]
    bad = [r for r in rows if not r[5]]
    print(f"\nexact: {len(good)}/{len(rows)}  median time {statistics.median(r[4] for r in rows)*1000:.0f}ms")
    if good:
        print(f"confidence when right: median {statistics.median(r[3] for r in good):.2f}, min {min(r[3] for r in good):.2f}")
    if bad:
        print(f"confidence when wrong: median {statistics.median(r[3] for r in bad):.2f}, max {max(r[3] for r in bad):.2f}")
    for th in (0.5, 0.6, 0.7, 0.8, 0.9):
        sent = sum(1 for r in rows if r[3] < th)
        missed = sum(1 for r in bad if r[3] >= th)
        print(f"threshold {th:.1f}: {sent}/{len(rows)} lines go to cloud, {missed} wrong lines kept on device")


if __name__ == "__main__":
    main()
