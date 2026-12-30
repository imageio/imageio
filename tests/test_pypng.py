import numpy as np
import pytest

import imageio.v3 as iio

png = pytest.importorskip("png", reason="pypng is not installed")


def test_pypng_write_read_roundtrip_bytes():
    img = (np.random.RandomState(0).rand(16, 8, 3) * 255).astype(np.uint8)

    encoded = iio.imwrite("<bytes>", img, extension=".png", plugin="pypng")
    assert isinstance(encoded, (bytes, bytearray))

    decoded = iio.imread(encoded, extension=".png", plugin="pypng")
    assert decoded.shape == img.shape
    assert decoded.dtype == np.uint8
    assert np.array_equal(decoded, img)


def test_pypng_read_gray_and_rgba(tmp_path):
    gray = (np.arange(64, dtype=np.uint8).reshape(8, 8))
    rgba = np.zeros((8, 8, 4), dtype=np.uint8)
    rgba[..., 0] = 10
    rgba[..., 1] = 20
    rgba[..., 2] = 30
    rgba[..., 3] = 255

    gray_path = tmp_path / "gray.png"
    rgba_path = tmp_path / "rgba.png"
    iio.imwrite(gray_path, gray, plugin="pypng")
    iio.imwrite(rgba_path, rgba, plugin="pypng")

    gray_read = iio.imread(gray_path, plugin="pypng")
    rgba_read = iio.imread(rgba_path, plugin="pypng")

    assert gray_read.shape == (8, 8)
    assert np.array_equal(gray_read, gray)
    assert rgba_read.shape == (8, 8, 4)
    assert np.array_equal(rgba_read, rgba)


def test_pypng_16bit_roundtrip():
    img = (np.arange(32 * 16, dtype=np.uint16).reshape(16, 32) * 3)

    encoded = iio.imwrite("<bytes>", img, extension=".png", plugin="pypng")
    decoded = iio.imread(encoded, extension=".png", plugin="pypng")

    assert decoded.dtype == np.uint16
    assert np.array_equal(decoded, img)


def test_pypng_properties_and_metadata():
    img = np.zeros((5, 6, 3), dtype=np.uint8)
    encoded = iio.imwrite("<bytes>", img, extension=".png", plugin="pypng")

    props = iio.improps(encoded, extension=".png", plugin="pypng")
    meta = iio.immeta(encoded, extension=".png", plugin="pypng")

    assert props.shape == (5, 6, 3)
    assert props.dtype == np.uint8
    assert props.n_images is None
    assert meta["bitdepth"] == 8
    assert meta["greyscale"] is False
    assert meta["alpha"] is False
