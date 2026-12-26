"""A test never reaches the user's own settings, however it is started (tests/apart.py). On 2026-12-26 test files started as plain
files (`python tests/test_x.py`) wrote into them: the list of recent projects was gone."""
import ast
import glob
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tests  # noqa: E402,F401
from tests import apart  # noqa: E402
FOLDERS = ("DocumentsLocation", "AppDataLocation", "AppLocalDataLocation", "GenericDataLocation", "CacheLocation", "GenericCacheLocation",
           "ConfigLocation", "GenericConfigLocation", "MoviesLocation", "PicturesLocation", "MusicLocation", "DownloadLocation", "DesktopLocation", "HomeLocation")
from PySide6.QtCore import QSettings, QStandardPaths  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
PROGRAMS = (("KiaseCut", "KiaseCut"), ("KiaseDesign", "KiaseDesign"), ("KiaseCut", "KiaseLive"), ("tesetoa", "tesetoa"))


def plain(path):
    return os.path.normcase(os.path.realpath(path))


class HereTests(unittest.TestCase):
    def test_the_settings_are_in_the_tests_own_home(self):
        home = plain(os.environ[apart.HOME])
        for pair in PROGRAMS:
            with self.subTest(pair):
                place = QSettings(*pair).fileName()
                self.assertFalse(apart.is_real(QSettings(*pair)), place)
                self.assertTrue(plain(place).startswith(home), place)
        for name in FOLDERS:
            with self.subTest(name):
                place = QStandardPaths.writableLocation(getattr(QStandardPaths, name))
                self.assertTrue(plain(place).startswith(home), place)
        self.assertTrue(plain(os.path.expanduser("~")).startswith(home))
        for name in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
            self.assertTrue(plain(os.environ[name]).startswith(home), name)

    def test_the_windows_caches_are_there_too(self):
        """A project's cache and what is not saved yet: a test's window trimmed the user's, by a limit that was not theirs."""
        from kiasecut.ui.main_window import MainWindow
        home = plain(os.environ[apart.HOME])
        self.assertTrue(plain(MainWindow.default_cache_base(None)).startswith(home))
        self.assertTrue(plain(MainWindow.cache_dir(types.SimpleNamespace(root=None, proj=None))).startswith(home))

    def test_what_the_system_itself_has_is_still_found(self):
        self.assertTrue(os.path.isdir(QStandardPaths.writableLocation(QStandardPaths.TempLocation)))
        if os.name == "nt":
            self.assertEqual(os.path.basename(QStandardPaths.writableLocation(QStandardPaths.FontsLocation)).lower(), "fonts")

    def test_what_is_written_is_read_again(self):
        QSettings("KiaseCut", "OwnHomeTest").setValue("a/b", ["x", "y"])
        st = QSettings("KiaseCut", "OwnHomeTest")
        self.assertEqual(st.value("a/b"), ["x", "y"])
        st.clear()

    def test_opening_the_users_own_settings_is_an_error(self):
        with self.assertRaises(apart.RealSettings):
            if os.name == "nt":
                QSettings(QSettings.NativeFormat, QSettings.UserScope, "KiaseCut", "KiaseCut")
            else:
                QSettings(os.path.join(apart.real_folders()[0], "KiaseCut", "KiaseCut.conf"), QSettings.IniFormat)

    def test_a_home_that_is_the_users_own_is_refused(self):
        with mock.patch.dict(os.environ, {apart.HOME: apart.real_home()}), self.assertRaises(apart.RealSettings):
            apart.isolate()


