"""The kinds a node socket carries and the one conversion table (nodegraph/kinds.py): the rows the user chose, 2026-12-10."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kiasecut.nodegraph import kinds as K  # noqa: E402


class Menu:
    def __init__(self, *items):
        self.items = list(items)


class Env(K.Env):
    def __init__(self, items=(), level=0.0, name=""):
        self.items, self._level, self._name = items, level, name

    def sound_level(self, value):
        return self._level

    def sound_name(self, value):
        return self._name


class TableTest(unittest.TestCase):
    def conv(self, v, a, b, target=None, env=None):
        return K.convert(v, a, b, target, env)

    def test_int_and_float(self):
        self.assertEqual(self.conv(3, K.INT, K.FLOAT), 3.0)
        self.assertIsInstance(self.conv(3, K.INT, K.FLOAT), float)
        self.assertEqual(self.conv(2.6, K.FLOAT, K.INT), 3)
        self.assertIsInstance(self.conv(2.6, K.FLOAT, K.INT), int)

    def test_number_fills_every_component(self):
        self.assertEqual(self.conv(3, K.INT, K.VEC3), [3.0, 3.0, 3.0])
        self.assertEqual(self.conv(3.0, K.FLOAT, K.VEC2), [3.0, 3.0])
        self.assertEqual(self.conv(0.5, K.FLOAT, K.COLOR), [0.5, 0.5, 0.5, 1.0])

    def test_number_to_string_is_written_out(self):
        self.assertEqual(self.conv(3, K.INT, K.STRING), "3")
        self.assertEqual(self.conv(3.0, K.FLOAT, K.STRING), "3")
        self.assertEqual(self.conv(0.25, K.FLOAT, K.STRING), "0.25")

    def test_number_to_bool_and_menu(self):
        self.assertIs(self.conv(0.51, K.FLOAT, K.BOOL), True)
        self.assertIs(self.conv(0.5, K.FLOAT, K.BOOL), False)
        m = Menu("甲", "乙", "丙")
        self.assertEqual(self.conv(1, K.INT, K.MENU, m), "乙")
        self.assertEqual(self.conv(9.0, K.FLOAT, K.MENU, m), "丙")
        self.assertEqual(self.conv(-4.0, K.FLOAT, K.MENU, m), "甲")

    def test_colour_is_its_luminance(self):
        c = [1.0, 0.5, 0.25, 0.3]
        luma = 0.2126 * 1.0 + 0.7152 * 0.5 + 0.0722 * 0.25
        self.assertAlmostEqual(self.conv(c, K.COLOR, K.FLOAT), luma)
        self.assertEqual(self.conv([1.0, 1.0, 1.0, 1.0], K.COLOR, K.INT), 1)
        self.assertIs(self.conv(c, K.COLOR, K.BOOL), luma > 0.5)
        self.assertEqual(self.conv([1.0, 1.0, 1.0, 1.0], K.COLOR, K.MENU, Menu("a", "b", "c")), "b")

    def test_colour_and_vector(self):
        self.assertEqual(self.conv([0.1, 0.2, 0.3, 0.4], K.COLOR, K.VEC3), [0.1, 0.2, 0.3])
        self.assertEqual(self.conv([0.1, 0.2, 0.3, 0.4], K.COLOR, K.VEC2), [0.1, 0.2])
        self.assertEqual(self.conv([0.1, 0.2, 0.3], K.VEC3, K.COLOR), [0.1, 0.2, 0.3, 1.0])
        self.assertEqual(self.conv([0.1, 0.2], K.VEC2, K.COLOR), [0.1, 0.2, 0.0, 1.0])

    def test_colour_to_string_is_hex(self):
        self.assertEqual(self.conv([1.0, 0.0, 0.5, 1.0], K.COLOR, K.STRING), "#ff0080")
        self.assertEqual(self.conv([2.0, -1.0, 0.0, 1.0], K.COLOR, K.STRING), "#ff0000")

    def test_vector_is_its_length_and_its_text(self):
        self.assertAlmostEqual(self.conv([3.0, 4.0], K.VEC2, K.FLOAT), 5.0)
        self.assertAlmostEqual(self.conv([1.0, 2.0, 2.0], K.VEC3, K.FLOAT), 3.0)
        self.assertEqual(self.conv([1.0, 2.5, 3.0], K.VEC3, K.STRING), "1, 2.5, 3")
        self.assertEqual(self.conv([1.0, 2.5], K.VEC2, K.STRING), "1, 2.5")
        self.assertIs(self.conv([3.0, 4.0], K.VEC2, K.BOOL), True)
        self.assertEqual(self.conv([0.6, 0.8], K.VEC2, K.MENU, Menu("a", "b", "c")), "b")

    def test_vec2_and_vec3(self):
        self.assertEqual(self.conv([1.0, 2.0], K.VEC2, K.VEC3), [1.0, 2.0, 0.0])
        self.assertEqual(self.conv([1.0, 2.0, 3.0], K.VEC3, K.VEC2), [1.0, 2.0])

    def test_string_parses_to_numbers_vectors_colours_and_ticks(self):
        self.assertEqual(self.conv(" 12.5 ", K.STRING, K.FLOAT), 12.5)
        self.assertEqual(self.conv("12.5", K.STRING, K.INT), 12)
        self.assertEqual(self.conv("十二", K.STRING, K.FLOAT), 0.0)
        self.assertEqual(self.conv("nan", K.STRING, K.FLOAT), 0.0)
        self.assertEqual(self.conv("1, 2", K.STRING, K.VEC3), [1.0, 2.0, 0.0])
        self.assertEqual(self.conv("1, 2, 3", K.STRING, K.VEC2), [1.0, 2.0])
        self.assertEqual(self.conv("#ff0000", K.STRING, K.COLOR), [1.0, 0.0, 0.0, 1.0])
        self.assertEqual(self.conv("是", K.STRING, K.BOOL), True)
        self.assertEqual(self.conv("0", K.STRING, K.BOOL), False)
        for dst in (K.MENU, K.FONT, K.SOUND):                       # (still none)
            with self.assertRaises(K.NoConversion):
                self.conv("1", K.STRING, dst)

    def test_bool(self):
        self.assertEqual(self.conv(True, K.BOOL, K.INT), 1)
        self.assertEqual(self.conv(False, K.BOOL, K.FLOAT), 0.0)
        self.assertEqual(self.conv(True, K.BOOL, K.VEC3), [1.0, 1.0, 1.0])
        self.assertEqual(self.conv(True, K.BOOL, K.COLOR), [1.0, 1.0, 1.0, 1.0])
        self.assertEqual(self.conv(True, K.BOOL, K.STRING), "1")
        self.assertEqual(self.conv(False, K.BOOL, K.STRING), "0")

    def test_menu(self):
        env = Env(items=["a", "b", "c"])
        self.assertEqual(self.conv("c", K.MENU, K.INT, env=env), 2)
        self.assertEqual(self.conv("c", K.MENU, K.FLOAT, env=env), 2.0)
        self.assertEqual(self.conv("c", K.MENU, K.VEC2, env=env), [2.0, 2.0])
        self.assertEqual(self.conv("b", K.MENU, K.STRING, env=env), "b")
        self.assertIs(self.conv("b", K.MENU, K.BOOL, env=env), True)
        self.assertEqual(self.conv("b", K.MENU, K.MENU, Menu("x", "b"), env), "b")       # (the same name)
        self.assertEqual(self.conv("c", K.MENU, K.MENU, Menu("x", "y", "z"), env), "z")  # (else the same place)

    def test_sound(self):
        env = Env(level=0.75, name="鼓")
        self.assertEqual(self.conv("L1/c1", K.SOUND, K.FLOAT, env=env), 0.75)
        self.assertEqual(self.conv("L1/c1", K.SOUND, K.INT, env=env), 1)
        self.assertIs(self.conv("L1/c1", K.SOUND, K.BOOL, env=env), True)
        self.assertEqual(self.conv("L1/c1", K.SOUND, K.STRING, env=env), "鼓")
        self.assertEqual(self.conv("L1/c1", K.SOUND, K.VEC2, env=env), [0.75, 0.75])

    def test_pairs_with_no_row(self):
        for a, b in ((K.FLOAT, K.SOUND), (K.INT, K.SOUND), (K.STRING, K.FONT), (K.FONT, K.STRING), (K.FONT, K.FLOAT), (K.COLOR, K.SOUND),
                     (K.IMAGE, K.OUTLINE), (K.OUTLINE, K.IMAGE), (K.CURVE, K.FLOAT), (K.FLOAT, K.CURVE), (K.GRADIENT, K.COLOR)):
            self.assertFalse(K.can_convert(a, b), (a, b))
            with self.assertRaises(K.NoConversion):
                K.convert(0, a, b)

    def test_same_kind_passes(self):
        for k in K.TABLE_KINDS + K.OWN_KINDS:
            self.assertTrue(K.can_convert(k, k))
        v = object()
        self.assertIs(K.convert(v, K.IMAGE, K.IMAGE), v)

    def test_every_listed_pair_is_there(self):
        want = {(a, b) for a in (K.INT, K.FLOAT, K.BOOL, K.MENU, K.VEC2, K.VEC3, K.COLOR, K.SOUND)
                for b in (K.INT, K.FLOAT, K.BOOL, K.MENU, K.VEC2, K.VEC3, K.COLOR, K.STRING) if a != b}
        want |= {(K.STRING, b) for b in (K.INT, K.FLOAT, K.BOOL, K.VEC2, K.VEC3, K.COLOR)}
        listed = (K.INT, K.FLOAT, K.BOOL, K.MENU, K.VEC2, K.VEC3, K.STRING)          # (列表: numbers, vectors and "1, 2, 3")
        want |= {(a, K.LIST) for a in listed} | {(K.LIST, b) for b in listed}
        self.assertEqual(set(K.pairs()), want)

    def test_list(self):
        self.assertEqual(self.conv(3, K.INT, K.LIST), [3.0])                           # (a number: a list of one)
        self.assertEqual(self.conv(True, K.BOOL, K.LIST), [1.0])
        self.assertEqual(self.conv([4.0, 5.0], K.LIST, K.FLOAT), 4.0)                  # (a list: its first)
        self.assertEqual(self.conv([4.6, 5.0], K.LIST, K.INT), 5)
        self.assertEqual(self.conv([], K.LIST, K.FLOAT), 0.0)
        self.assertIs(self.conv([0.7], K.LIST, K.BOOL), True)
        self.assertEqual(self.conv([1.0], K.LIST, K.MENU, Menu("a", "b")), "b")
        self.assertEqual(self.conv([1.0, 2.5, 3.0], K.LIST, K.STRING), "1, 2.5, 3")
        self.assertEqual(self.conv("1, 2.5 , x,4", K.STRING, K.LIST), [1.0, 2.5, 0.0, 4.0])
        self.assertEqual(self.conv("7 8 9", K.STRING, K.LIST), [7.0, 8.0, 9.0])
        self.assertEqual(self.conv("", K.STRING, K.LIST), [])
        self.assertEqual(self.conv([1.0, 2.0], K.VEC2, K.LIST), [1.0, 2.0])
        self.assertEqual(self.conv([1.0, 2.0, 3.0], K.VEC3, K.LIST), [1.0, 2.0, 3.0])
        self.assertEqual(self.conv([9.0], K.LIST, K.VEC3), [9.0, 0.0, 0.0])
        self.assertEqual(self.conv([1.0, 2.0, 3.0, 4.0], K.LIST, K.VEC2), [1.0, 2.0])
        for a, b in ((K.LIST, K.COLOR), (K.COLOR, K.LIST), (K.SOUND, K.LIST), (K.LIST, K.FONT), (K.LIST, K.IMAGE)):
            self.assertFalse(K.can_convert(a, b), (a, b))

    def test_values_out_of_range_pass(self):
        self.assertEqual(self.conv(5.0, K.FLOAT, K.COLOR), [5.0, 5.0, 5.0, 1.0])
        self.assertEqual(self.conv(-2.0, K.FLOAT, K.VEC3), [-2.0, -2.0, -2.0])


if __name__ == "__main__":
    unittest.main()
