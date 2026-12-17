"""Render the four screens: month, week, day (writing) and review.

Each render function returns the frame and the list of tap targets on it.
Nothing here reads the clock, the store or the pen: everything comes in as
arguments, so screens are easy to test and screenshot.
"""

from __future__ import annotations

import calendar as _cal
from datetime import date, datetime, timedelta, tzinfo

from PIL import Image, ImageDraw

from ..ink import InkPage, draw_stroke
from ..model import Event
from ..timeparse import format_range, format_short_time, format_time
from .state import Draft, Hit, Tool, UIState, View
from .theme import (BLACK, DARK_GRAY, GRAY, LIGHT, WHITE, Scale, chevron, ellipsize,
                    font, new_canvas, pen_icon, text_width, wrap)

DOW = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
DOW_LONG = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# ---------------------------------------------------------------- calendar math
def week_start_of(d: date, week_start: int) -> date:
    """week_start: 0=Monday … 6=Sunday."""
    return d - timedelta(days=(d.weekday() - week_start) % 7)


def month_grid(year: int, month: int, week_start: int) -> list[list[date]]:
    first = date(year, month, 1)
    start = week_start_of(first, week_start)
    last = date(year, month, _cal.monthrange(year, month)[1])
    weeks = []
    d = start
    while d <= last:
        weeks.append([d + timedelta(days=i) for i in range(7)])
        d += timedelta(days=7)
    return weeks


# ---------------------------------------------------------------- shared pieces
def _box(d: ImageDraw.ImageDraw, rect, sc: Scale, fill=WHITE, outline=BLACK, width=None, radius=12):
    d.rounded_rectangle(rect, radius=sc.u(radius), fill=fill, outline=outline,
                        width=width if width is not None else sc.u(2))


def _button(d, sc: Scale, rect, label: str, hits: list[Hit], action: str, arg=None,
            primary=False, size=22, bold=False):
    _box(d, rect, sc, fill=BLACK if primary else WHITE)
    f = font(sc.u(size), bold or primary)
    tw = text_width(f, label)
    cx = (rect[0] + rect[2]) / 2
    cy = (rect[1] + rect[3]) / 2
    d.text((cx - tw / 2, cy), label, font=f, fill=WHITE if primary else BLACK, anchor="lm")
    hits.append(Hit(tuple(int(v) for v in rect), action, arg))


