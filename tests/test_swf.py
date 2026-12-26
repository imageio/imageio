"""Tests for the shockwave flash plugin"""

import numpy as np

import pytest

import imageio.v2 as iio
import imageio.plugins
from imageio import core
from imageio.core import IS_PYPY
from conftest import deprecated_test


def mean(x):
    return x.sum() / x.size  # pypy-compat mean


@deprecated_test
def test_format_selection(test_images, tmp_path):
    fname1 = test_images / "stent.swf"
    fname2 = tmp_path / "stent.out.swf"

    F = iio.formats["swf"]
    assert F.name == "SWF"
    assert type(iio.formats[".swf"]) is type(F)

    assert type(iio.read(fname1).format) is type(F)
    assert type(iio.save(fname2).format) is type(F)


def test_reading_saving(test_images, tmp_path):
    fname1 = test_images / "stent.swf"
    fname2 = tmp_path / "stent.out.swf"
    fname3 = tmp_path / "stent.compressed.swf"
    fname4 = tmp_path / "stent.out2.swf"

    # Read
    R = iio.read(fname1)
    assert len(R) == 10
    assert R.get_meta_data() == {}  # always empty dict
    ims1 = []
    for im in R:
        assert im.shape == (657, 451, 4)
        assert mean(im) > 0
        ims1.append(im)
    # Seek
    assert (R.get_data(3) == ims1[3]).all()
    # Fails
    with pytest.raises(IndexError):
        R.get_data(-1)  # No negative index

    with pytest.raises(IndexError):
        R.get_data(10)  # Out of bounds
    R.close()

    # Test loop
    R = iio.read(fname1, loop=True)
    assert (R.get_data(10) == ims1[0]).all()

    # setting meta data is ignored
    W = iio.save(fname2)
    W.set_meta_data({"foo": 3})
    W.close()

    # Just make sure mimread works
    assert len(iio.mimread(fname1)) == 10

    # I'm not sure why, but the below does not work on pypy, which is weird,
    # because the file *is* closed, but somehow it's not flushed? Ah well ...
    if IS_PYPY:
        return

    # Write and re-read, now without loop, and with html page
    iio.mimsave(fname2, ims1, loop=False, html=True)
    ims2 = iio.mimread(fname2)

    # Check images. We can expect exact match, since
    # SWF is lossless.
    assert len(ims1) == len(ims2)
    for im1, im2 in zip(ims1, ims2):
        assert (im1 == im2).all()

    # Test compressed
    iio.mimsave(fname3, ims2, compress=True)
    ims3 = iio.mimread(fname3)
    assert len(ims1) == len(ims3)
    for im1, im3 in zip(ims1, ims3):
        assert (im1 == im3).all()

    # Test conventional, Bonus, we don't officially support this.
    _swf = imageio.plugins.swf.load_lib()
    _swf.write_swf(fname4, ims1)
    ims4 = _swf.read_swf(fname4)
    assert len(ims1) == len(ims4)
    for im1, im4 in zip(ims1, ims4):
        assert (im1 == im4).all()

    # We want to manually validate that this file plays in 3d party tools
    # So we write a small HTML5 doc that we can load
    html = """<!DOCTYPE html>
            <html>
            <body>
            Original:
            <embed src="%s">
            <br ><br >
            Written:
            <embed src="%s">
            <br ><br >
            Compressed:
            <embed src="%s">
            <br ><br >
            Written 2:
            <embed src="%s">
            </body>
            </html>
            """ % (
        fname1,
        fname2,
        fname3,
        fname4,
    )

    with open(tmp_path / "test_swf.html", "wb") as f:
        for line in html.splitlines():
            f.write(line.strip().encode("utf-8") + b"\n")


@pytest.mark.needs_internet
def test_read_from_url():
    burl = "https://raw.githubusercontent.com/imageio/imageio-binaries/master/"
    url = burl + "images/stent.swf"

    ims = iio.mimread(url)
    assert len(ims) == 10


@deprecated_test
def test_invalid(test_images, tmp_path):
    fname2 = tmp_path / "stent.invalid.swf"

    # Empty file
    with open(fname2, "wb"):
        pass
    assert not iio.formats.search_read_format(core.Request(fname2, "rI"))
    with pytest.raises(RuntimeError):
        iio.mimread(fname2, "swf")

    # File with BS data
    with open(fname2, "wb") as f:
        f.write(b"x" * 100)
    assert not iio.formats.search_read_format(core.Request(fname2, "rI"))
    with pytest.raises(RuntimeError):
        iio.mimread(fname2, "swf")


