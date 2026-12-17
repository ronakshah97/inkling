import pytest

from inkling.input.calibration import ED103TC2_MM, HUION_INSPIROY_2L_MM, Calibration
from inkling.input.events import PenPhase


def test_calibration_fit_exact_and_noisy(tmp_path):
    true = Calibration(0.05, 0.001, -100, -0.002, 0.06, -80)
    tab = [(3000, 2500), (45000, 2600), (44800, 30000), (3100, 29800), (24000, 16000)]
    scr = [true.map(*p) for p in tab]
    fit = Calibration.fit(tab, scr)
    for p, s in zip(tab, scr):
        x, y = fit.map(*p)
        assert abs(x - s[0]) < 1e-6 and abs(y - s[1]) < 1e-6
    noisy = [(x + (1 if i % 2 else -1), y) for i, (x, y) in enumerate(scr)]
    fit2 = Calibration.fit(tab, noisy)
    assert all(abs(fit2.map(*p)[0] - s[0]) < 2 for p, s in zip(tab, scr))
    fit.save(tmp_path / "c.json")
    assert Calibration.load(tmp_path / "c.json") == fit
    with pytest.raises(ValueError):
        Calibration.fit([(0, 0), (1, 1), (2, 2)], [(0, 0), (1, 1), (2, 2)])


def test_centered_guess_maps_panel_corners():
    tmax = (53340, 33340)  # 5 units per 0.01 mm, illustrative
    cal = Calibration.centered(tmax, HUION_INSPIROY_2L_MM, ED103TC2_MM, (1872, 1404))
    ux = tmax[0] / HUION_INSPIROY_2L_MM[0]
    uy = tmax[1] / HUION_INSPIROY_2L_MM[1]
    left = (HUION_INSPIROY_2L_MM[0] - ED103TC2_MM[0]) / 2 * ux
    top = (HUION_INSPIROY_2L_MM[1] - ED103TC2_MM[1]) / 2 * uy
    x, y = cal.map(left, top)
    assert abs(x) < 1e-6 and abs(y) < 1e-6
    x, y = cal.map(left + ED103TC2_MM[0] * ux, top + ED103TC2_MM[1] * uy)
    assert abs(x - 1872) < 1e-6 and abs(y - 1404) < 1e-6


def test_pen_decoder_down_move_up_and_eraser():
    ecodes = pytest.importorskip("evdev").ecodes
    from inkling.input.evdev_pen import PenDecoder

    dec = PenDecoder(Calibration(0.1, 0, 0, 0, 0.1, 0), max_pressure=8191)
    E = ecodes
    out = []

    def report(x, y, p):
        out.extend(dec.feed(E.EV_ABS, E.ABS_X, x, 0))
        out.extend(dec.feed(E.EV_ABS, E.ABS_Y, y, 0))
        out.extend(dec.feed(E.EV_ABS, E.ABS_PRESSURE, p, 0))
        out.extend(dec.feed(E.EV_SYN, E.SYN_REPORT, 0, 0))

    out.extend(dec.feed(E.EV_KEY, E.BTN_TOOL_PEN, 1, 0))
    report(1000, 2000, 0)          # hovering
    report(1000, 2000, 4000)       # touches
    report(1100, 2050, 5000)       # moves
    report(1200, 2100, 0)          # lifts
    out.extend(dec.feed(E.EV_KEY, E.BTN_TOOL_PEN, 0, 0))
    phases = [e.phase for e in out]
    assert phases == [PenPhase.HOVER, PenPhase.DOWN, PenPhase.MOVE, PenPhase.UP, PenPhase.AWAY]
    assert out[1].x == pytest.approx(100) and out[1].y == pytest.approx(200)
    assert out[2].pressure == pytest.approx(5000 / 8191)
    out.clear()
    out.extend(dec.feed(E.EV_KEY, E.BTN_TOOL_RUBBER, 1, 0))
    report(1000, 1000, 3000)
    assert out[-1].phase == PenPhase.DOWN and out[-1].eraser
    # pen leaves proximity while touching: we still get an UP
    out.extend(dec.feed(E.EV_KEY, E.BTN_TOOL_RUBBER, 0, 0))
    assert [e.phase for e in out[-2:]] == [PenPhase.UP, PenPhase.AWAY]


def test_pygame_simulator_headless_shows_and_polls():
    pygame = pytest.importorskip("pygame")
    from PIL import Image

    from inkling.display.base import Mode, Update
    from inkling.display.sim import PygameDisplay

    d = PygameDisplay(1872, 1404, scale=0.5)
    try:
        img = Image.new("L", (1872, 1404), 0)
        d.show(img, [Update((0, 0, 1872, 1404), Mode.FULL)])
        assert d.screen.get_at((10, 10))[:3] == (0, 0, 0)
        d.draw_pen(Image.new("L", (10, 10), 255), (100, 100, 110, 110))
        assert d.screen.get_at((52, 52))[:3] == (255, 255, 255)
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(100, 100)))
        pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=(150, 100), rel=(50, 0), buttons=(1, 0, 0)))
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(150, 100)))
        evs = d.poll()
        assert [e.phase for e in evs] == [PenPhase.DOWN, PenPhase.MOVE, PenPhase.UP]
        assert evs[0].x == pytest.approx(200) and evs[2].x == pytest.approx(300)
    finally:
        d.close()


def test_cli_screens(tmp_path):
    from inkling.__main__ import main

    assert main(["screens", str(tmp_path)]) == 0
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names[0] == "1-month.png" and len(names) == 6


def test_cli_init_writes_config(tmp_path, monkeypatch):
    import inkling.__main__ as m

    monkeypatch.setattr(m, "CONFIG_DIR", tmp_path)
    assert m.main(["init"]) == 0
    from inkling.config import Settings

    s = Settings.load(tmp_path / "config.toml")
    assert s.week_start_index == 6 and s.auto_convert_seconds == 1.5


def test_full_app_in_simulator_window_with_mouse(tmp_path):
    """Drive the real run loop through the pygame window with mouse events."""
    pygame = pytest.importorskip("pygame")
    from datetime import date

    from inkling.app import App
    from inkling.config import Settings
    from inkling.display.sim import PygameDisplay
    from inkling.recognize.fake import ScriptedRecognizer
    from inkling.store import EventStore
    from inkling.ui.state import View

    s = Settings(auto_convert_seconds=0)
    disp = PygameDisplay(s.width, s.height, scale=0.5)
    store = EventStore()
    app = App(s, store, disp, ScriptedRecognizer(["Dentist 3pm"]), today=lambda: date(2026, 12, 11))
    sc = 0.5
    steps = []

    def click(action, arg=None):
        def go():
            h = next(h for h in app.hits if h.action == action and (arg is None or h.arg == arg))
            x, y = (h.rect[0] + h.rect[2]) / 2 * sc, (h.rect[1] + h.rect[3]) / 2 * sc
            pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(x, y)))
            pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(x, y)))
        return go

    def scribble():
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(400, 200)))
        for i in range(10):
            pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=(400 + 20 * i, 200 + (i % 2) * 15),
                                                 rel=(20, 0), buttons=(1, 0, 0)))
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(600, 200)))

    steps = [click("open_day", date(2026, 12, 17)), scribble, click("convert"),
             lambda: None, click("save"), lambda: pygame.event.post(pygame.event.Event(pygame.QUIT))]

    def poll():
        if steps and not app.state.busy:
            steps.pop(0)()
        return disp.poll()

    try:
        app.run([poll], fps=1000)
    finally:
        disp.close()
    assert app.state.view == View.MONTH
    assert [e.title for e in store.all()] == ["Dentist"]
