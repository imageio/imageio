#!/usr/bin/python3
import struct
import sys

import atheris  # type: ignore

with atheris.instrument_imports():
    import imageio.v3 as iio


def TestOneInput(data):
    # Inputs shorter than any image header are not useful fuzz cases.
    if len(data) < 10:
        return
    try:
        iio.imread(data)
    except (ValueError, RuntimeError, struct.error):
        # Known invalid-input failures from ImageIO and its plugins
        # (e.g. Pillow raising struct.error on a truncated header).
        # Unexpected exceptions must escape so Atheris reports them.
        pass


def main():
    atheris.Setup(sys.argv, TestOneInput, enable_python_coverage=True)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