@pytest.mark.needs_internet
def test_lowlevel():
    # Some tests from low level implementation that is not covered
    # by using the plugin itself.
    _swf = imageio.plugins.swf.load_lib()
    tag = _swf.Tag()
    with pytest.raises(NotImplementedError):
        tag.process_tag()
    assert tag.make_matrix_record() == "00000000"
    assert tag.make_matrix_record(scale_xy=(1, 1))
    assert tag.make_matrix_record(rot_xy=(1, 1))
    assert tag.make_matrix_record(trans_xy=(1, 1))

    SetBackgroundTag = _swf.SetBackgroundTag
    assert SetBackgroundTag(1, 2, 3).rgb == SetBackgroundTag((1, 2, 3)).rgb

    tag = _swf.ShapeTag(0, (0, 0), (1, 1))
    assert tag.make_style_change_record(1, 1, (1, 1))
    assert tag.make_style_change_record()
    assert (
        tag.make_straight_edge_record(2, 3).tobytes()
        == tag.make_straight_edge_record((2, 3)).tobytes()
    )


def test_types(test_images, tmp_path):
    fname2 = tmp_path / "stent.out3.swf"

    for dtype in [
        np.uint8,
        np.uint16,
        np.uint32,
        np.uint64,
        np.int8,
        np.int16,
        np.int32,
        np.int64,
        np.float16,
        np.float32,
        np.float64,
    ]:
        for shape in [(100, 1), (100, 3)]:
            # Repeats an identity matrix, just for testing
            im1 = np.dstack((np.identity(shape[0], dtype=dtype),) * shape[1])
            iio.mimsave(fname2, [im1], "swf")
            im2 = iio.mimread(fname2, "swf")[0]
            assert im2.shape == (100, 100, 4)
            assert im2.dtype == np.uint8
            if len(shape) == 3 and dtype == np.uint8:
                assert (im1[:, :, 0] == im2[:, :, 0]).all()


def _minimal_fws_header():
    # Compact FWS header: signature, version, length, empty RECT, fps, frames.
    return (
        b"FWS" + bytes([8]) + b"\x00\x00\x00\x00" + b"\x00" + b"\x00\x0c" + b"\x01\x00"
    )


def test_truncated_short_tag_raises(tmp_path):
    # A short tag whose payload is missing used to make the scanner seek
    # backwards and never finish. The reader must fail instead.
    path = tmp_path / "truncated.swf"
    path.write_bytes(_minimal_fws_header() + b"\x41\x00")

    with pytest.raises(RuntimeError):
        iio.mimread(path, "swf")

    import imageio.v3 as iio3

    with pytest.raises(RuntimeError):
        list(iio3.imiter(path, plugin="SWF"))


def test_short_showframe_without_end_tag(tmp_path):
    path = tmp_path / "short-show.swf"
    # ShowFrame is type 1, length 0: header 0x40 0x00.
    path.write_bytes(_minimal_fws_header() + b"\x40\x00")

    assert iio.mimread(path, "swf") == []


def test_small_roundtrip_and_compressed_length(tmp_path):
    frame = np.zeros((4, 6, 3), dtype=np.uint8)
    frame[:] = (10, 20, 30)
    raw = tmp_path / "small.swf"
    compressed = tmp_path / "small-c.swf"

    iio.mimsave(raw, [frame], "swf")
    iio.mimsave(compressed, [frame], "swf", compress=True)

    out = iio.mimread(raw, "swf")
    assert len(out) == 1
    assert out[0].shape == (4, 6, 4)

    compressed_bytes = compressed.read_bytes()
    declared = int.from_bytes(compressed_bytes[4:8], "little")
    assert compressed_bytes[:3] == b"CWS"
    assert declared > len(compressed_bytes)
    out_c = iio.mimread(compressed, "swf")
    assert len(out_c) == 1
    assert (out_c[0] == out[0]).all()


def test_legacy_compressed_length_still_reads(tmp_path):
    # Older ImageIO compressed output stored the on-disk size in FileLength.
    import zlib

    frame = np.zeros((4, 6, 3), dtype=np.uint8)
    frame[:] = (1, 2, 3)
    raw = tmp_path / "legacy-src.swf"
    iio.mimsave(raw, [frame], "swf")
    raw_bytes = raw.read_bytes()
    legacy = bytearray(b"CWS" + raw_bytes[3:8] + zlib.compress(raw_bytes[8:]))
    legacy[4:8] = len(legacy).to_bytes(4, "little")
    path = tmp_path / "legacy.swf"
    path.write_bytes(legacy)

    out = iio.mimread(path, "swf")
    assert len(out) == 1
    assert out[0].shape == (4, 6, 4)