class StartedTests(unittest.TestCase):
    """Every way of starting a test file, from an environment that knows nothing of the tests' home."""

    @staticmethod
    def start(cmd, cwd, user, **more):
        """(The user may have set the folders of the desktop's rules, too: those are no less theirs.) more: other variables, None: not set."""
        env = {k: v for k, v in os.environ.items() if k not in apart.environment("x")}
        env.update({f"XDG_{k}_HOME": os.path.join(user, k.lower()) for k in ("CONFIG", "CACHE", "DATA", "STATE")})
        env.update(apart.real_profile(), HOME=user, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
        env.update(more)
        env = {k: v for k, v in env.items() if v is not None}
        return subprocess.run([sys.executable, *cmd], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)

    def places(self, *cmd, cwd=ROOT):
        """{what: where} the probe says, started with cmd."""
        with tempfile.TemporaryDirectory() as user:           # (stands for the user's own home where a variable says where that is)
            run = self.start(cmd, cwd, user)
            said = dict(line.split(" ", 2)[1:] for line in run.stdout.splitlines() if line.startswith("PLACE "))
            self.assertEqual(len(said), 7 + 2 * (len(FOLDERS) + 5), run.stdout + run.stderr)
            for what, where in said.items():
                self.assertIn(apart.PREFIX, where, f"{cmd}: {what} is not in a home of the tests' own")
                self.assertFalse(plain(where).startswith(plain(user)), f"{cmd}: {what}")
            return said

    def test_as_a_plain_file(self):
        self.places(os.path.join("tests", "home_probe.py"))

    def test_as_a_plain_file_from_its_folder(self):
        self.places("home_probe.py", cwd=TESTS)

    def test_by_unittest(self):
        self.places("-m", "unittest", "tests.home_probe")

    def test_by_unittest_from_the_folder(self):
        self.places("-m", "unittest", "home_probe", cwd=TESTS)

    def test_imported_by_a_script_that_is_somewhere_else(self):
        self.places("-c", "import sys; sys.path.insert(0, 'tests'); import home_probe")

    ASK = "print('PLACE', QSettings('KiaseCut', 'KiaseCut').fileName(), os.path.expanduser('~'), flush=True)"

    def test_told_only_where_the_home_is(self):
        """KIASECUT_TEST_HOME without the variables that go with it: they are the user's still, and are changed as well."""
        with tempfile.TemporaryDirectory() as user, tempfile.TemporaryDirectory(prefix=apart.PREFIX) as home:
            run = self.start(["-c", "import os, tests; from PySide6.QtCore import QSettings; print(os.environ['HOME']); " + self.ASK], ROOT, user, **{apart.HOME: home})
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue(plain(run.stdout.splitlines()[0]).startswith(plain(home)), run.stdout)
            self.assertNotIn(plain(user), plain(run.stdout))

    def test_a_process_a_test_starts_may_have_folders_of_its_own(self):
        with tempfile.TemporaryDirectory() as own:
            env = dict(os.environ, HOME=own, XDG_CONFIG_HOME=os.path.join(own, "settings"))
            run = subprocess.run([sys.executable, "-c", "import os, tests; from PySide6.QtCore import QSettings; print(os.environ['HOME']); " + self.ASK],
                                 cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(plain(run.stdout.splitlines()[0]), plain(own))

    @unittest.skipIf(os.name == "nt", "the settings are in the registry there, wherever the variables lead")
    def test_settings_qt_was_asked_for_too_early_are_noticed(self):
        """Qt remembers where they are from the first time on: an error, also when the user keeps them somewhere else than ~/.config."""
        early = ["-c", "import os; from PySide6.QtCore import QSettings; QSettings('a', 'b').fileName(); import tests; " + self.ASK]
        for more in ({}, {"XDG_CONFIG_HOME": None}):
            with self.subTest(more), tempfile.TemporaryDirectory() as user:
                run = self.start(early, ROOT, user, **more)
                self.assertNotIn("PLACE", run.stdout)
                self.assertIn("RealSettings", run.stderr)

    def test_the_folder_goes_with_the_process(self):
        said = self.places(os.path.join("tests", "home_probe.py"))
        self.assertFalse(os.path.exists(said["DocumentsLocation"].split("/Documents")[0]))

    def test_the_program_itself_has_the_users_settings(self):
        """Started by anything but a test it is not held. (Only the name of the place is asked.)"""
        with tempfile.TemporaryDirectory() as user:
            run = self.start(["-c", "import sys, kiasecut; from PySide6.QtCore import QSettings; "
                                    "print(QSettings('KiaseCut', 'KiaseCut').fileName(), 'tests' in sys.modules)"], ROOT, user)
            place, held = run.stdout.strip().rsplit(" ", 1)
            self.assertEqual(held, "False", run.stderr)
            # ... also from inside this folder, where the names of what no file holds ("<string>", "<frozen importlib>") seem to be files of it
            script = os.path.join(user, "start.py")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(f"import sys\nsys.path.insert(0, {ROOT!r})\nimport kiasecut\nprint('tests' in sys.modules)\n")
            for cmd in ([script], ["-c", f"import sys; sys.path.insert(0, {ROOT!r}); import kiasecut; print('tests' in sys.modules)"]):
                self.assertEqual(self.start(cmd, TESTS, user).stdout.strip(), "False", cmd[0])
            self.assertNotIn(apart.PREFIX, place)
            self.assertTrue("HKEY_CURRENT_USER" in place if os.name == "nt" else plain(place).startswith(plain(user)), place)


class ToolTests(unittest.TestCase):
    """The programs of tools/ that open one of the windows are held as a test is, or bring a home of their own (benchhome.py)."""

    @staticmethod
    def opens(tree):
        return any(isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("MainWindow", "DesignWindow", "LiveWindow", "QSettings")
                   for n in ast.walk(tree))

    @staticmethod
    def held(tree):
        """Whether it imports the tests' home, or benchhome, before anything of Qt or the program."""
        for n in (n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            if any(x.split(".")[0] in ("tests", "benchhome", "mltbench") for x in names):
                return True
        return False

    def test_every_one(self):
        seen = 0
        for path in sorted(glob.glob(os.path.join(ROOT, "tools", "*.py"))):
            with open(path, encoding="utf-8") as f:
                source = f.read()
            tree = ast.parse(source)
            if not self.opens(tree):
                continue
            seen += 1
            with self.subTest(os.path.basename(path)):
                self.assertTrue(self.held(tree), "put `import tests` before the first import of Qt or of the program")
                if "benchhome" not in source:
                    self.assertEqual(SourceTests.too_early(source), [])
        self.assertGreater(seen, 15)


class SourceTests(unittest.TestCase):
    """The program's import puts the tests' home in place, so a file that touches the settings before that has to `import tests` first."""

    @staticmethod
    def too_early(source):
        """The lines of a test file that open settings, or set a folder the home sets, before anything put the home in place."""
        found = []
        for node in ast.parse(source).body:
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            if any(n.split(".")[0] in ("tests", "kiasecut", "kiasedesign", "kiaselive") for n in names):
                return found
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                continue                               # (run later)
            for n in ast.walk(node):
                if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "QSettings":
                    found.append(n.lineno)
                if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and isinstance(n.slice, ast.Constant) \
                        and n.slice.value in apart.environment("x"):
                    found.append(n.lineno)
        return found

    def test_no_file_touches_the_settings_before_the_home_is_there(self):
        for path in sorted(glob.glob(os.path.join(TESTS, "*.py"))):
            with open(path, encoding="utf-8") as f:
                self.assertEqual(self.too_early(f.read()), [], f"{os.path.basename(path)}: put `import tests` before these lines")

    def test_the_check_sees_them(self):
        self.assertEqual(self.too_early("from PySide6.QtCore import QSettings\nQSettings('a', 'b').setValue('c', 1)\nimport kiasecut\n"), [2])
        self.assertEqual(self.too_early("import os\nos.environ['HOME'] = 'x'\nfrom kiasecut import fx\n"), [2])
        self.assertEqual(self.too_early("import tests\nfrom PySide6.QtCore import QSettings\nQSettings('a', 'b')\n"), [])


if __name__ == "__main__":
    unittest.main()
