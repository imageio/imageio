import imageio.v3 as iio
import numpy as np
import pytest

pytest.importorskip("imageio.plugins.openimageio")
import OpenImageIO as oiio  # noqa: E402


@pytest.fixture()
def rgb_image():
    return (np.arange(3 * 4 * 3, dtype=np.uint8) * 5).reshape(3, 4, 3)


def test_basic_reading(test_images):
    img_expected = iio.imread(test_images / "chelsea.png")
    img = iio.imread(test_images / "chelsea.png", plugin="openimageio")

    assert img.shape == (300, 451, 3)
    assert img.dtype == np.uint8
    assert np.allclose(img, img_expected)


def test_bytes_reading_and_writing(rgb_image):
    encoded = iio.imwrite("<bytes>", rgb_image, plugin="openimageio", extension=".png")
    assert isinstance(encoded, bytes)

    img = iio.imread(encoded, plugin="openimageio")
    assert img.shape == rgb_image.shape
    assert np.array_equal(img, rgb_image)


@pytest.mark.parametrize(
    "extension,dtype",
    [
        (".png", np.uint8),
        (".tiff", np.uint16),
        (".ppm", np.uint8),
        (".tga", np.uint8),
        (".sgi", np.uint8),
    ],
)
def test_lossless_roundtrips(tmp_path, extension, dtype):
    img = (np.arange(3 * 4 * 3) % 251).astype(dtype).reshape(3, 4, 3)
    filename = tmp_path / f"test{extension}"

    iio.imwrite(filename, img, plugin="openimageio")
    result = iio.imread(filename, plugin="openimageio")

    assert result.shape == img.shape
    assert result.dtype == img.dtype
    assert np.array_equal(result, img)


@pytest.mark.parametrize(
    "extension,dtype",
    [
        (".exr", np.float32),
        (".exr", np.float16),
        (".pfm", np.float32),
        (".dpx", np.uint16),
    ],
)
def test_vfx_roundtrips(tmp_path, extension, dtype):
    rng = np.random.default_rng(42)
    if np.dtype(dtype).kind == "f":
        img = rng.random((4, 5, 3)).astype(dtype)
    else:
        img = rng.integers(0, 1000, (4, 5, 3)).astype(dtype)
    filename = tmp_path / f"test{extension}"

    iio.imwrite(filename, img, plugin="openimageio")
    result = iio.imread(filename, plugin="openimageio")

    assert result.shape == img.shape
    assert result.dtype == img.dtype
    assert np.allclose(result, img)


def test_grayscale_has_no_channel_axis(tmp_path):
    img = np.arange(12, dtype=np.uint8).reshape(3, 4)
    filename = tmp_path / "gray.png"

    iio.imwrite(filename, img, plugin="openimageio")
    result = iio.imread(filename, plugin="openimageio")

    assert result.shape == (3, 4)
    assert result.dtype == np.uint8
    assert np.array_equal(result, img)

    props = iio.improps(filename, plugin="openimageio")
    assert props.shape == (3, 4)
    assert props.dtype == np.uint8
    assert props.is_batch is False


def test_format_conversion(tmp_path, rgb_image):
    filename = tmp_path / "test.exr"
    img = rgb_image.astype(np.float32) / 255.0
    iio.imwrite(filename, img, plugin="openimageio")

    result = iio.imread(filename, plugin="openimageio", format=np.uint8)
    assert result.dtype == np.uint8
    assert np.allclose(result, rgb_image, atol=1)

    result = iio.imread(filename, plugin="openimageio", format="uint8")
    assert result.dtype == np.uint8

    result = iio.imread(
        filename, plugin="openimageio", format=oiio.TypeDesc(oiio.UINT8)
    )
    assert result.dtype == np.uint8

    with pytest.raises(ValueError):
        iio.imread(filename, plugin="openimageio", format="not-a-format")


def test_multi_subimage(tmp_path):
    batch = np.stack(
        [
            np.full((3, 4, 3), 10, dtype=np.uint8),
            np.full((3, 4, 3), 20, dtype=np.uint8),
        ]
    )
    filename = tmp_path / "multi.tiff"

    iio.imwrite(filename, batch, plugin="openimageio", is_batch=True)

    result = iio.imread(filename, plugin="openimageio")
    assert result.shape == (2, 3, 4, 3)
    assert np.array_equal(result, batch)

    img = iio.imread(filename, plugin="openimageio", index=1)
    assert np.array_equal(img, batch[1])

    img = iio.imread(filename, plugin="openimageio", index=-1)
    assert np.array_equal(img, batch[1])

    images = list(iio.imiter(filename, plugin="openimageio"))
    assert len(images) == 2
    assert np.array_equal(images[0], batch[0])
    assert np.array_equal(images[1], batch[1])

    with pytest.raises(ValueError):
        iio.imread(filename, plugin="openimageio", index=2)


