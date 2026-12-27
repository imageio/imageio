"""Regression tests for the fuzz_read Atheris target.

Atheris is stubbed so these tests run in the regular suite, where a
fuzzing build is not available. ImageIO itself is imported normally so
the live invalid-input cases exercise the v3 reader.
"""

import importlib.util
import struct
import sys
import types
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pytest
from PIL import Image


@contextmanager
def _instrument_imports():
    yield


_fake_atheris = types.ModuleType("atheris")
_fake_atheris.instrument_imports = _instrument_imports
_fake_atheris.instrument_all = lambda: None
_fake_atheris.Setup = lambda *args, **kwargs: None
_fake_atheris.Fuzz = lambda: None
_saved_atheris = sys.modules.get("atheris")
sys.modules["atheris"] = _fake_atheris
try:
    _spec = importlib.util.spec_from_file_location(
        "fuzz_read_under_test", Path(__file__).with_name("fuzz_read.py")
    )
    fuzz_read = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(fuzz_read)
finally:
    if _saved_atheris is None:
        sys.modules.pop("atheris", None)
    else:
        sys.modules["atheris"] = _saved_atheris


def test_short_input_is_skipped():
    sentinel = types.SimpleNamespace(imread=Mock())
    with patch.object(fuzz_read, "iio", sentinel):
        fuzz_read.TestOneInput(b"short")
    sentinel.imread.assert_not_called()


def test_input_is_passed_through_as_bytes():
    sentinel = types.SimpleNamespace(imread=Mock())
    with patch.object(fuzz_read, "iio", sentinel):
        fuzz_read.TestOneInput(b"0123456789")
    sentinel.imread.assert_called_once_with(b"0123456789")


@pytest.mark.parametrize(
    "exc",
    [
        ValueError,
        RuntimeError,
        OSError,
        SyntaxError,
        IndexError,
        struct.error,
        Image.DecompressionBombError,
    ],
)
def test_known_invalid_input_exceptions_are_swallowed(exc):
    sentinel = types.SimpleNamespace(imread=Mock(side_effect=exc))
    with patch.object(fuzz_read, "iio", sentinel):
        fuzz_read.TestOneInput(b"0123456789")


def test_unexpected_exception_is_not_suppressed():
    sentinel = types.SimpleNamespace(imread=Mock(side_effect=AssertionError))
    with patch.object(fuzz_read, "iio", sentinel):
        with pytest.raises(AssertionError):
            fuzz_read.TestOneInput(b"0123456789")


@pytest.mark.parametrize(
    "data",
    [
        b"0123456789",
        b"not-an-image!!!!",
        b"%PDF-1.4\n%",
        b"BMXXXXXXXXXXXX",
        b"\xff\xd8\xffXXXXXXX",
        b"[123456789]",
        b"\x89PNG\r\n\x1a\nXX",
        (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x01\x86\xa0\x00\x01\x86\xa0"
            b"\x08\x02\x00\x00\x00'0\x9c\x9f\x00\x00\x00\x0bIDATx\x9cc``\x00\x00"
            b"\x00\x03\x00\x01\xb8\xad:c\x00\x00\x00\x00IEND\xaeB`\x82"
        ),
    ],
)
def test_live_invalid_input_does_not_escape(data):
    fuzz_read.TestOneInput(data)


def test_valid_png_is_read():
    buffer = BytesIO()
    Image.fromarray(np.zeros((8, 8), dtype=np.uint8)).save(buffer, format="PNG")
    # Call imread directly: TestOneInput swallows read failures, so a valid
    # PNG regression would otherwise leave this test green.
    image = fuzz_read.iio.imread(buffer.getvalue())
    assert image.shape == (8, 8)
    assert np.all(image == 0)


def test_main_instruments_all_before_setup():
    calls = []
    with (
        patch.object(
            fuzz_read.atheris,
            "instrument_all",
            lambda: calls.append("instrument_all"),
        ),
        patch.object(
            fuzz_read.atheris,
            "Setup",
            lambda *args, **kwargs: calls.append(
                ("Setup", kwargs.get("enable_python_coverage"))
            ),
        ),
        patch.object(fuzz_read.atheris, "Fuzz", lambda: calls.append("Fuzz")),
    ):
        fuzz_read.main()
    assert calls == ["instrument_all", ("Setup", True), "Fuzz"]
