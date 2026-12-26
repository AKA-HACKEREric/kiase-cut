"""KiaseDesign's canvas stays sharp however far it is zoomed in (as Lunacy's): past ui/canvas.WHOLE_PX only the part of
the artboard the screen shows is drawn, at the screen's own px (render.Renderer.sharp: shapes, SVG pictures and boolean
groups from their vectors), and laid on the screen pixel for pixel; a triangle's, a rectangle's and a text's edges are a
1-device-px step at 2500 %; 像素格線 (檢視 menu, on) draws a line along every artboard px from 500 % on; KiaseCut's own
frame sources (not sharp) and Preview are as they were."""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from kiasedesign.app import make_app  # noqa: E402

APP = make_app([])

from kiasecut import library, project, render  # noqa: E402
from kiasecut.ui import canvas  # noqa: E402
from kiasecut.ui.preview import Preview  # noqa: E402
from kiasedesign import document, shots  # noqa: E402
from kiasedesign.window import DesignWindow  # noqa: E402

BG = QColor("#f4f1ea")             # (the demo document's Background)
TRI = QColor("#7a7aff")            # (a shape add_shape makes)


def far(a, b):
    return max(abs(a.red() - b.red()), abs(a.green() - b.green()), abs(a.blue() - b.blue()))


def steps(img, x0, y0, dx, dy, n, a, b):
    """Along n pixels of img from (x0, y0) in steps (dx, dy): how many are neither colour a nor b (an edge's blur), and
    whether both are met."""
    mid, seen_a, seen_b = 0, False, False
    for i in range(n):
        c = img.pixelColor(x0 + i * dx, y0 + i * dy)
        if far(c, a) <= 12:
            seen_a = True
        elif far(c, b) <= 12:
            seen_b = True
        else:
            mid += 1
    return mid, seen_a and seen_b