def test_multi_subimage_list_write(tmp_path):
    images = [
        np.ones((3, 4, 3), dtype=np.float32),
        np.full((3, 4, 3), 2, dtype=np.float32),
    ]
    filename = tmp_path / "multi.exr"

    iio.imwrite(filename, images, plugin="openimageio")
    result = iio.imread(filename, plugin="openimageio")

    assert result.shape == (2, 3, 4, 3)
    assert np.allclose(result, np.stack(images))


def test_batch_write_requires_multiimage_support(tmp_path, rgb_image):
    batch = np.stack([rgb_image, rgb_image])
    filename = tmp_path / "test.png"

    with pytest.raises(ValueError, match="multiple subimages"):
        iio.imwrite(filename, batch, plugin="openimageio", is_batch=True)


def test_properties(tmp_path, rgb_image):
    filename = tmp_path / "test.png"
    iio.imwrite(filename, rgb_image, plugin="openimageio")

    props = iio.improps(filename, plugin="openimageio")
    assert props.shape == (3, 4, 3)
    assert props.dtype == np.uint8
    assert props.n_images is None
    assert props.is_batch is False

    batch = np.stack([rgb_image, rgb_image])
    filename = tmp_path / "multi.tiff"
    iio.imwrite(filename, batch, plugin="openimageio", is_batch=True)

    props = iio.improps(filename, plugin="openimageio", index=...)
    assert props.shape == (2, 3, 4, 3)
    assert props.dtype == np.uint8
    assert props.n_images == 2
    assert props.is_batch is True

    props = iio.improps(filename, plugin="openimageio", index=0)
    assert props.shape == (3, 4, 3)
    assert props.n_images is None
    assert props.is_batch is False


def test_metadata_and_write_metadata(tmp_path, rgb_image):
    filename = tmp_path / "test.exr"
    img = rgb_image.astype(np.float32)
    iio.imwrite(filename, img, plugin="openimageio", metadata={"compression": "zip"})

    metadata = iio.immeta(filename, plugin="openimageio")
    assert metadata["compression"] == "zip"
    assert metadata["format"] == "openexr"
    assert metadata["width"] == 4
    assert metadata["height"] == 3
    assert metadata["n_channels"] == 3
    assert metadata["channel_names"] == ("R", "G", "B")


def test_auto_detection_by_extension(tmp_path):
    filename = tmp_path / "test.rla"
    img = np.arange(60, dtype=np.float32).reshape(4, 5, 3)
    iio.imwrite(filename, img, plugin="openimageio")

    # .rla is only registered for the OpenImageIO plugin, so no explicit
    # plugin selection is needed here.
    result = iio.imread(filename)
    assert result.shape == img.shape
    assert np.allclose(result, img)


def test_errors(tmp_path, rgb_image):
    with pytest.raises(IOError):
        iio.imread(tmp_path / "does-not-exist.png", plugin="openimageio")

    with pytest.raises(IOError):
        iio.imwrite(tmp_path / "test.zzz", rgb_image, plugin="openimageio")

    # DDS is read-only in OpenImageIO.
    with pytest.raises(IOError):
        iio.imwrite(tmp_path / "test.dds", rgb_image, plugin="openimageio")

    invalid = tmp_path / "invalid.png"
    invalid.write_bytes(b"this is not an image")
    with pytest.raises(IOError):
        iio.imread(invalid, plugin="openimageio")

    with pytest.raises(TypeError):
        iio.imwrite(
            tmp_path / "bool.png",
            np.zeros((2, 2), dtype=bool),
            plugin="openimageio",
        )

    with pytest.raises(ValueError):
        iio.imwrite(tmp_path / "empty.png", [], plugin="openimageio")


def test_volumetric_write_is_rejected_cleanly(tmp_path):
    # Most OpenImageIO formats do not support volume images. The plugin
    # must surface this as an IOError instead of writing garbage (or
    # crashing inside OpenImageIO).
    volume = np.zeros((2, 3, 4, 3), dtype=np.float32)
    with pytest.raises(IOError, match="volume"):
        iio.imwrite(tmp_path / "volume.exr", volume, plugin="openimageio")
