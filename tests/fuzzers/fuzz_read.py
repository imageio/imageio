"""Atheris fuzz target for ImageIO reads.

Malformed inputs are expected during fuzzing and must not terminate the
target. Unexpected exceptions still escape so Atheris can report them.
"""

import struct
import sys

import atheris  # type: ignore

with atheris.instrument_imports():
    from PIL import Image
    import imageio.v3 as iio


def TestOneInput(data):
    # Inputs shorter than any image header are not useful fuzz cases.
    if len(data) < 10:
        return
    try:
        iio.imread(data)
    except (
        ValueError,
        RuntimeError,
        OSError,
        SyntaxError,
        IndexError,
        struct.error,
        Image.DecompressionBombError,
    ):
        # Known invalid-input failures from ImageIO and its plugins.
        # v3 reports a missing backend as OSError; v2 used ValueError.
        # Pillow can raise struct.error or SyntaxError on truncated headers
        # and DecompressionBombError when a header claims huge dimensions.
        # PyAV can raise IndexError when a container has no video stream.
        # Unexpected exceptions must escape so Atheris reports them.
        pass


def main():
    # instrument_imports covers the libraries imported above. instrument_all
    # instruments TestOneInput and any modules that were already loaded.
    atheris.instrument_all()
    atheris.Setup(sys.argv, TestOneInput, enable_python_coverage=True)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
