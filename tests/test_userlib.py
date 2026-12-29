import json
import shutil
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

from kiasecut import edit, fx, library, project, userlib  # noqa: E402


def png(path, size=(32, 18)):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.new("RGB", size, "red").save(path)
    return path.replace("\\", "/")


class UserLibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = library.norm(os.path.realpath(self.tmp.name) + "/Library")
        userlib.ensure_layout(self.root)
        self.old = project.LIBRARY_ROOT
        project.LIBRARY_ROOT = self.root
        self.addCleanup(lambda: setattr(project, "LIBRARY_ROOT", self.old))

    def test_layout_and_categories(self):
        for key, _ in userlib.CATEGORIES:
            self.assertTrue(os.path.isdir(userlib.category_dir(self.root, key)))
        self.assertTrue(os.path.exists(self.root + "/filters/FORMAT.md"))
        self.assertTrue(os.path.exists(self.root + "/filters/Example.glsl.txt"))
        self.assertFalse(os.path.exists(self.root + "/filters/Example.glsl"))
        self.assertEqual(userlib.category_of(self.root + "/images/a/b.png", self.root), "images")
        self.assertEqual(userlib.category_of(self.root + "/x.png", self.root), "")
        self.assertIsNone(userlib.category_of("/elsewhere/x.png", self.root))
        self.assertEqual(userlib.category_for("a.GLSL"), "filters")
        self.assertEqual(userlib.category_for("a.json"), None)
        self.assertEqual(userlib.category_for("a.json", prefer="textstyles"), "textstyles")

    def test_old_example_filter_stays(self):
        """Older versions put the example in as a filter: the user's file by now, changed or not."""
        old = self.root + "/filters/Example.glsl"
        shutil.copyfile(fx.TEMPLATE_PATH, old)
        os.utime(old, (1000, 1000))
        userlib.ensure_layout(self.root)
        self.assertEqual(os.stat(old).st_mtime, 1000)

    def hidden_presets(self, *names):
        """A Library as it was before the sound presets had a category."""
        shutil.rmtree(self.root + "/soundpresets", ignore_errors=True)
        folder = self.root + "/presets/.sound"
        os.makedirs(folder, exist_ok=True)
        for name in names:
            with open(f"{folder}/{name}.kcsfx", "w", encoding="utf-8") as fh:
                json.dump({"format": "kiasecut-sound-preset", "effects": [{"effect": "gain", "params": {"gain": -3.0}}]}, fh)

    def test_sound_presets_come_out_of_the_hidden_folder(self):
        self.hidden_presets("旁白", "電話")
        userlib.ensure_layout(self.root)
        self.assertEqual([n for n, _ in userlib.sound_presets(self.root)], ["旁白", "電話"])
        self.assertTrue(os.path.exists(self.root + "/presets/.sound/旁白.kcsfx"))                 # (the old ones stay)
        ul = userlib.UserLibrary(self.root)
        ul.apply("soundpresets", ul.scan("soundpresets"))
        self.assertEqual({(i["name"], i["kind"]) for i in ul.lib("soundpresets")["items"]},
                         {("旁白.kcsfx", "soundpreset"), ("電話.kcsfx", "soundpreset")})
        os.remove(self.root + "/soundpresets/電話.kcsfx")
        userlib.ensure_layout(self.root)
        self.assertEqual([n for n, _ in userlib.sound_presets(self.root)], ["旁白"])              # (what was deleted stays deleted)

    def test_sound_presets_in_folders(self):
        os.makedirs(self.root + "/soundpresets/人聲")
        os.rename(userlib.save_sound_preset(self.root, "a", [{"effect": "gain", "params": {}}]),
                  self.root + "/soundpresets/人聲/a.kcsfx")
        (name, path), = userlib.sound_presets(self.root)
        self.assertEqual(name, "人聲/a")
        self.assertEqual(userlib.load_sound_preset(path)[0]["effect"], "gain")

    def test_a_copy_that_failed_is_tried_again(self):
        self.hidden_presets("旁白")
        with mock.patch("shutil.copytree", side_effect=OSError("disk full")):
            userlib.ensure_layout(self.root)
            self.assertEqual([n for n, _ in userlib.sound_presets(self.root)], ["旁白"])          # (the old ones are used)
            userlib.save_sound_preset(self.root, "新", [{"effect": "gain", "params": {}}])        # (nor does a save hide them)
        self.assertEqual([n for n, _ in userlib.sound_presets(self.root)], ["新", "旁白"])
        self.assertTrue(os.path.exists(self.root + "/soundpresets/新.kcsfx"))

    def everything(self, folder):
        """{relative path: (what is in it, its time)} of the files in a folder."""
        out = {}
        for d, _dirs, names in os.walk(folder):
            for n in names:
                path = os.path.join(d, n)
                with open(path, "rb") as fh:
                    out[library.slash(os.path.relpath(path, folder))] = (fh.read(), os.stat(path).st_mtime_ns)
        return out

    def test_a_folder_that_has_the_name_of_the_copy(self):
        """.soundpresets.part (what older versions called the copy while it was made) is not the program's to remove."""
        self.hidden_presets("旁白")
        os.makedirs(self.root + "/.soundpresets.part/mine")
        with open(self.root + "/.soundpresets.part/mine/a.txt", "w") as fh:
            fh.write("the user's")
        before = self.everything(self.root)
        userlib.ensure_layout(self.root)
        after = self.everything(self.root)
        self.assertEqual({rel: after.get(rel) for rel in before}, before)                       # (presets/.sound is among them)
        self.assertEqual(os.listdir(self.root + "/soundpresets"), ["旁白.kcsfx"])

    def test_a_copy_that_was_cut_off(self):
        """The program is gone half way: no soundpresets/ that would pass for a whole one, and the next time it is made in full."""
        self.hidden_presets("一", "二", "三")
        old = self.everything(self.root + "/presets/.sound")
        program = ("import os, shutil, sys; import tests; from kiasecut import userlib\n"
                   "real, done = shutil.copy2, []\n"
                   "def copy(src, dst, **k):\n"
                   "    done.append(1)\n"
                   "    return real(src, dst, **k) if len(done) < 2 else os._exit(7)\n"
                   "shutil.copy2 = copy\n"
                   "tree = shutil.copytree\n"
                   "shutil.copytree = lambda a, b, **k: tree(a, b, copy_function=copy, **k)\n"
                   "userlib.bring_sound_presets(sys.argv[1])\n")
        top = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        got = subprocess.run([sys.executable, "-c", program, self.root], cwd=top, timeout=60)
        self.assertEqual(got.returncode, 7)
        self.assertFalse(os.path.exists(self.root + "/soundpresets"))
        left = [n for n in os.listdir(self.root) if n.endswith(".part")]
        self.assertEqual([len(self.everything(f"{self.root}/{n}")) for n in left], [1])
        before = self.everything(self.root)
        userlib.ensure_layout(self.root)
        self.assertEqual({rel: got[0] for rel, got in self.everything(self.root + "/soundpresets").items()}, {rel: got[0] for rel, got in old.items()})
        after = self.everything(self.root)
        self.assertEqual({rel: after.get(rel) for rel in before}, before)

    def test_a_link_that_leads_nowhere_in_the_place_of_the_notes(self):
        """filters/FORMAT.md and the example are not written through it, to wherever it leads."""
        away = self.root + "/away"
        os.makedirs(away)
        names = ("FORMAT.md", userlib.EXAMPLE)
        for name in names:
            os.remove(f"{self.root}/filters/{name}")
            try:
                os.symlink(f"{away}/{name}", f"{self.root}/filters/{name}")
            except OSError as exc:                           # (Windows: a right of its own)
                self.skipTest(str(exc))
        userlib.ensure_layout(self.root)
        self.assertEqual(os.listdir(away), [])
        self.assertTrue(all(os.path.islink(f"{self.root}/filters/{name}") for name in names))

    def test_a_copy_that_failed_leaves_nothing(self):
        self.hidden_presets("旁白")
        before = self.everything(self.root), sorted(os.listdir(self.root))
        real = shutil.copytree

        def full(src, dst, **k):
            real(src, dst, **k)
            raise OSError("disk full")
        for what, how in (("shutil.copytree", full), ("os.rename", mock.Mock(side_effect=OSError("in use")))):
            with self.subTest(what), mock.patch(what, how):
                self.assertFalse(userlib.bring_sound_presets(self.root))
                self.assertEqual((self.everything(self.root), sorted(os.listdir(self.root))), before)

    def test_soundpresets_that_come_while_they_are_copied(self):
        """(Another KiaseCut, a cloud folder.) They stay as they are."""
        self.hidden_presets("旁白")
        real = shutil.copytree

        def meanwhile(src, dst, **k):
            os.makedirs(self.root + "/soundpresets")
            with open(self.root + "/soundpresets/theirs.kcsfx", "w") as fh:
                fh.write("theirs")
            return real(src, dst, **k)
        with mock.patch("shutil.copytree", meanwhile):
            self.assertTrue(userlib.bring_sound_presets(self.root))
        self.assertEqual(os.listdir(self.root + "/soundpresets"), ["theirs.kcsfx"])
        self.assertEqual([n for n in os.listdir(self.root) if n.endswith(".part")], [])

    def test_scan_finds_hand_dropped_files(self):
        png(self.root + "/images/Logos/a.png")
        ul = userlib.UserLibrary(self.root)
        res = ul.scan("images")
        self.assertTrue(ul.apply("images", res))
        self.assertEqual([i["name"] for i in ul.lib("images")["items"]], ["a.png"])
        self.assertEqual([f["name"] for f in ul.lib("images")["folders"]], ["Logos"])
        self.assertFalse(ul.apply("images", ul.scan("images")))        # nothing new

    def test_library_files_are_stored_relative_and_not_collected(self):
        p = png(self.root + "/images/a.png")
        proj = project.new(640, 360, 30)
        clip = library.clip_from({"id": "m1", "name": "a", "path": p, "kind": "image", "width": 32, "height": 18}, 0)
        project.timeline(proj)["tracks"].append({"id": "t0", "kind": "video", "name": "v", "clips": [clip]})
        pdir = os.path.join(self.tmp.name, "proj")
        os.makedirs(pdir)
        project.save(proj, os.path.join(pdir, "p.kiasecut.json"))
        with open(os.path.join(pdir, "p.kiasecut.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        stored = data["compounds"]["tl1"]["tracks"][-1]["clips"][0]["media"]["path"]
        self.assertEqual(stored, "@library/images/a.png")
        self.assertTrue(library.in_user_library(p))
        self.assertFalse(library.in_user_library("/elsewhere/a.png"))
        self.assertEqual(library.external_media(proj, pdir), {})

    def test_retarget_follows_filter_files(self):
        proj = project.new(640, 360, 30)
        f = self.root + "/filters/mine.glsl"
        clip = {"id": "c1", "type": "filter", "start_us": 0, "duration_us": 1000000,
                "effects": [{"id": "e1", "filter": f, "params": {}}]}
        project.timeline(proj)["tracks"].append({"id": "t0", "kind": "video", "name": "v", "clips": [clip]})
        library.retarget(proj, f, self.root + "/filters/renamed.glsl")
        self.assertEqual(clip["effects"][0]["filter"], self.root + "/filters/renamed.glsl")

    def test_text_style_roundtrip(self):
        proj = project.new(640, 360, 30)
        tr = {"id": "t0", "kind": "text", "name": "t", "clips": []}
        proj["tracks"].append(tr)
        c = edit.add_text(proj, 0)
        edit.set_text(proj, c["id"], size=12.0, font_path="/x/y.ttf")
        path = userlib.save_style(self.root + "/textstyles", "Big", c)
        style = userlib.load_style(path)
        other = edit.add_text(proj, 5_000_000)
        edit.apply_text_style(proj, other["id"], style)
        self.assertEqual(other["text"]["size"], 12.0)
        self.assertEqual(other["text"]["font_path"], "/x/y.ttf")
        self.assertEqual(other["text"]["content"], "輸入文字")                # the words stay


class FilterFileTest(unittest.TestCase):
    def test_header_parsing(self):
        d = fx.parse("// @filter Demo\n// @param amount float 0.5 0 1 \"強度\"\n// @param on bool true\n"
                     "// @param tint color #ff8800\n// @passes 2\nvec4 effect(vec2 uv){return src(uv);}\n", "x")
        self.assertIsNone(d.error)
        self.assertEqual((d.name, d.passes), ("Demo", 2))
        self.assertEqual([(p.name, p.type) for p in d.params], [("amount", "float"), ("on", "bool"), ("tint", "color")])
        self.assertEqual(d.params[0].label, "強度")

    def test_bad_header_is_reported_not_raised(self):
        d = fx.parse("// @param bad wrongtype 1\nvec4 effect(vec2 uv){return src(uv);}\n", "x")
        self.assertTrue(d.error)
        d = fx.parse("// @filter NoEffect\n", "x")
        self.assertTrue(d.error)

    def test_builtin_filters_parse(self):
        refs = fx.builtin_refs()
        self.assertGreaterEqual(len(refs), 10)
        for r in refs:
            self.assertIsNone(fx.get(r).error, r)

    def test_effect_ops(self):
        proj = project.new(640, 360, 30)
        proj["tracks"].append({"id": "t0", "kind": "video", "name": "v", "clips": [
            {"id": "c1", "type": "image", "start_us": 0, "duration_us": 1000000, "media": {"path": "x.png"},
             "transform": {"x": 0, "y": 0, "scale": 1, "rotation": 0, "opacity": 1}}]})
        a = edit.add_effect(proj, "c1", "builtin:blur")
        b = edit.add_effect(proj, "c1", "builtin:invert")
        edit.move_effect(proj, "c1", b["id"], -1)
        self.assertEqual([e["id"] for e in proj["tracks"][0]["clips"][0]["effects"]], [b["id"], a["id"]])
        edit.set_effect_mask(proj, "c1", a["id"], "circle")
        self.assertEqual(a["mask"]["kind"], "circle")
        edit.remove_effect(proj, "c1", a["id"])
        edit.remove_effect(proj, "c1", b["id"])
        self.assertNotIn("effects", proj["tracks"][0]["clips"][0])


if __name__ == "__main__":
    unittest.main()


class LibraryCompoundTests(unittest.TestCase):
    """複合片段 in the Library: saved with what they show and the files they use, then used in
    another project (once per version of the file)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = library.norm(os.path.realpath(self.tmp.name))
        self.root = base + "/Library"
        userlib.ensure_layout(self.root)
        self.old = project.LIBRARY_ROOT
        project.LIBRARY_ROOT = self.root
        self.addCleanup(lambda: setattr(project, "LIBRARY_ROOT", self.old))
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_edit import S, clip, proj
        self.S = S
        self.outside = png(base + "/Project A/Media/wipe.png")
        self.mine = png(self.root + "/images/logo.png")
        p = proj()
        p["tracks"][0]["clips"][0]["media"] = {"path": self.outside, "width": 32, "height": 18}
        p["tracks"][1]["clips"].append(clip("c4", 0, S, media={"path": self.mine, "width": 32, "height": 18}))
        inner = edit.make_compound(p, p, ["c4"])                       # a compound inside the one saved
        self.kid = edit.make_compound(p, p, ["c1", inner["id"]])["compound_id"]
        p["compounds"][self.kid]["name"] = "轉場"
        self.p = p
        self.folder = userlib.category_dir(self.root, "compounds")

    def test_save_and_use(self):
        path = userlib.save_compound(self.root, self.folder, "轉場", self.p, self.kid)
        self.assertTrue(path.endswith("轉場.kccomp"))
        self.assertEqual(userlib.category_for(path), "compounds")
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        self.assertIn("@library/images/logo.png", raw)                  # Library files stay where they are
        self.assertIn("@library/compounds/.media/", raw)                # others are copied in
        self.assertEqual(len(json.loads(raw)["compounds"]), 2)          # with the compound inside it
        shutil.rmtree(os.path.dirname(os.path.dirname(self.outside)))   # (the first project is gone)

        from test_edit import proj
        q = proj()
        pack = userlib.load_compound(path)
        kid = edit.add_library_compound(q, pack)
        comp = q["compounds"][kid]
        self.assertEqual(comp["name"], "轉場")
        paths = [c["media"]["path"] for c in project.walk_clips(comp["tracks"]) if c.get("media")]
        self.assertIn(self.mine, paths)
        copied = next(x for x in paths if "/.media/" in x)
        self.assertTrue(os.path.exists(copied))
        nested = next(c for c in project.walk_clips(comp["tracks"]) if c.get("compound_id"))
        self.assertIn(nested["compound_id"], q["compounds"])
        self.assertIs(nested["compound"], q["compounds"][nested["compound_id"]])      # linked
        clip_ids = [c["id"] for c in project.all_clips(q)]
        self.assertEqual(len(clip_ids), len(set(clip_ids)))
        self.assertNotIn("c4", clip_ids)                                 # new ids
        c = edit.place_compound(q, q, kid, None, 3 * self.S)
        self.assertEqual(c["compound_id"], kid)
        self.assertEqual(edit.add_library_compound(q, userlib.load_compound(path)), kid)   # used again
        self.assertEqual(len(q["compounds"]), 3)                                      # (and q's own, what its timeline was)

    def test_a_fit_compound_inside_is_saved_with_it(self):
        self.p["compounds"][self.kid]["tracks"][0]["clips"][0]["compound_id"] = "tl1"      # (what a timeline was: a compound)
        self.assertIn("tl1", userlib.compound_deps(self.p, self.kid))


class ShapesAndPages(unittest.TestCase):
    def test_shape_file_round_trip(self):
        from kiasecut import assets
        params, _ = assets.path_params([{"nodes": [[0, 0, 0, 0, 0, 0], [10, 0, 0, 0, 0, 0], [5, 8, 0, 0, 0, 0]], "closed": True}])
        with tempfile.TemporaryDirectory() as d:
            path = userlib.save_shape(d, "tri", params)
            self.assertTrue(path.endswith(userlib.SHAPE_EXT))
            self.assertEqual(userlib.load_shape(path)["paths"], params["paths"])
            with open(d + "/bad.kcpath", "w") as fh:
                fh.write("{}")
            with self.assertRaises(ValueError):
                userlib.load_shape(d + "/bad.kcpath")

    def test_single_category_page_shows_its_panel(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from kiasecut.ui.browsers import MinePage
        from kiasecut.ui.userlib_panel import UserLibraryPanel
        app = QApplication.instance() or QApplication([])
        ul = UserLibraryPanel()
        page = MinePage([("compounds", ("c", ul.panels["compounds"]))], lambda: None)
        page.resize(300, 400)
        page.show()
        app.processEvents()
        self.assertTrue(ul.panels["compounds"].isVisible())
        page.set_root("/a/very/long/path/" * 10)
        self.assertEqual(page.head.toolTip(), "/a/very/long/path/" * 10)
