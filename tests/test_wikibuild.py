"""The wiki's demo pictures (wikibuild draws them into the user's cache): whatever comes in between - a second program that draws them
too, one that is ended half way, a file that is open - what the wiki shows is a whole set. On 2026-12-26 two builds had shared one
work folder: the index named pictures that were not there, the stamp said all was up to date, and they were never drawn again."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from kiasecut import fx, gpuinfo, wiki, wikibuild, wikidemo  # noqa: E402

REFS = [f"x{i:02}" for i in range(20)]

# a program that draws them, with pictures that cost nothing but time: argv: seconds for each, the caption
PROGRAM = '''
import sys, time
sys.path.insert(0, {root!r})
from kiasecut import fx, wiki, wikibuild, wikidemo
from PIL import Image
def make(_eng, ref):
    time.sleep(float(sys.argv[1]))
    return [(sys.argv[2], Image.new("RGB", (8, 8)), "in"), ("b", Image.new("RGB", (8, 8)), "out")]
wikidemo.make, wikidemo.SAMPLES, fx.Engine, wiki.known_refs = make, {{}}, lambda: None, lambda: {refs!r}
wikidemo.stamp = lambda: "now"
sys.exit(wikibuild.main([]))
'''.format(root=ROOT, refs=REFS)


class Case(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.top, ignore_errors=True)
        self.dir = os.path.join(self.top, "wikiimg")
        p = mock.patch.object(wikidemo, "DIR", self.dir)
        p.start()
        self.addCleanup(p.stop)

    def patch(self, owner, name, new):
        p = mock.patch.object(owner, name, new)
        p.start()
        self.addCleanup(p.stop)

    def missing(self):
        """The pictures the index names that are not there."""
        with open(os.path.join(self.dir, "index.json"), encoding="utf-8") as fh:
            index = json.load(fh)
        self.assertEqual(sorted(index), REFS)
        return [f"{slug}/{i}" for slug, tiles in index.items() for i in range(len(tiles)) if not os.path.isfile(os.path.join(self.dir, slug, f"{i}.png"))]

    def caption(self):
        return wikidemo.index()["x00"][0][0]


class SeveralTests(Case):
    def start(self, each, caption):
        env = dict(os.environ, KIASECUT_WIKI_CACHE=self.dir)
        proc = subprocess.Popen([sys.executable, "-u", "-c", PROGRAM, str(each), caption], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(lambda: (proc.kill(), proc.wait(), proc.stdout.close()))
        return proc

    def test_two_at_once(self):
        one = self.start(0.1, "one")
        for _ in range(5):                                 # (well under way)
            one.stdout.readline()
        two = self.start(0.1, "two")
        said = two.communicate(timeout=60)[0]
        one.communicate(timeout=60)
        self.assertEqual((one.returncode, two.returncode), (0, 0), said)
        self.assertEqual(self.missing(), [])
        self.assertEqual((self.caption(), said), ("one", ""), "the second waited, and had nothing left to do")
        self.assertEqual(sorted(n for n in os.listdir(self.top) if not n.endswith(".lock")), ["wikiimg"])

    def test_one_that_is_ended_half_way(self):
        """... leaves what was there, and the next one draws them all."""
        self.assertEqual(self.start(0, "first").wait(60), 0)
        with open(os.path.join(self.dir, "stamp.txt"), "w", encoding="utf-8") as fh:
            fh.write("old")
        half = self.start(0.2, "half")
        for _ in range(5):
            half.stdout.readline()
        half.kill()
        half.wait()
        self.assertEqual((self.missing(), self.caption()), ([], "first"))
        self.assertEqual(self.start(0, "last").wait(60), 0)
        self.assertEqual((self.missing(), self.caption()), ([], "last"))
        self.assertEqual(sorted(n for n in os.listdir(self.top) if not n.endswith(".lock")), ["wikiimg"])


class OneTests(Case):
    def setUp(self):
        super().setUp()
        self.patch(wikidemo, "SAMPLES", {})
        self.patch(fx, "Engine", lambda: None)
        self.patch(wiki, "known_refs", lambda: REFS)
        self.draw("first")

    def draw(self, caption, **more):
        self.patch(wikidemo, "make", lambda _eng, ref: [(caption, Image.new("RGB", (8, 8)), "in"), ("b", Image.new("RGB", (8, 8)), "out")])
        return wikibuild.build(log=lambda *a: None, **more)

    def test_a_picture_that_is_not_there_is_drawn_again(self):
        self.assertTrue(wikidemo.current())
        os.remove(os.path.join(self.dir, "x00", "1.png"))
        self.assertFalse(wikidemo.current())
        self.assertEqual(wikibuild.main([]), 0)
        self.assertTrue(wikidemo.current())
        shutil.rmtree(os.path.join(self.dir, "x07"))
        self.assertFalse(wikidemo.current())
        self.draw("again")
        self.assertEqual((wikidemo.current(), self.missing()), (True, []))

    def test_an_index_that_cannot_be_read(self):
        with open(os.path.join(self.dir, "index.json"), "w", encoding="utf-8") as fh:
            fh.write("{")
        self.assertFalse(wikidemo.current())

    def test_a_disk_that_is_full(self):
        """What was there stays."""
        self.patch(wikidemo, "tile", mock.Mock(side_effect=OSError("no room")))
        with self.assertRaises(OSError):
            self.draw("second")
        self.assertEqual((self.missing(), self.caption()), ([], "first"))

    def test_a_picture_that_is_open(self):
        """On Windows a folder with an open file in it cannot be moved away: the old set stays whole till another time."""
        with open(os.path.join(self.dir, "x03", "0.png"), "rb"):
            try:
                self.draw("second")
            except OSError:
                self.assertEqual(self.caption(), "first")
            else:
                self.assertEqual(self.caption(), "second")
            self.assertEqual(self.missing(), [])
        self.draw("third")
        self.assertEqual((self.missing(), self.caption()), ([], "third"))

    def test_some_of_them(self):
        self.draw("some", refs=["x02"])
        index = wikidemo.index()
        self.assertEqual((index["x02"][0][0], index["x03"][0][0], self.missing()), ("some", "first", []))

    def test_only_what_it_made_itself_is_taken_away(self):
        """A folder of somebody else's beside it, whatever it is called, stays."""
        for name in ("wikiimg-mine", "wikiimg.backup", "wikiimg2"):
            os.makedirs(os.path.join(self.top, name))
        self.draw("second")
        self.assertEqual(sorted(n for n in os.listdir(self.top) if not n.endswith(".lock")), ["wikiimg", "wikiimg-mine", "wikiimg.backup", "wikiimg2"])


