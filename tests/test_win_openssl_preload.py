"""Windows engine: Kdenlive's OpenSSL DLLs load before Python's hashlib can load its own copy of the same
file name (mltlib.preload_openssl). Runs anywhere: Windows is faked (sys.platform, ctypes.WinDLL) only
around the preload call, so the rest of the import is the real one of this platform."""
import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from kiasecut import mltlib  # noqa: E402


def fake_kdenlive(root, names=("libmlt-7.dll", "libcrypto-3-x64.dll", "libssl-3-x64.dll", "libssl-1_1.dll")):
    os.makedirs(os.path.join(root, "bin"))
    for name in names:
        open(os.path.join(root, "bin", name), "wb").close()


class PreloadTest(unittest.TestCase):
    def test_nothing_happens_off_windows(self):
        with mock.patch.object(mltlib.sys, "platform", "linux"), \
                mock.patch.object(mltlib.C, "WinDLL", create=True) as windll:       # (on Windows too: another system is faked)
            self.assertEqual(mltlib.preload_openssl(), [])
        windll.assert_not_called()

    def test_windows_loads_crypto_then_ssl_by_full_path(self):
        with tempfile.TemporaryDirectory() as root:
            fake_kdenlive(root)
            with mock.patch.dict(os.environ, {"KIASECUT_MLT": root}), \
                    mock.patch.object(mltlib.sys, "platform", "win32"), \
                    mock.patch.object(mltlib.C, "WinDLL", create=True) as windll:
                got = mltlib.preload_openssl()
            names = [os.path.basename(c.args[0]) for c in windll.call_args_list]
            self.assertEqual(names, ["libcrypto-3-x64.dll", "libssl-3-x64.dll"])     # no OpenSSL 1.1
            self.assertTrue(all(os.path.isabs(c.args[0]) for c in windll.call_args_list))
            self.assertEqual([os.path.basename(p) for p in got], names)

    def test_missing_files_and_failures_are_quiet(self):
        with tempfile.TemporaryDirectory() as root:
            fake_kdenlive(root, names=("libmlt-7.dll", "libcrypto-3-x64.dll", "libssl-3-x64.dll"))
            err = io.StringIO()
            with mock.patch.dict(os.environ, {"KIASECUT_MLT": root}), \
                    mock.patch.object(mltlib.sys, "platform", "win32"), \
                    mock.patch.object(mltlib.C, "WinDLL", create=True, side_effect=OSError("bad")), \
                    contextlib.redirect_stderr(err):
                self.assertEqual(mltlib.preload_openssl(), [])
            self.assertIn("could not preload", err.getvalue())
        with tempfile.TemporaryDirectory() as root:                 # Shotcut-like: no OpenSSL there
            fake_kdenlive(root, names=("libmlt-7.dll",))
            with mock.patch.dict(os.environ, {"KIASECUT_MLT": root}), \
                    mock.patch.object(mltlib.sys, "platform", "win32"), \
                    mock.patch.object(mltlib.C, "WinDLL", create=True) as windll:
                self.assertEqual(mltlib.preload_openssl(), [])
            windll.assert_not_called()
        with mock.patch.dict(os.environ, {"KIASECUT_MLT": os.path.join(ROOT, "no-such-folder")}), \
                mock.patch.object(mltlib, "locate", side_effect=RuntimeError("no MLT")), \
                mock.patch.object(mltlib.sys, "platform", "win32"):       # (locate: a real Windows with Kdenlive installed finds that one)
            self.assertEqual(mltlib.preload_openssl(), [])                 # no MLT: the engine says so later


# Fresh process: fake Windows only during the preload, then import the engine for real.
PROBE = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, ROOT)
    from kiasecut import mltlib
    calls, seen = [], {}
    real = mltlib.preload_openssl
    def probe():
        seen["hashlib_loaded"] = [m for m in ("_hashlib", "_ssl", "hashlib", "secrets") if m in sys.modules]
        mltlib.C.WinDLL = lambda path: calls.append(path)
        sys.platform = "win32"
        try:
            return real()
        finally:
            sys.platform = PLATFORM
    mltlib.preload_openssl = probe
    IMPORTS
    print(json.dumps({"calls": calls, "seen": seen}))
""")


class EngineImportOrderTest(unittest.TestCase):
    def run_probe(self, imports):
        with tempfile.TemporaryDirectory() as root:
            fake_kdenlive(root)
            code = PROBE.replace("IMPORTS", imports).replace("ROOT", repr(ROOT)).replace("PLATFORM", repr(sys.platform))
            env = dict(os.environ, KIASECUT_MLT=root, PYTHONDONTWRITEBYTECODE="1")
            out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                                 timeout=60, cwd=root)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_engine_preloads_before_hashlib(self):
        got = self.run_probe("import kiasecut.engine")
        self.assertEqual([os.path.basename(p) for p in got["calls"]], ["libcrypto-3-x64.dll", "libssl-3-x64.dll"])
        self.assertEqual(got["seen"]["hashlib_loaded"], [])

    def test_engine_imports_on_this_platform(self):
        out = subprocess.run([sys.executable, "-c", "import kiasecut.engine as e; print(e.Engine.__name__)"],
                             capture_output=True, text=True, cwd=ROOT, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "Engine")

    def test_built_engine_entry_preloads_before_multiprocessing(self):
        """packaging/engine_entry.py (the frozen kiasecut-engine.exe): the preload is its first statement after
        importing mltlib, before multiprocessing / runpy."""
        with open(os.path.join(ROOT, "packaging", "engine_entry.py"), encoding="utf-8") as f:
            body = [n for n in ast.parse(f.read()).body if not isinstance(n, ast.Expr) or not isinstance(
                n.value, ast.Constant)]
        self.assertIsInstance(body[0], ast.ImportFrom)
        self.assertEqual(ast.unparse(body[1]), "mltlib.preload_openssl()")
        later = {a.name for n in body[2:] if isinstance(n, ast.Import) for a in n.names}
        self.assertLessEqual({"multiprocessing", "runpy"}, later)


if __name__ == "__main__":
    unittest.main()