def _icon_button(d, sc: Scale, x: int, y: int, left: bool, hits, action):
    s = sc.u(64)
    rect = (x, y, x + s, y + s)
    _box(d, rect, sc)
    chevron(d, x + s // 2, y + s // 2, sc.u(28), left, width=sc.u(4))
    hits.append(Hit(rect, action))
    return rect


def _header(img, d, sc: Scale, st: UIState, title: str, hits: list[Hit], toggle: bool,
            back: str | None = None, title_w: int = 320):
    u = sc.u
    H = u(96)
    by = (H - u(64)) // 2
    x = u(24)
    if back:
        f = font(u(22))
        w = int(text_width(f, back)) + u(64)
        rect = (x, by, x + w, by + u(64))
        _box(d, rect, sc)
        chevron(d, x + u(28), by + u(32), u(24), True, width=u(4))
        d.text((x + u(48), by + u(32)), back, font=f, fill=BLACK, anchor="lm")
        hits.append(Hit(rect, "back"))
        x = rect[2] + u(16)
    if not back:
        _icon_button(d, sc, x, by, True, hits, "prev")
        x += u(64) + u(16)
        ft = font(u(36 if len(title) < 16 else 32), True)
        d.text((x + u(title_w) / 2, H / 2), ellipsize(ft, title, u(title_w)), font=ft,
               fill=BLACK, anchor="mm")
        x += u(title_w) + u(16)
        _icon_button(d, sc, x, by, False, hits, "next")
        x += u(64) + u(16)
        _button(d, sc, (x, by, x + u(110), by + u(64)), "Today", hits, "today")
    else:
        # Day view: prev / title / next centred.
        cw = u(64) * 2 + u(16) * 2 + u(title_w)
        x = (sc.width - cw) // 2
        _icon_button(d, sc, x, by, True, hits, "prev")
        x += u(64) + u(16)
        ft = font(u(34), True)
        d.text((x + u(title_w) / 2, H / 2), ellipsize(ft, title, u(title_w)), font=ft,
               fill=BLACK, anchor="mm")
        x += u(title_w) + u(16)
        _icon_button(d, sc, x, by, False, hits, "next")
    right = sc.width - u(24)
    if toggle:
        tw = u(112)
        rect = (right - 2 * tw, by, right, by + u(64))
        _box(d, rect, sc)
        for i, (label, view) in enumerate((("Week", View.WEEK), ("Month", View.MONTH))):
            r = (rect[0] + i * tw, rect[1], rect[0] + (i + 1) * tw, rect[3])
            active = st.view == view
            if active:
                d.rounded_rectangle(r, radius=u(10), fill=BLACK)
            f = font(u(22), active)
            d.text(((r[0] + r[2]) / 2, (r[1] + r[3]) / 2), label, font=f,
                   fill=WHITE if active else BLACK, anchor="mm")
            hits.append(Hit(r, "view", view))
        right = rect[0] - u(20)
    if st.status:
        f = font(u(16))
        d.text((right, H / 2), st.status, font=f, fill=DARK_GRAY, anchor="rm")
    d.line([(0, H - u(1.5)), (sc.width, H - u(1.5))], fill=BLACK, width=u(3))
    return H


def _banner(img, d, sc: Scale, st: UIState):
    """Busy/message banner along the bottom edge (over everything)."""
    text = st.busy or st.message
    if not text:
        return
    u = sc.u
    f = font(u(20), True)
    w = int(text_width(f, text)) + u(48)
    h = u(56)
    x = (sc.width - w) // 2
    y = sc.height - h - u(120)
    d.rounded_rectangle((x, y, x + w, y + h), radius=u(12), fill=BLACK)
    d.text((x + w / 2, y + h / 2), text, font=f, fill=WHITE, anchor="mm")


def _event_label(e: Event, short: bool) -> tuple[str, str]:
    if e.all_day:
        return "", e.title
    return (format_short_time(e.start) if short else format_time(e.start)), e.title


# ---------------------------------------------------------------- month
def render_month(sc: Scale, st: UIState, events_by_day: dict[date, list[Event]],
                 week_start: int) -> tuple[Image.Image, list[Hit]]:
    u = sc.u
    img, d = new_canvas(sc)
    hits: list[Hit] = []
    title = st.cursor.strftime("%B %Y")
    top = _header(img, d, sc, st, title, hits, toggle=True)
    order = [(week_start + i) % 7 for i in range(7)]
    col_w = sc.width / 7
    dow_h = u(40)
    fd = font(u(16), True)
    for i, wd in enumerate(order):
        d.text((i * col_w + u(12), top + dow_h / 2), DOW[wd], font=fd, fill=BLACK, anchor="lm")
    top += dow_h
    d.line([(0, top), (sc.width, top)], fill=BLACK, width=u(2))
    weeks = month_grid(st.cursor.year, st.cursor.month, week_start)
    row_h = (sc.height - top) / len(weeks)
    fnum = font(u(22), True)
    fnum_other = font(u(22))
    fev = font(u(16))
    fev_b = font(u(16), True)
    fmore = font(u(14), True)
    line_h = u(20) + u(4)
    for r, week in enumerate(weeks):
        for c, day in enumerate(week):
            x0, y0 = int(c * col_w), int(top + r * row_h)
            x1, y1 = int((c + 1) * col_w), int(top + (r + 1) * row_h)
            if c < 6:
                d.line([(x1, y0), (x1, y1)], fill=BLACK, width=1)
            d.line([(x0, y1), (x1, y1)], fill=BLACK, width=1)
            pad = u(10)
            ny = y0 + u(8)
            label = str(day.day)
            in_month = day.month == st.cursor.month
            if day == st.today:
                w = int(text_width(fnum, label)) + u(16)
                d.rounded_rectangle((x0 + pad, ny, x0 + pad + w, ny + u(30)), radius=u(8), fill=BLACK)
                d.text((x0 + pad + w / 2, ny + u(15)), label, font=fnum, fill=WHITE, anchor="mm")
            else:
                d.text((x0 + pad, ny + u(15)), label, font=fnum if in_month else fnum_other,
                       fill=BLACK if in_month else DARK_GRAY, anchor="lm")
            ey = ny + u(30) + u(6)
            evs = events_by_day.get(day, [])
            room = max(0, int((y1 - u(6) - ey) // line_h))
            show = evs if len(evs) <= room else evs[: max(0, room - 1)]
            max_w = x1 - x0 - 2 * pad
            for e in show:
                t, title_s = _event_label(e, short=True)
                x = x0 + pad
                if t:
                    d.text((x, ey), t, font=fev_b, fill=BLACK)
                    x += int(text_width(fev_b, t)) + u(6)
                d.text((x, ey), ellipsize(fev, title_s, x0 + pad + max_w - x), font=fev,
                       fill=BLACK if in_month else DARK_GRAY)
                ey += line_h
            if len(show) < len(evs):
                d.text((x0 + pad, ey), f"+{len(evs) - len(show)} more", font=fmore, fill=BLACK)
            hits.append(Hit((x0, y0, x1, y1), "open_day", day))
    _banner(img, d, sc, st)
    return img, hits


# ---------------------------------------------------------------- week
def render_week(sc: Scale, st: UIState, events_by_day: dict[date, list[Event]],
                week_start: int) -> tuple[Image.Image, list[Hit]]:
    u = sc.u
    img, d = new_canvas(sc)
    hits: list[Hit] = []
    start = week_start_of(st.cursor, week_start)
    end = start + timedelta(days=6)
    if start.month == end.month:
        title = f"{start.strftime('%b')} {start.day} – {end.day}, {end.year}"
    else:
        title = f"{start.strftime('%b')} {start.day} – {end.strftime('%b')} {end.day}, {end.year}"
    top = _header(img, d, sc, st, title, hits, toggle=True, title_w=340)
    foot_h = u(56)
    bottom = sc.height - foot_h
    col_w = sc.width / 7
    fdow = font(u(16), True)
    fnum = font(u(36), True)
    ftime = font(u(16), True)
    ftitle = font(u(18))
    fmore = font(u(16), True)
    head_h = u(88)
    for i in range(7):
        day = start + timedelta(days=i)
        x0, x1 = int(i * col_w), int((i + 1) * col_w)
        if i < 6:
            d.line([(x1, top), (x1, bottom)], fill=BLACK, width=1)
        today = day == st.today
        if today:
            d.rectangle((x0, top, x1 - 1, top + head_h), fill=BLACK)
        fg = WHITE if today else BLACK
        dow = DOW[day.weekday()] + (" · TODAY" if today else "")
        d.text((x0 + u(12), top + u(12)), dow, font=fdow, fill=fg)
        d.text((x0 + u(12), top + u(32)), str(day.day), font=fnum, fill=fg)
        if not today:
            d.line([(x0, top + head_h), (x1, top + head_h)], fill=BLACK, width=u(2))
        # Event cards
        y = top + head_h + u(12)
        pad = u(12)
        cw = x1 - x0 - 2 * pad
        evs = events_by_day.get(day, [])
        for k, e in enumerate(evs):
            t = "All day" if e.all_day else format_time(e.start)
            lines = wrap(ftitle, e.title, cw - u(20), 2)
            card_h = u(8) + u(20) + len(lines) * u(22) + u(8) + u(4)
            remaining = len(evs) - k
            if y + card_h > bottom - (u(30) if remaining > 1 else u(8)):
                d.text((x0 + pad, y), f"+{remaining} more", font=fmore, fill=BLACK)
                break
            _box(d, (x0 + pad, y, x1 - pad, y + card_h), sc, radius=10)
            d.text((x0 + pad + u(10), y + u(8)), t, font=ftime, fill=BLACK)
            ty = y + u(8) + u(22)
            for ln in lines:
                d.text((x0 + pad + u(10), ty), ln, font=ftitle, fill=BLACK)
                ty += u(22)
            y += card_h + u(12)
        hits.append(Hit((x0, top, x1, bottom), "open_day", day))
    d.line([(0, bottom), (sc.width, bottom)], fill=BLACK, width=u(2))
    ff = font(u(16))
    d.text((u(24), bottom + foot_h / 2), "Tap a day to open it and write  ·  Swipe left or right for another week",
           font=ff, fill=BLACK, anchor="lm")
    _banner(img, d, sc, st)
    return img, hits


# ---------------------------------------------------------------- day
def day_layout(sc: Scale) -> dict[str, tuple[int, int, int, int]]:
    u = sc.u
    top = u(96)
    left_w = u(340)
    tool_h = u(96)
    return {
        "panel": (0, top, left_w, sc.height),
        "canvas": (left_w + u(2), top + u(2), sc.width, sc.height - tool_h),
        "toolbar": (left_w, sc.height - tool_h, sc.width, sc.height),
    }


def render_day(sc: Scale, st: UIState, events: list[Event], ink: InkPage,
               auto_convert_s: float) -> tuple[Image.Image, list[Hit]]:
    u = sc.u
    img, d = new_canvas(sc)
    hits: list[Hit] = []
    day = st.cursor
    title = f"{DOW_LONG[day.weekday()]}, {day.strftime('%B')} {day.day}"
    back = "Week" if st.back_view == View.WEEK else "Month"
    _header(img, d, sc, st, title, hits, toggle=False, back=back, title_w=440)
    L = day_layout(sc)
    px0, py0, px1, py1 = L["panel"]
    d.line([(px1, py0), (px1, py1)], fill=BLACK, width=u(3))
    fh = font(u(16), True)
    d.text((u(24), py0 + u(24)), "ON THIS DAY", font=fh, fill=BLACK)
    y = py0 + u(24) + u(36)
    ft = font(u(16), True)
    fx = font(u(22))
    fn = font(u(16))
    bottom_room = py1 - u(110)
    if not events:
        d.text((u(24), y), "Nothing yet.", font=fn, fill=DARK_GRAY)
    for k, e in enumerate(events):
        t = "All day" if e.all_day else format_range(e.start, e.end)
        lines = wrap(fx, e.title, px1 - u(48) - u(28), 2)
        h = u(12) + u(22) + len(lines) * u(28) + u(12)
        if y + h > bottom_room:
            d.text((u(24), y), f"+{len(events) - k} more", font=ft, fill=BLACK)
            break
        rect = (u(24), y, px1 - u(24), y + h)
        _box(d, rect, sc, radius=10)
        d.text((rect[0] + u(14), y + u(12)), t, font=ft, fill=BLACK)
        ty = y + u(12) + u(24)
        for ln in lines:
            d.text((rect[0] + u(14), ty), ln, font=fx, fill=BLACK)
            ty += u(28)
        if not e.read_only:
            hits.append(Hit(rect, "edit_event", e.id))
        y += h + u(14)
    for i, ln in enumerate(wrap(fn, "Tap an event to change it.", px1 - u(48), 2)):
        d.text((u(24), py1 - u(80) + i * u(22)), ln, font=fn, fill=DARK_GRAY)

    # Writing canvas with ruled lines
    cx0, cy0, cx1, cy1 = L["canvas"]
    ry = cy0 + u(40) + u(88)
    while ry < cy1 - u(10):
        d.line([(cx0 + u(24), ry), (cx1 - u(24), ry)], fill=LIGHT, width=u(1.2))
        ry += u(88)
    if ink.empty and not ink.writing:
        fh2 = font(u(18))
        d.text((cx0 + u(40), cy0 + u(24)), "Write an event: what, and when. For example “Dentist 3pm”.",
               font=fh2, fill=DARK_GRAY)
        tip = (f"Lift the pen for {auto_convert_s:g} seconds and it converts on its own."
               if auto_convert_s > 0 else "Tap Convert when you're done.")
        d.text((cx0 + u(40), cy0 + u(52)), tip, font=fn, fill=DARK_GRAY)
    for s in ink.strokes:
        draw_stroke(d, s)
    hits.append(Hit(L["canvas"], "canvas"))

    # Toolbar
    tx0, ty0, tx1, ty1 = L["toolbar"]
    d.line([(tx0, ty0), (tx1, ty0)], fill=BLACK, width=u(3))
    by = ty0 + (ty1 - ty0 - u(64)) // 2
    x = tx0 + u(24)
    for label, tool in (("Pen", Tool.PEN), ("Eraser", Tool.ERASER)):
        w = u(120) if tool == Tool.PEN else u(140)
        rect = (x, by, x + w, by + u(64))
        active = st.tool == tool
        _box(d, rect, sc, fill=BLACK if active else WHITE)
        if tool == Tool.PEN:
            pen_icon(d, x + u(14), by + u(18), u(28), WHITE if active else BLACK)
        f = font(u(20), active)
        if tool == Tool.PEN:
            d.text((x + w - u(18), by + u(32)), label, font=f, fill=WHITE if active else BLACK, anchor="rm")
        else:
            d.text((x + w / 2, by + u(32)), label, font=f, fill=WHITE if active else BLACK, anchor="mm")
        hits.append(Hit(rect, "tool", tool))
        x += w + u(12)
    _button(d, sc, (x, by, x + u(100), by + u(64)), "Undo", hits, "undo", size=20)
    x += u(100) + u(12)
    _button(d, sc, (x, by, x + u(100), by + u(64)), "Clear", hits, "clear", size=20)
    cw = u(230)
    _button(d, sc, (tx1 - u(24) - cw, by, tx1 - u(24), by + u(64)), "Convert to text", hits,
            "convert", primary=True)
    _banner(img, d, sc, st)
    return img, hits


# ---------------------------------------------------------------- review
def render_review(sc: Scale, st: UIState, draft: Draft, ink: InkPage) -> tuple[Image.Image, list[Hit]]:
    u = sc.u
    img, d = new_canvas(sc)
    hits: list[Hit] = []
    H = u(96)
    by = (H - u(64)) // 2
    back_label = "Write it again" if draft.editing_id else "Back to writing"
    f = font(u(22))
    w = int(text_width(f, back_label)) + u(64)
    rect = (u(24), by, u(24) + w, by + u(64))
    _box(d, rect, sc)
    chevron(d, rect[0] + u(28), by + u(32), u(24), True, width=u(4))
    d.text((rect[0] + u(48), by + u(32)), back_label, font=f, fill=BLACK, anchor="lm")
    hits.append(Hit(rect, "rewrite"))
    heading = "Change event" if draft.editing_id else "Check your event"
    d.text((sc.width / 2, H / 2), heading, font=font(u(34), True), fill=BLACK, anchor="mm")
    day = draft.day
    d.text((sc.width - u(24), H / 2), f"{DOW_LONG[day.weekday()]}, {day.strftime('%B')} {day.day}",
           font=font(u(16)), fill=BLACK, anchor="rm")
    d.line([(0, H - u(1.5)), (sc.width, H - u(1.5))], fill=BLACK, width=u(3))

    x0 = u(32)
    y = H + u(24)
    fh = font(u(16), True)
    if not ink.empty:
        d.text((x0, y), "WHAT YOU WROTE", font=fh, fill=BLACK)
        y += u(28)
        box_h = u(150)
        rect = (x0, y, sc.width - u(32), y + box_h)
        _box(d, rect, sc)
        pic = ink.render(pad=8)
        scale = min((rect[2] - rect[0] - u(32)) / pic.width, (box_h - u(16)) / pic.height, 1.0)
        pic = pic.resize((max(1, int(pic.width * scale)), max(1, int(pic.height * scale))))
        img.paste(pic, (rect[0] + u(16), rect[1] + (box_h - pic.height) // 2))
        y += box_h + u(24)
    d.text((x0, y), "WHAT IT READ" if not draft.editing_id else "DETAILS", font=fh, fill=BLACK)
    y += u(36)
    label_w = u(120)
    fx = x0 + label_w + u(20)
    flab = font(u(20), True)
    fval = font(u(26), True)
    fchip = font(u(18))
    fsmall = font(u(16))

    # What
    d.text((x0, y + u(30)), "What", font=flab, fill=BLACK, anchor="lm")
    rect = (fx, y, sc.width - u(32), y + u(60))
    _box(d, rect, sc, radius=10)
    d.text((fx + u(18), y + u(30)), ellipsize(fval, draft.title or "(no title)", rect[2] - fx - u(36)),
           font=fval, fill=BLACK, anchor="lm")
    y += u(60) + u(10)
    chips = [a for a in draft.title_alternates if a and a != draft.title][:3]
    if chips:
        d.text((fx, y + u(22)), "Or did you mean:", font=fsmall, fill=BLACK, anchor="lm")
        cx = fx + int(text_width(fsmall, "Or did you mean:")) + u(12)
        for a in chips:
            label = ellipsize(fchip, a, u(320))
            cw = int(text_width(fchip, label)) + u(32)
            r = (cx, y, cx + cw, y + u(44))
            d.rounded_rectangle(r, radius=u(22), outline=BLACK, width=u(2), fill=WHITE)
            d.text((cx + cw / 2, y + u(22)), label, font=fchip, fill=BLACK, anchor="mm")
            hits.append(Hit(r, "pick_title", a))
            cx += cw + u(10)
        y += u(44) + u(10)
    y += u(14)

    # When
    d.text((x0, y + u(30)), "When", font=flab, fill=BLACK, anchor="lm")
    if draft.all_day:
        when = "All day"
    else:
        when = format_range(draft.start, draft.end)
    r = (fx, y, fx + u(330), y + u(60))
    _box(d, r, sc, radius=10)
    d.text((fx + u(18), y + u(30)), when, font=font(u(24), True), fill=BLACK, anchor="lm")
    bx = r[2] + u(14)
    for label, action, arg in (("Earlier", "shift", -30), ("Later", "shift", 30),
                               ("Shorter", "resize", -30), ("Longer", "resize", 30)):
        if draft.all_day and action in ("shift", "resize"):
            continue
        bw = u(104)
        _button(d, sc, (bx, y + u(6), bx + bw, y + u(54)), label, hits, action, arg, size=18)
        bx += bw + u(10)
    ad_label = "Set a time" if draft.all_day else "All day"
    bw = u(130)
    _button(d, sc, (bx, y + u(6), bx + bw, y + u(54)), ad_label, hits, "toggle_all_day", size=18)
    y += u(60) + u(10)
    hint = ("No time was written, so it's an all-day event." if draft.all_day and not draft.editing_id
            else "Earlier and Later move it by 30 minutes; Shorter and Longer change how long it lasts.")
    d.text((fx, y), hint, font=fsmall, fill=BLACK)
    y += u(40)

    # Note
    if draft.notes or draft.uncertain:
        d.text((x0, y + u(30)), "Note", font=flab, fill=BLACK, anchor="lm")
        r = (fx, y, sc.width - u(32), y + u(60))
        _box(d, r, sc, radius=10)
        d.text((fx + u(18), y + u(30)), ellipsize(font(u(22)), draft.notes or "—", r[2] - fx - u(36)),
               font=font(u(22)), fill=BLACK, anchor="lm")
        y += u(70)
    if draft.uncertain:
        word, alts = next(iter(draft.uncertain.items()))
        alts = tuple(a for a in alts if a != word) or alts
        lab = f"Not sure about “{word}”:"
        d.text((fx, y + u(22)), lab, font=fsmall, fill=BLACK, anchor="lm")
        cx = fx + int(text_width(fsmall, lab)) + u(12)
        for a in alts[:2]:
            cw = int(text_width(fchip, a)) + u(32)
            r = (cx, y, cx + cw, y + u(44))
            d.rounded_rectangle(r, radius=u(22), outline=BLACK, width=u(2), fill=WHITE)
            d.text((cx + cw / 2, y + u(22)), a, font=fchip, fill=BLACK, anchor="mm")
            hits.append(Hit(r, "replace_word", (word, a)))
            cx += cw + u(10)

    # Footer
    fy = sc.height - u(96)
    d.line([(0, fy), (sc.width, fy)], fill=BLACK, width=u(3))
    by = fy + (u(96) - u(64)) // 2
    d.text((u(24), fy + u(48)), "Saved events are text only; the handwriting is cleared.",
           font=fsmall, fill=BLACK, anchor="lm")
    save_w = u(200)
    sx = sc.width - u(24) - save_w
    _button(d, sc, (sx, by, sx + save_w, by + u(64)), "Save event", hits, "save", primary=True)
    other = "Delete event" if draft.editing_id else "Discard"
    ow = u(190)
    _button(d, sc, (sx - u(12) - ow, by, sx - u(12), by + u(64)), other, hits,
            "delete" if draft.editing_id else "discard", size=20)
    _banner(img, d, sc, st)
    return img, hits


def group_by_day(events: list[Event], days: list[date], tz: tzinfo) -> dict[date, list[Event]]:
    out: dict[date, list[Event]] = {dd: [] for dd in days}
    for e in events:
        for dd in days:
            s = datetime(dd.year, dd.month, dd.day, tzinfo=tz)
            if e.start < s + timedelta(days=1) and e.end > s:
                out[dd].append(e)
    return out
