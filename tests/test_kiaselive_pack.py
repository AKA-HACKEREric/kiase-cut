"""A KiaseLive scene as a file (kiaselive/pack.py): it looks the same in another project, with everything it uses."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PIL import ImageFont  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from kiasecut import edit, fx, project  # noqa: E402
from kiaselive import pack, scenes, show  # noqa: E402
from test_compound_mask import HAVE_GL  # noqa: E402
from test_edit import clip  # noqa: E402

APP = QApplication.instance() or QApplication([])
STILL = 16667


def a_font():
    """A font file of this computer, whichever."""
    from kiasecut import fonts
    for f in sorted(fonts.font_files(), key=os.path.getsize):
        try:
            if f.lower().endswith(".ttf") and ImageFont.truetype(f, 20).getlength("AB") > 5 and "symbol" not in f.lower():
                return f
        except OSError:
            pass
    raise unittest.SkipTest("no font")


class PackCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.a, self.b = (os.path.join(self.dir, n, n + ".kiasecut.json") for n in ("甲", "乙"))
        self.file = os.path.join(self.dir, "場景.klive")
        self.src = os.path.join(self.dir, "elsewhere")               # (what the scene uses is all over the place)
        os.makedirs(self.src)

    def picture(self, name, colour, w=100, h=100):
        path = os.path.join(self.src, name).replace("\\", "/")
        im = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        im.fill(QColor(colour))
        im.save(path)
        return {"path": path, "width": w, "height": h}

    def full(self):
        """Project 甲 with a scene of a bit of everything."""
        scenes.create(self.a, "live1", "開台", 640, 360, 60.0)
        p = project.load(self.a)
        font = os.path.join(self.src, "我的字型.ttf")
        shutil.copy(a_font(), font)
        lut = os.path.join(self.src, "look.cube").replace("\\", "/")
        with open(lut, "w") as fh:
            fh.write("LUT_3D_SIZE 2\n" + "".join(f"{b} {g} {r}\n" for b in (0, 1) for g in (0, 1) for r in (0, 1)))     # (red and blue change places)
        red = clip("a", 0, STILL, type="image", media=self.picture("p.png", "red"))
        red["transform"].update(x=-0.5, scale=0.4)
        e = fx.new_effect("builtin:lut", "e1")
        next(e["params"].update({q.name: lut}) for q in fx.def_of(e).params if q.type == "lut")
        red["effects"] = [e]
        child = clip("b", 0, STILL, type="image", media=self.picture("q.png", "lime"))
        child["transform"].update(scale=0.2)
        child["expr"] = {"transform.x": "far"}
        inner = clip("n", 0, STILL, type="image", media=self.picture("p.png", "red"))
        os.makedirs(os.path.join(self.src, "2"))
        inner["media"]["path"] = os.path.join(self.src, "2", "p.png").replace("\\", "/")          # (another picture of the same name)
        QImage(60, 60, QImage.Format_RGB32).save(inner["media"]["path"])
        p["compounds"]["in"] = dict(scenes.new_scene("裡面", 640, 360), tracks=[{"id": "t0", "kind": "video", "name": "", "clips": [inner]}])
        nested = {"id": "c", "type": "compound", "name": "裡面", "start_us": 0, "duration_us": STILL, "source_start_us": 0,
                  "compound_id": "in", "transform": dict(red["transform"], x=0.5, y=0.5, scale=0.3)}
        level = p["compounds"]["live1"]
        level["tracks"] = [{"id": f"t{i}", "kind": "video", "name": "", "clips": [c]} for i, c in enumerate((red, child, nested))]
        project.link(p)
        edit.add_rack_param(p, "far", 0.25)
        edit.add_rack_param(p, "unused", 3.0)
        edit.set_parent(level, "b", "a")
        t = edit.add_text(level, 0, "ABC", STILL)
        t["text"]["font_path"] = font.replace("\\", "/")
        edit.put_effect(level, "c", "builtin:scroll")["params"].update(area="整個畫面")
        project.save(p, self.a)
        return project.load(self.a)

    def shot(self, path, kid):
        s = show.Show({"project": path, "compound": kid}, 640, 360, 60.0)
        try:
            out = np.array(s.draw(0))
            self.assertEqual(s.trouble, "")
            return out
        finally:
            s.close()

    def export(self, p, kid="live1"):
        got, missing = pack.gather(p, kid)
        pack.write(got, self.file)
        return missing

    def bring(self, into=None):
        """The file, brought into project 乙."""
        if not os.path.exists(self.b):
            scenes.create(self.b, "mine", "我的", 640, 360, 60.0)
        q = project.load(self.b)
        kid = pack.merge(q, *pack.read(self.file, os.path.dirname(self.b)), into)
        project.save(q, self.b)
        return project.load(self.b), kid

    def files(self):
        root = os.path.dirname(self.b)
        return sorted(os.path.relpath(os.path.join(d, f), root).replace("\\", "/") for d, _, fs in os.walk(root) for f in fs
                      if not f.endswith(".json"))


@unittest.skipUnless(HAVE_GL, "no OpenGL")
class PictureTests(PackCase):
    def test_it_looks_the_same_without_what_it_was_made_from(self):
        p = self.full()
        want = self.shot(self.a, "live1")
        self.assertTrue(((want[..., 0] < 5) & (want[..., 2] > 250)).any() and (want[..., 1] > 250).any())
        self.assertEqual(self.export(p), [])
        shutil.rmtree(self.src)
        shutil.rmtree(os.path.dirname(self.a))
        q, kid = self.bring()
        self.assertTrue(np.array_equal(self.shot(self.b, kid), want))
        self.assertEqual(self.files(), ["Fonts/我的字型.ttf", "Media/開台/look.cube", "Media/開台/p (2).png", "Media/開台/p.png", "Media/開台/q.png"])
        self.assertEqual([r["name"] for r in q["rack"]], ["far"])                  # (only what it reads)
        self.assertEqual({n for _k, n in scenes.listed(q)}, {"我的", "開台", "裡面"})

        q, again = self.bring()                                                    # once more: a scene of its own, no file twice
        self.assertNotEqual(again, kid)
        self.assertEqual(q["compounds"][again]["name"], "開台 2")
        self.assertEqual(len(self.files()), 5)
        self.assertEqual(len(q["rack"]), 1)
        self.assertTrue(np.array_equal(self.shot(self.b, again), want))
        ids = [c["id"] for c in project.all_clips(q)]
        self.assertEqual(len(ids), len(set(ids)))


class FileTests(PackCase):
    def simple(self, media=None):
        scenes.create(self.a, "live1", "開台", 640, 360, 60.0)
        p = project.load(self.a)
        c = clip("a", 0, STILL, type="image", media=media or self.picture("p.png", "red"))
        p["compounds"]["live1"]["tracks"][0]["clips"] = [c]
        project.link(p)
        return p

    def test_it_goes_into_an_empty_scene(self):
        self.export(self.simple())
        q, kid = self.bring(into="mine")
        self.assertEqual((kid, scenes.listed(q)), ("mine", [("mine", "開台")]))
        q, kid = self.bring(into="mine")                                           # (not empty any more: beside it)
        self.assertEqual([n for _k, n in scenes.listed(q)], ["開台", "開台 2"])

    def test_a_parameter_whose_name_is_taken(self):
        p = self.simple()
        edit.add_rack_param(p, "far", 0.25)
        edit.add_rack_param(p, "by", 2.0)
        edit.set_rack_expr(p, p["rack"][0]["id"], "input * by")
        p["compounds"]["live1"]["tracks"][0]["clips"][0]["expr"] = {"transform.x": "far"}
        self.export(p)
        scenes.create(self.b, "mine", "我的", 640, 360, 60.0)
        q = project.load(self.b)
        edit.add_rack_param(q, "far", 7.0)
        project.save(q, self.b)
        q, kid = self.bring()
        self.assertEqual([(r["name"], r["value"], r.get("expr")) for r in q["rack"]],
                         [("far", 7.0, None), ("far2", 0.25, "input * by"), ("by", 2.0, None)])
        self.assertEqual(q["compounds"][kid]["tracks"][0]["clips"][0]["expr"], {"transform.x": "far2"})

    def test_a_file_that_is_gone_is_said(self):
        p = self.simple({"path": self.src.replace("\\", "/") + "/lost.png", "width": 10, "height": 10})
        self.assertEqual(self.export(p), ["lost.png"])
        with zipfile.ZipFile(self.file) as z:
            self.assertNotIn("elsewhere", z.read("project.json").decode())         # (nothing about this computer's folders)
        q, kid = self.bring()
        path = q["compounds"][kid]["tracks"][0]["clips"][0]["media"]["path"]
        self.assertTrue(path.endswith("乙/Media/開台/lost.png"), path)

    def test_the_fonts_of_windows_stay_out(self):
        windows = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        self.assertTrue(pack._windows_font(os.path.join(windows, "msjh.ttc")))
        self.assertFalse(pack._windows_font(os.path.join(windows, "MyOwn.ttf")))
        self.assertFalse(pack._windows_font(os.path.join(self.src, "arial.ttf")))

    def remade(self, change):
        """The file with change(manifest, project) made."""
        with zipfile.ZipFile(self.file) as z:
            held = {n: z.read(n) for n in z.namelist()}
        m, p = json.loads(held["manifest.json"]), json.loads(held["project.json"])
        change(m, p)
        with zipfile.ZipFile(self.file, "w") as z:
            for n, b in dict(held, **{"manifest.json": json.dumps(m), "project.json": json.dumps(p)}).items():
                z.writestr(n, b)

    def test_names_that_lead_out_of_the_folder(self):
        self.export(self.simple())
        self.remade(lambda m, _p: (m.update(name="../../x"), m["files"][0].update({"name": "../../../evil.png", "in": "../.."})))
        self.bring()
        self.assertEqual(self.files(), ["Media/_.._x/evil.png"])
        self.assertEqual(pack._file_name("con.png"), "_con.png")
        self.assertFalse(any("evil" in f for d in (self.dir, os.path.dirname(self.dir)) for f in os.listdir(d)))

    def test_files_that_are_no_scene(self):
        self.export(self.simple())
        scenes.create(self.b, "mine", "我的", 640, 360, 60.0)
        root = os.path.dirname(self.b)
        with open(self.file, "rb") as fh:
            good = fh.read()
        for change in (lambda m, p: m.update(format="x"), lambda m, p: m.update(min_reader=99), lambda m, p: m.update(scene="no"),
                       lambda m, p: m.update(files=[{"name": "a"}] * 5), lambda m, p: p.update(compounds=3)):
            with open(self.file, "wb") as fh:
                fh.write(good)
            self.remade(change)
            with self.assertRaises(pack.PackError):
                pack.read(self.file, root)
        self.remade(lambda m, p: None)
        with open(self.file, "wb") as fh:
            fh.write(good)
        self.remade(lambda m, p: p.update(version=99, min_reader=99))
        with self.assertRaises(project.TooNew):
            pack.read(self.file, root)
        with open(self.file, "wb") as fh:                                          # (a download that broke off)
            fh.write(good[:len(good) // 2])
        with self.assertRaises(pack.PackError):
            pack.read(self.file, root)
        self.assertEqual(self.files(), [])

    def test_in_the_editor(self):
        from kiaselive.window import LiveWindow
        w = LiveWindow()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)

        def pump(true):
            end = time.time() + 15
            while not true():
                self.assertLess(time.time(), end, "waited too long")
                APP.processEvents()
                time.sleep(0.005)
        shown = [a.text() for a in w.menuBar().actions()[0].menu().actions() if a.isVisible()]
        self.assertLess(shown.index("匯入場景…"), shown.index("匯出場景…"))
        w.show_scene({"project": self.b, "scene": "live1", "name": "來源", "width": 640, "height": 360, "fps": 60.0})
        w.do_text()
        w.export_scene(self.file)
        pump(lambda: os.path.exists(self.file) and not w.tasks)
        w.show_scene({"project": self.b, "scene": "live2", "name": "第二個", "width": 640, "height": 360, "fps": 60.0})
        w.import_scene(self.file)
        pump(lambda: not pack.is_empty(w.proj, "live2") and not w.dirty)
        self.assertEqual(w.current_tab(), "cmp:live2")                             # (the empty one: OBS shows it at once)
        self.assertEqual(scenes.listed(w.proj), [("live1", "來源"), ("live2", "來源 2")])
        self.assertEqual(scenes.listed(project.load(self.b)), scenes.listed(w.proj))
        w.do_undo()
        self.assertTrue(pack.is_empty(w.proj, "live2"))
        w.do_redo()
        self.assertFalse(pack.is_empty(w.proj, "live2"))
        w.import_scene(self.file)
        pump(lambda: len(scenes.listed(w.proj)) == 3)
        self.assertEqual(w.proj["compounds"][w.tab_scene()]["name"], "來源 3")
        with open(self.file, "wb") as fh:
            fh.write(b"no")
        with mock.patch.object(QMessageBox, "critical") as said:
            w.import_scene(self.file)
            pump(lambda: said.called)
        self.assertEqual(len(scenes.listed(w.proj)), 3)
        pump(lambda: not w.dirty and not w.tasks)


if __name__ == "__main__":
    unittest.main()
