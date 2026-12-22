"""ortc.py: onnxruntime through its C library (Android has no Python package of it) answers as the package does, and AI 去背 takes it
when there is no package; Microsoft's usage events are off either way."""
import glob
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kiasecut import matting, ortc  # noqa: E402

os.environ["ORT_DISABLE_TELEMETRY"] = "1"
try:
    import onnxruntime
    from onnxruntime.datasets import get_example
    HERE = os.path.join(os.path.dirname(onnxruntime.__file__), "capi")
    LIBRARY = next(iter(glob.glob(os.path.join(HERE, "onnxruntime.dll")) + glob.glob(os.path.join(HERE, "libonnxruntime.*"))), None)
except ImportError:
    onnxruntime = LIBRARY = None


class NoLibrary(unittest.TestCase):
    def setUp(self):
        for name, value in (("_lib", None), ("_failed", None)):
            patch = mock.patch.object(ortc, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_without_the_file_it_says_so(self):
        with mock.patch.dict(os.environ, {"KIASECUT_ONNXRUNTIME": os.path.join(os.path.dirname(__file__), "no such library.so")}):
            self.assertFalse(ortc.available())
            with self.assertRaises(ortc.OrtError):
                ortc.InferenceSession("x.onnx")

    def test_matting_does_without_either(self):
        with mock.patch.dict(os.environ, {"KIASECUT_ONNXRUNTIME": ""}), mock.patch.dict(sys.modules, {"onnxruntime": None}), \
                mock.patch.object(ortc, "_names", lambda: []):
            self.assertFalse(matting.available())


class Telemetry(unittest.TestCase):
    def test_it_is_off_before_the_library_is_loaded(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("ORT_DISABLE_TELEMETRY", None)
            matting.runtime()
            self.assertEqual(os.environ.get("ORT_DISABLE_TELEMETRY"), "1")

    def test_the_package_is_told_too(self):
        """The Windows package does not know the variable: its events are stopped by the call only."""
        package = mock.Mock()
        with mock.patch.dict(os.environ), mock.patch.dict(sys.modules, {"onnxruntime": package}):
            self.assertIs(matting.runtime(), package)
        package.disable_telemetry_events.assert_called_with()

    @unittest.skipUnless(LIBRARY, "no onnxruntime package")
    def test_the_package_has_the_call(self):
        self.assertTrue(callable(onnxruntime.disable_telemetry_events))
        self.assertIs(matting.runtime(), onnxruntime)


@unittest.skipUnless(LIBRARY, "no onnxruntime package with a library of its own")
class SameAsThePackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = mock.patch.dict(os.environ, {"KIASECUT_ONNXRUNTIME": LIBRARY})
        cls.env.start()
        ortc._lib = ortc._failed = None

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()

    def both(self, name, make):
        path = get_example(name)
        ref = onnxruntime.InferenceSession(path, providers=["CPUExecutionProvider"])
        so = ortc.SessionOptions()
        so.intra_op_num_threads = 2
        so.enable_cpu_mem_arena = so.enable_mem_pattern = False
        so.add_session_config_entry("session.intra_op.allow_spinning", "0")
        ours = ortc.InferenceSession(path, so)
        feeds = {i.name: make([d if isinstance(d, int) else 3 for d in i.shape]) for i in ref.get_inputs()}
        return ref, ours, feeds

    def test_the_answers_are_the_same(self):
        rng = np.random.default_rng(1)
        for name in ("sigmoid.onnx", "mul_1.onnx"):
            ref, ours, feeds = self.both(name, lambda shape: rng.random(shape, np.float32))
            want, got = ref.run(None, feeds), ours.run(None, feeds)
            self.assertEqual(len(want), len(got))
            for a, b in zip(want, got):
                self.assertEqual((a.shape, a.dtype), (b.shape, b.dtype))
                np.testing.assert_array_equal(a, b)

    def test_an_output_is_asked_for_by_name_and_an_array_need_not_lie_in_a_row(self):
        ref, ours, feeds = self.both("sigmoid.onnx", lambda shape: np.random.default_rng(2).random(shape[::-1], np.float32).T)
        name = ref.get_outputs()[0].name
        np.testing.assert_array_equal(ref.run([name], feeds)[0], ours.run([name], feeds)[0])

    def test_wrong_input_is_an_error_with_words_not_a_crash(self):
        _ref, ours, feeds = self.both("sigmoid.onnx", lambda shape: np.zeros(shape, np.float32))
        key = next(iter(feeds))
        with self.assertRaises(ortc.OrtError) as e:
            ours.run(None, {key: np.zeros((1, 1), np.float32)})
        self.assertTrue(str(e.exception))
        with self.assertRaises(ortc.OrtError):
            ours.run(None, {key: np.zeros((1, 1), "U4")})
        with self.assertRaises(ortc.OrtError):
            ortc.InferenceSession(__file__)
        self.assertEqual(ortc.__version__, onnxruntime.__version__)

    def test_matting_takes_it_when_there_is_no_package(self):
        with mock.patch.dict(sys.modules, {"onnxruntime": None}):
            self.assertIs(matting.runtime(), ortc)


if __name__ == "__main__":
    unittest.main()