class DrawnTests(Case):
    """The real pictures."""

    @classmethod
    def setUpClass(cls):
        try:
            cls.engine = fx.Engine()
        except fx.FilterError as exc:
            raise unittest.SkipTest(f"no OpenGL: {exc}")

    def test_a_node_page_shows_its_demo(self):
        self.assertNotIn("demo:", wiki.node_page("builtin:blur"))
        rows = wikibuild.build(["builtin:blur"], log=lambda *a: None)
        self.assertEqual([ref for ref, _tiles in rows], ["builtin:blur"])
        text = wiki.node_page("builtin:blur")
        self.assertIn("示範", text)
        self.assertIn('src="demo:blur/0"', text)
        shown = [np.asarray(Image.open(os.path.join(self.dir, "blur", f"{i}.png")).convert("RGB")).astype(int) for i in (0, 3)]
        self.assertGreater(np.abs(shown[0] - shown[1]).mean(), 1, "blurred: not as it came in")

    def test_every_node_of_the_menu_has_one(self):
        name = self.engine.ctx.info.get("GL_RENDERER", "")
        if gpuinfo.is_software(name):
            self.skipTest(f"all of them take minutes without a card ({name})")
        start = time.monotonic()
        wikibuild.build(log=lambda *a: None)
        index = wikidemo.index()
        for _, entries in wiki.categories():
            for e in entries:
                if e[0] == "node" and e[1].startswith("builtin:nodes/") and e[1].split("/")[1] not in wikidemo.NO_DEMO \
                        and not fx.is_cpu_only(e[1]):      # (words, lists: worked out on the CPU, no picture to look at)
                    with self.subTest(node=e[1]):
                        self.assertIn(wikidemo.slug(e[1]), index)
        self.assertTrue(wikidemo.current(), f"after {time.monotonic() - start:.0f} s")


if __name__ == "__main__":
    unittest.main()
