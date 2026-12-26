"""Regression tests for the fuzz_read Atheris target.

The target is loaded with stub ``atheris`` and ``imageio.v3`` modules so
these tests run in the regular test suite, where neither Atheris nor a
fuzzing build is available. ``sys.modules`` is restored afterwards so
the stubs cannot leak into other tests.
"""

import importlib.util
import struct
import sys
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


def _load_fuzz_read():
    @contextmanager
    def instrument_imports():
        yield

    fake_atheris = types.ModuleType("atheris")
    fake_atheris.instrument_imports = instrument_imports

    fake_imageio = types.ModuleType("imageio")
    fake_v3 = types.ModuleType("imageio.v3")
    fake_v3.imread = Mock()
    fake_imageio.v3 = fake_v3

    stubs = {"atheris": fake_atheris, "imageio": fake_imageio, "imageio.v3": fake_v3}
    saved = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location(
            "fuzz_read_under_test", Path(__file__).with_name("fuzz_read.py")
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for name, original in saved.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original
    return module


fuzz_read = _load_fuzz_read()


class FuzzReadTest(unittest.TestCase):
    def test_short_input_is_skipped(self):
        sentinel = SimpleNamespace(imread=Mock())
        with patch.object(fuzz_read, "iio", sentinel):
            fuzz_read.TestOneInput(b"short")
        sentinel.imread.assert_not_called()

    def test_input_is_passed_through_as_bytes(self):
        sentinel = SimpleNamespace(imread=Mock())
        with patch.object(fuzz_read, "iio", sentinel):
            fuzz_read.TestOneInput(b"0123456789")
        sentinel.imread.assert_called_once_with(b"0123456789")

    def test_known_invalid_input_exceptions_are_swallowed(self):
        for exc in (ValueError, RuntimeError, struct.error):
            with self.subTest(exc=exc):
                sentinel = SimpleNamespace(imread=Mock(side_effect=exc))
                with patch.object(fuzz_read, "iio", sentinel):
                    fuzz_read.TestOneInput(b"0123456789")

    def test_unexpected_exception_is_not_suppressed(self):
        sentinel = SimpleNamespace(imread=Mock(side_effect=AssertionError))
        with patch.object(fuzz_read, "iio", sentinel):
            with self.assertRaises(AssertionError):
                fuzz_read.TestOneInput(b"0123456789")


if __name__ == "__main__":
    unittest.main()