class SharpZoomTests(unittest.TestCase):
    def setUp(self):
        self.w = DesignWindow(*document.demo())
        self.w.resize(1200, 800)
        self.w.show()
        shots.settle(10)
        self.w.fit_all()
        shots.settle()
        self.addCleanup(self.close)

    def close(self):
        self.w.shutdown()
        self.w.close()
        self.w.deleteLater()
        shots.settle()

    def zoom_on(self, cx, cy, percent):
        pv = self.w.preview
        pv.set_zoom_percent(percent)
        pv.centre_on(cx, cy, QPointF(pv.width() / 2, pv.height() / 2))
        QTest.qWait(canvas.SETTLE_MS + 60)
        shots.settle()
        return pv

    def test_at_2500_percent_only_the_screen_is_drawn_at_device_px_and_a_triangle_edge_is_one_px(self):
        w = self.w
        w.set_pixel_grid(False)
        w.add_shape("shape.triangle", QRectF(500, 300, 200, 200))
        w.session.select([])                                   # (no selection box over the edges)
        shots.settle()
        tri = next(c for c in project.walk_clips(w.session.level()["tracks"]) if (c.get("asset") or {}).get("w") == 200)
        self.assertIsNotNone(tri)
        pv = self.zoom_on(600, 499.5, 2500)                    # (the middle of its bottom edge)
        img = pv.img
        dpr = pv.devicePixelRatioF()
        self.assertTrue(img.text("screen"), "a part drawn for the screen")
        x0, y0, x1, y1 = (float(v) for v in img.text("rect").strip("()").split(","))
        self.assertLess(x1 - x0, 0.1, "only what the screen shows of the artboard, not all of it")
        pad = canvas.PART_PAD
        self.assertLessEqual(img.width(), pv.width() * dpr + 2 * pad + 1)
        self.assertGreaterEqual(img.width(), pv.width() * dpr)
        r = pv.canvas_rect()
        self.assertAlmostEqual(r.width() * dpr * (x1 - x0), img.width(), delta=0.5, msg="the screen's own px")
        # down a column through the bottom edge: triangle, then the background, one blended px between at most
        col = img.width() // 2
        mid, both = steps(img, col, 0, 0, 1, img.height(), TRI, BG)
        self.assertTrue(both)
        self.assertLessEqual(mid, 1, "a 1-device-px edge")
        # what the screen shows: the same step (laid on it pixel for pixel, not scaled)
        shot = pv.grab().toImage()
        mid, both = steps(shot, shot.width() // 2, 40, 0, 1, shot.height() - 80, TRI, BG)
        self.assertTrue(both)
        self.assertLessEqual(mid, 1)

    def test_the_slanted_edge_of_a_triangle_and_a_rectangle_edge_are_sharp(self):
        w = self.w
        w.set_pixel_grid(False)
        w.add_shape("shape.triangle", QRectF(500, 300, 200, 200))
        w.session.select([])                                   # (no selection box over the edges)
        shots.settle()
        pv = self.zoom_on(550, 400, 2500)                      # (on its left side, half way up)
        img = pv.img
        mid, both = steps(img, 0, img.height() // 2, 1, 0, img.width(), BG, TRI)
        self.assertTrue(both)
        self.assertLessEqual(mid, 2, "a slanted edge: about one px of blend across it")
        rect = next(c for c in project.walk_clips(w.session.level()["tracks"]) if c.get("name") == "Rectangle")
        lvl = w.session.level()
        W, H = lvl["width"], lvl["height"]
        cx = W / 2 + rect["transform"]["x"] * W / 2 - rect["asset"]["w"] / 2        # (its left edge)
        cy = H / 2 - rect["transform"]["y"] * H / 2
        pv = self.zoom_on(cx, cy, 2500)
        img = pv.img
        mid, both = steps(img, 0, img.height() // 2, 1, 0, img.width(), BG, QColor("#3d7bd9"))
        self.assertTrue(both)
        self.assertLessEqual(mid, 1)

    def test_text_is_sharp_at_2500_percent(self):
        w = self.w
        w.set_pixel_grid(False)
        w.add_text((1100, 150))
        w.session.select([])
        shots.settle()
        pv = self.zoom_on(1100, 150, 2500)
        img = pv.img
        self.assertTrue(img.text("screen"))
        best = None
        for y in range(0, img.height(), 7):                   # (rows through the letters: the fewest blended px per edge)
            run = [img.pixelColor(x, y) for x in range(img.width())]
            dark = [far(c, QColor(26, 26, 31)) <= 40 for c in run]
            light = [far(c, BG) <= 12 for c in run]
            if any(dark) and any(light):
                mid = sum(1 for d, l in zip(dark, light) if not d and not l)
                edges = sum(1 for i in range(1, len(run)) if dark[i] != dark[i - 1]) or 1
                best = min(best or 99, mid / edges)
        self.assertIsNotNone(best, "the letters are on the screen")
        self.assertLessEqual(best, 3, "a letter's edge: a few px of blend, not a smear")

    def test_a_picture_past_its_own_size_shows_square_pixels(self):
        w = self.w
        w.set_pixel_grid(False)
        img = QImage(8, 8, QImage.Format_ARGB32)
        for y in range(8):
            for x in range(8):
                img.setPixelColor(x, y, QColor("#ff0000") if (x + y) % 2 else QColor("#0000ff"))
        path = os.path.join(tempfile.mkdtemp(), "checker.png")
        img.save(path)
        it = {"kind": "image", "name": "checker", "path": path, "width": 8, "height": 8}
        c = w.session.apply("picture", lambda lvl: library.place_item(lvl, it, None, 0))
        w.session.select([])
        shots.settle()
        lvl = w.session.level()
        bw, bh = project.picture_size(c, lvl["width"], lvl["height"])
        cell = bw / 8                                           # (canvas px of one of its pixels)
        for percent in (40, 500):                               # (the whole artboard drawn; a part of it)
            pv = self.zoom_on(lvl["width"] / 2, lvl["height"] / 2 + cell / 2, percent)     # (where two of its px meet)
            self.assertEqual(bool(pv.img.text("rect")), percent == 500)
            self.check_squares(pv.img, cell * percent / 100)

    def check_squares(self, shot, px):
        y = shot.height() // 2
        red, blue = QColor("#ff0000"), QColor("#0000ff")
        row = [shot.pixelColor(x, y) for x in range(shot.width())]
        ends = [i for i, col in enumerate(row) if far(col, red) <= 12 or far(col, blue) <= 12]
        row = row[ends[0]:ends[-1] + 1]                         # (the picture's part of the row)
        mid = sum(1 for col in row if far(col, red) > 12 and far(col, blue) > 12)
        changes = sum(1 for i in range(1, len(row)) if (far(row[i], red) <= 12) != (far(row[i - 1], red) <= 12))
        self.assertGreater(changes, 1, "more than one of its pixels on the screen")
        self.assertLessEqual(mid, 2 * changes, "square pixels: a px or two blended where two meet, not a ramp {px:.0f} px wide".format(px=px))

    def test_a_burst_of_wheel_notches_only_moves_the_picture_and_it_is_drawn_once_after(self):
        from kiasecut.ui import inertia
        pv = self.zoom_on(640, 420, 278)                       # (the user's: 範例設計 at 278 %)
        src = self.w.canvas.source
        renders = []
        real = src.renderer.render
        src.renderer.render = lambda *a, **k: renders.append(1) or real(*a, **k)
        self.addCleanup(lambda: setattr(src.renderer, "render", real))
        was = dict(inertia.state)
        self.addCleanup(lambda: inertia.state.update(was))
        for glide in (0, 100, 400):                            # (平滑縮放 / 慣性 off, on, at its most)
            inertia.state.update({"separate": False, "all": glide})
            for ctrl in (True, False):
                renders.clear()
                worst = 0.0
                # (the notches come sooner than the view counts as at rest, however slow this computer is: on the CI two were once more
                # than AIM_MS apart, and a picture was rightly drawn in between)
                src.aim.setInterval(60_000)
                src.settle.setInterval(60_000)
                for i in range(10):
                    at = QPointF(pv.width() / 2, pv.height() / 2)
                    e = QWheelEvent(at, pv.mapToGlobal(at), QPoint(), QPoint(0, 120 if i < 5 else -120), Qt.NoButton,
                                    Qt.ControlModifier if ctrl else Qt.NoModifier, Qt.NoScrollPhase, False)
                    t0 = time.perf_counter()
                    QApplication.sendEvent(pv, e)
                    QApplication.processEvents()
                    worst = max(worst, time.perf_counter() - t0)
                    QTest.qWait(30)                            # (a quick spin of the wheel: under SETTLE_MS apart)
                if ctrl:                                       # (a zoom; a pan draws the part again once it has slid out of
                    self.assertEqual(renders, [], "nothing drawn while the wheel turns (glide {g})".format(g=glide))    # sight)
                src.aim.setInterval(canvas.AIM_MS)             # (one that is waiting begins again: at rest from now on)
                src.settle.setInterval(canvas.SETTLE_MS)
                self.assertLess(worst, 0.05, "a notch: the picture moved and scaled, no more")
                frames = 0
                while getattr(pv, "_zoom_glide", None) is not None and pv._zoom_glide.timer.isActive():
                    QTest.qWait(8)                             # (the glide's frames: each one moves and scales the picture)
                    frames += 1
                    self.assertLessEqual(len(renders), 2, "while the zoom glides: only the picture of where it will rest")
                    self.assertLess(frames, 1000)
                QTest.qWait(canvas.SETTLE_MS + 300)
                shots.settle()
                if ctrl:
                    self.assertLessEqual(len(renders), 4, "once it rests: the part (and the whole, smaller, under it)")

    def test_a_pan_draws_the_part_again_once_it_has_slid_out_of_sight(self):
        pv = self.zoom_on(640, 420, 1200)
        src = self.w.canvas.source
        self.assertTrue(pv.img.text("rect"))
        self.assertGreater(src._in_sight(), 0.99)
        src.draw_s = 0.001                                     # (a picture is quick to draw here)
        first = src.drawn_part
        pv.pan += QPointF(-8, -5)                               # (a little: the part drawn still covers the view)
        pv.view_changed()
        QApplication.processEvents()
        self.assertEqual(src.drawn_part, first)
        seen = []
        for _ in range(12):                                     # (on and on, quicker than SETTLE_MS: never at rest)
            pv.pan += QPointF(-90, -60)
            pv.view_changed()
            QApplication.processEvents()
            QTest.qWait(canvas.MOVE_MS + 5)
            src.draw_s = 0.001                                  # (however long this computer took just now)
            seen.append(src.drawn_part)
        self.assertNotEqual(src.drawn_part, first)
        self.assertGreater(len(set(seen)), 2, "the part is drawn again and again while the view moves")
        src.draw_s = 1.0                                        # (a picture slow to draw: only once the view rests)
        src.drawn_at = time.monotonic()
        was = src.drawn_part
        for _ in range(4):
            pv.pan += QPointF(-90, -60)
            pv.view_changed()
            QApplication.processEvents()
            QTest.qWait(20)
        self.assertEqual(src.drawn_part, was)
        QTest.qWait(canvas.SETTLE_MS + 100)
        shots.settle()
        self.assertGreater(src._in_sight(), 0.99)

    def wheel(self, pv, notches):
        at = QPointF(pv.width() / 2 + 40, pv.height() / 2 - 25)
        for _ in range(abs(notches)):
            e = QWheelEvent(at, pv.mapToGlobal(at), QPoint(), QPoint(0, 120 if notches > 0 else -120), Qt.NoButton,
                            Qt.ControlModifier, Qt.NoScrollPhase, False)
            QApplication.sendEvent(pv, e)

    def test_a_gliding_zoom_says_where_it_will_rest(self):
        from kiasecut.ui import inertia
        pv = self.zoom_on(640, 420, 300)
        was = dict(inertia.state)
        self.addCleanup(lambda: inertia.state.update(was))
        inertia.state.update({"separate": False, "all": 200})
        self.assertIsNone(pv.view_target())
        self.wheel(pv, 3)
        target = pv.view_target()
        self.assertIsNotNone(target)
        with pv.at_target() as gliding:
            self.assertTrue(gliding)
            self.assertAlmostEqual(pv.zoom, target[0])
        self.assertNotAlmostEqual(pv.zoom, target[0], places=3)             # (as it was, outside)
        end = time.monotonic() + 5
        while pv._zoom_glide.timer.isActive() and time.monotonic() < end:
            QTest.qWait(8)
        self.assertIsNone(pv.view_target())
        self.assertAlmostEqual(pv.zoom / target[0], 1.0, places=4)
        self.assertLess(abs(pv.pan.x() - target[1].x()) + abs(pv.pan.y() - target[1].y()), 1.0)
        inertia.state.update({"separate": False, "all": 0})                 # (no glide: nowhere it is on its way to)
        self.wheel(pv, 2)
        self.assertIsNone(pv.view_target())

    def test_the_picture_of_where_a_glide_rests_is_drawn_while_it_glides(self):
        from kiasecut.ui import inertia
        pv = self.zoom_on(640, 420, 600)
        src = self.w.canvas.source
        was = dict(inertia.state)
        self.addCleanup(lambda: inertia.state.update(was))
        inertia.state.update({"separate": False, "all": 400})               # (a long glide: 1.5 s and more)
        first = src.drawn_part
        self.wheel(pv, 2)
        with pv.at_target():
            want = src.part()[0]
        end = time.monotonic() + 1.0
        while src.drawn_part == first and time.monotonic() < end:
            QTest.qWait(5)
        self.assertTrue(pv._zoom_glide.timer.isActive(), "still gliding")
        self.assertNotEqual(src.drawn_part, first)
        for a, b in zip(src.drawn_part, want):
            self.assertAlmostEqual(a, b, places=2)                           # (the part the view will show where it rests)
        end = time.monotonic() + 6
        while pv._zoom_glide.timer.isActive() and time.monotonic() < end:
            QTest.qWait(8)
        QTest.qWait(canvas.SETTLE_MS + 80)
        shots.settle()
        for a, b in zip(src.drawn_part, src.part()[0]):
            self.assertAlmostEqual(a, b, places=3)                           # (and at rest: exactly what is shown)

    def test_zoomed_out_the_whole_artboard_with_its_margin_is_drawn_as_before(self):
        pv = self.w.preview
        self.assertFalse(pv.img.text("rect"))
        self.assertEqual(float(pv.img.text("margin")), 0.25)
        self.assertIsNone(pv.backdrop)
        self.zoom_on(640, 420, 2500)
        self.assertTrue(pv.img.text("rect"))
        QTest.qWait(canvas.BACK_MS + 100)
        shots.settle()
        self.assertIsNotNone(pv.backdrop, "the whole, smaller, under the part (a pan or a zoom out uncovers it)")
        self.w.fit_all()
        QTest.qWait(canvas.SETTLE_MS + 60)
        shots.settle()
        self.assertFalse(pv.img.text("rect"))
        self.assertIsNone(pv.backdrop)

    def test_the_pixel_grid_shows_from_500_percent_and_the_view_menu_turns_it_off(self):
        w = self.w
        view = next(a.menu() for a in w.topbar.menus.actions() if a.text() == "檢視")
        act = next(a for a in view.actions() if a.text() == "像素格線")
        self.assertTrue(act.isCheckable() and act.isChecked(), "on by default")
        pv = self.zoom_on(1050, 150, 300)
        self.assertEqual(pv.pixel_grid, 500.0)

        def lines(shot):                                       # (grey lines across the plain background)
            row = [shot.pixelColor(x, shot.height() // 2) for x in range(shot.width() // 4, shot.width() * 3 // 4)]
            return sum(1 for c in row if far(c, BG) > 6)
        self.assertEqual(lines(pv.grab().toImage()), 0)
        pv = self.zoom_on(1050, 150, 2500)                     # (on the background: nothing but it there)
        self.assertGreater(lines(pv.grab().toImage()), 8)
        act.trigger()
        shots.settle()
        self.assertFalse(act.isChecked())
        self.assertEqual(pv.pixel_grid, 0.0)
        self.assertEqual(lines(pv.grab().toImage()), 0)


class KiaseCutUnchangedTests(unittest.TestCase):
    def view(self):
        w = DesignWindow(*document.demo())
        self.addCleanup(lambda: (w.shutdown(), w.close(), w.deleteLater()))
        return w.session.shown_view

    def test_a_source_that_is_not_sharp_draws_the_whole_canvas_capped_whatever_the_zoom(self):
        src = canvas.StaticFrameSource(self.view())
        self.assertFalse(src.sharp)
        pv = Preview(interactive=True)
        pv.resize(800, 600)
        src.attach(pv)
        src._render_width(32000)
        src.draw()
        self.assertFalse(pv.img.text("rect"))
        self.assertFalse(pv.img.text("screen"))
        self.assertEqual(pv.img.width(), round(4096 * 1.5))
        self.assertIsNone(pv.backdrop)
        self.assertEqual(pv.pixel_grid, 0.0)

    def test_the_renderer_draws_as_before_unless_sharp(self):
        r = render.Renderer()
        self.assertFalse(r.sharp)
        v = self.view()()
        a = r.render(v, 0, 640, 420, alpha=True)
        r.sharp = True                                          # (sharp, the whole drawn at a size its rasters hold: the same picture)
        b = r.render(v, 0, 640, 420, alpha=True)
        r.sharp = False
        c = r.render(v, 0, 640, 420, alpha=True)
        self.assertEqual(a, c)
        diff = sum(1 for y in range(0, 420, 3) for x in range(0, 640, 3) if far(a.pixelColor(x, y), b.pixelColor(x, y)) > 40)
        self.assertLess(diff, 60, "drawn from vectors at the same size: the same picture but for edge px")

    def test_a_part_in_kiasecut_s_preview_is_scaled_into_place_as_before(self):
        pv = Preview(interactive=True)
        pv.resize(400, 300)
        img = QImage(100, 50, QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor("#00ff00"))
        img.setText("rect", repr((0.25, 0.25, 0.75, 0.5)))
        pv.show_image(img)
        self.assertEqual(pv.frame_rect, (0.25, 0.25, 0.75, 0.5))
        shot = pv.grab().toImage()
        r = pv.canvas_rect()
        c = shot.pixelColor(int(r.x() + r.width() * 0.5), int(r.y() + r.height() * 0.375))
        self.assertGreater(c.green(), 200)


class PixelGridPictureTests(unittest.TestCase):
    def test_the_grid_picture_is_what_drawing_its_lines_gave(self):
        import math
        from PySide6.QtCore import QLineF
        from PySide6.QtGui import QPainter, QPen
        pv = Preview(interactive=True)
        self.addCleanup(pv.deleteLater)
        pv.resize(300, 200)
        pv.W, pv.H = 64, 48
        pv.pixel_grid = 0.001
        for r in (QRectF(-13.3, 7.6, 64 * 6.37, 48 * 6.37), QRectF(20.5, -40.25, 64 * 11.0, 48 * 11.0)):
            got = QImage(300, 200, QImage.Format_ARGB32_Premultiplied)
            got.fill(Qt.white)
            p = QPainter(got)
            pv._paint_pixel_grid(p, r)
            p.end()
            want = QImage(300, 200, QImage.Format_ARGB32_Premultiplied)   # (as it was drawn before: line by line)
            want.fill(Qt.white)
            p = QPainter(want)
            p.setRenderHint(QPainter.Antialiasing, False)
            p.setPen(QPen(QColor(128, 128, 128, 64), 0))
            s = r.width() / 64
            p.drawLines([QLineF(round(r.x() + i * s), 0, round(r.x() + i * s), 200)
                         for i in range(math.floor(-r.x() / s), math.ceil((300 - r.x()) / s) + 1)])
            s = r.height() / 48
            p.drawLines([QLineF(0, round(r.y() + i * s), 300, round(r.y() + i * s))
                         for i in range(math.floor(-r.y() / s), math.ceil((200 - r.y()) / s) + 1)])
            p.end()
            a, b = render.image_to_array(got).astype(int), render.image_to_array(want).astype(int)
            self.assertLessEqual(abs(a - b).max(), 1)
            self.assertGreater((a != 255).sum(), 1000)

    def test_a_pan_moves_the_grid_picture_and_does_not_make_it_again(self):
        from PySide6.QtGui import QPainter
        pv = Preview(interactive=True)
        self.addCleanup(pv.deleteLater)
        pv.resize(300, 200)
        pv.W, pv.H = 64, 48
        pv.pixel_grid = 0.001
        made = []
        real = Preview._grid_picture.__func__
        pv._grid_picture = lambda *a: made.append(1) or real(Preview, *a)

        def shot(r, own=None):
            got = QImage(300, 200, QImage.Format_ARGB32_Premultiplied)
            got.fill(Qt.white)
            p = QPainter(got)
            (own or pv)._paint_pixel_grid(p, r)
            p.end()
            return render.image_to_array(got).astype(int)

        def fresh(r):                                           # (one that has no picture yet: made for r)
            other = Preview(interactive=True)
            self.addCleanup(other.deleteLater)
            other.resize(300, 200)
            other.W, other.H, other.pixel_grid = 64, 48, 0.001
            return shot(r, other)
        for k in (11.0, 6.37):                                  # (a canvas px a whole number of device px, and not)
            r = QRectF(-13.0, 7.0, 64 * k, 48 * k)
            shot(r)
            del made[:]
            for dx, dy in ((5, -3), (40, 22), (-100, 60), (200, -150)):    # (whole px: within GRID_PAD)
                moved = r.translated(dx, dy)
                self.assertEqual(abs(shot(moved) - fresh(moved)).max(), 0, (k, dx, dy))
            self.assertEqual(made, [], k)
            far = r.translated(900.0, 700.0)
            self.assertEqual(abs(shot(far) - fresh(far)).max(), 0, k)
            self.assertEqual(len(made), 0 if k == 11.0 else 1)             # (whole px apart: the lines come round, never again)
            shot(r)                                                         # (back where it was)
            del made[:]
            part = r.translated(0.3, 0.4)                                   # (by a part of a px: moved while the view moves,
            shot(part)                                                      #  made again once it is painted there twice)
            self.assertEqual(made, [])
            self.assertEqual(abs(shot(part) - fresh(part)).max(), 0)
            self.assertEqual(len(made), 0 if k == 11.0 else 1)


if __name__ == "__main__":
    unittest.main()
