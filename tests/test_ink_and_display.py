from PIL import Image, ImageDraw

from inkling.display.base import Mode, quantize16
from inkling.display.png import PngDisplay
from inkling.display.refresh import RefreshPlanner
from inkling.ink import InkPage, Point


def line(page, x0, y, x1, t=0.0, n=10, dy=0):
    page.pen_down(Point(x0, y, 0.5, t))
    for i in range(1, n + 1):
        page.pen_move(Point(x0 + (x1 - x0) * i / n, y + dy * i / n, 0.5, t + i * 0.01))
    page.pen_up(None)


def test_lines_grouping_two_rows_with_dot():
    p = InkPage()
    line(p, 100, 100, 300, dy=-30)   # row 1 word
    line(p, 320, 95, 420, dy=-25)    # row 1 word 2
    p.pen_down(Point(200, 60, 0.5, 1))  # an i-dot above row 1
    p.pen_up(None)
    line(p, 100, 260, 400, dy=-30)   # row 2
    rows = p.lines()
    assert len(rows) == 2
    assert len(rows[0]) == 3 and len(rows[1]) == 1
    # left-to-right inside a row
    assert rows[0][0].bbox()[0] <= rows[0][1].bbox()[0]


def test_undo_erase_clear_wipe():
    p = InkPage()
    line(p, 0, 0, 100)
    line(p, 0, 200, 100)
    assert p.erase_at(50, 200, 10) == 1
    assert len(p.strokes) == 1
    assert p.undo() and len(p.strokes) == 2
    p.clear()
    assert p.empty and p.undo() and len(p.strokes) == 2
    p.wipe()
    assert p.empty and not p.undo()


def test_render_crops_and_scales():
    p = InkPage()
    line(p, 500, 500, 700, dy=-40)
    img = p.render(pad=10)
    assert img.width < 260 and img.height < 80
    assert img.getextrema()[0] == 0  # has black ink
    big = p.render(pad=10, target_height=200)
    assert big.height == 200


def test_quantize16_levels():
    img = Image.linear_gradient("L")
    q = quantize16(img)
    assert set(q.tobytes()) <= {i * 17 for i in range(16)}


def test_refresh_planner_partial_then_full():
    rp = RefreshPlanner(400, 300, tile=20, full_every=3)
    a = Image.new("L", (400, 300), 255)
    f, ups = rp.plan(a)
    assert ups[0].mode == Mode.FULL  # first frame
    b = a.copy()
    ImageDraw.Draw(b).rectangle((10, 10, 30, 30), fill=0)
    _, ups = rp.plan(b)
    assert len(ups) == 1 and ups[0].mode == Mode.QUALITY
    x0, y0, x1, y1 = ups[0].rect
    assert x0 <= 10 and y0 <= 10 and x1 >= 30 and y1 >= 30 and (x1 - x0) < 100
    _, ups = rp.plan(b)
    assert ups == []  # nothing changed
    c = b.copy()
    ImageDraw.Draw(c).rectangle((300, 200, 320, 220), fill=0)
    _, ups = rp.plan(c)
    assert ups[0].mode == Mode.QUALITY  # second partial
    e = c.copy()
    ImageDraw.Draw(e).rectangle((100, 200, 120, 220), fill=0)
    _, ups = rp.plan(e)
    assert ups[0].mode == Mode.FULL  # third change becomes a full refresh


def test_refresh_planner_merges_many_rects():
    rp = RefreshPlanner(1000, 1000, tile=10, max_rects=4)
    a = Image.new("L", (1000, 1000), 255)
    rp.plan(a)
    b = a.copy()
    d = ImageDraw.Draw(b)
    for i in range(10):
        d.point((i * 97 + 5, i * 89 + 5), fill=0)
    _, ups = rp.plan(b, Mode.FAST)
    assert 1 <= len(ups) <= 4


def test_png_display_applies_only_updated_rects():
    d = PngDisplay(100, 100)
    new = Image.new("L", (100, 100), 0)
    from inkling.display.base import Update

    d.show(new, [Update((0, 0, 50, 100), Mode.QUALITY)])
    assert d.frame.getpixel((10, 10)) == 0 and d.frame.getpixel((90, 10)) == 255
