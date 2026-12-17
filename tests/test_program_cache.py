"""The compiled filter programs an Engine keeps: when there are too many, the one used longest ago goes - not all of them. (A node
effect of a thousand nodes uses hundreds of programs every frame: all thrown away at 64, every frame compiled them again.)"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from kiasecut import fx  # noqa: E402

REFS = ("builtin:exposure", "builtin:invert", "builtin:nodes/value", "builtin:blur")


@unittest.skipIf(fx.missing(), "no OpenGL")
class ProgramCache(unittest.TestCase):
    def test_the_least_recently_used_program_goes(self):
        eng = fx.Engine()
        self.addCleanup(eng.ctx.release)
        a, b, c, d = (fx.get(r) for r in REFS)
        key = {x: (x.key(), (), ()) for x in (a, b, c, d)}
        with mock.patch.object(fx, "PROGRAMS", 3):
            first = eng._program(a)
            eng._program(b)
            eng._program(c)
            self.assertIs(eng._program(a), first)                   # (kept, and now the last used)
            eng._program(d)
            self.assertEqual(set(eng.programs), {key[a], key[c], key[d]})     # (b went: used longest ago)
            self.assertIs(eng._program(a), first)

    def test_it_holds_hundreds(self):
        self.assertGreaterEqual(fx.PROGRAMS, 256)


if __name__ == "__main__":
    unittest.main()
