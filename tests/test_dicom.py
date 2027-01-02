"""Test DICOM functionality."""

from zipfile import ZipFile
import warnings

import numpy as np

import pytest

import imageio.v2 as iio
import imageio.v3 as iio3
from imageio import core
from conftest import deprecated_test

pytestmark = pytest.mark.filterwarnings(
    "ignore:The legacy `DICOM` plugin is deprecated:DeprecationWarning"
)

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import imageio.plugins.dicom


@pytest.fixture(scope="module")
def examples(test_images, tmp_path_factory):
    """Create two dirs, one with one dataset and one with two datasets"""

    workdir = tmp_path_factory.getbasetemp() / "test_dicom"

    # Prepare sources
    fname1 = test_images / "dicom_sample1.zip"
    fname2 = test_images / "dicom_sample2.zip"
    dname1 = workdir / "dicom_sample1"
    dname2 = workdir / "dicom_sample2"

    # folder 1
    ZipFile(fname1).extractall(dname1)

    # folder 2
    ZipFile(fname1).extractall(dname2)
    ZipFile(fname2).extractall(dname2)

    # a file from each folder
    # tests expect this to be a string
    fname1 = str(next(dname1.iterdir()))
    fname2 = str(next(dname2.iterdir()))

    yield dname1, dname2, fname1, fname2


@deprecated_test
def test_read_empty_dir(tmp_path):
    # Test that no format is found, but no error is raised
    request = core.Request(tmp_path, "ri")
    assert iio.formats.search_read_format(request) is None


def test_dcmtk():
    # This should not crach, we make no assumptions on whether its
    # available or not
    imageio.plugins.dicom.get_dcmdjpeg_exe()


@deprecated_test
def test_selection(test_images, tmp_path, examples):
    dname1, dname2, fname1, fname2 = examples

    # Test that DICOM can examine file
    F = iio.formats.search_read_format(core.Request(fname1, "ri"))
    assert F.name == "DICOM"
    assert isinstance(F, type(iio.formats["DICOM"]))

    # Test that we cannot save
    request = core.Request(tmp_path / "test.dcm", "wi")
    assert not F.can_write(request)

    # Test fail on wrong file
    fname2 = fname1 + ".fake"
    bb = open(fname1, "rb").read()
    bb = bb[:128] + b"XXXX" + bb[132:]
    open(fname2, "wb").write(bb)
    with pytest.raises(Exception):
        F.get_reader(core.Request(fname2, "ri"))

    # Test special files with other formats
    im = iio.imread(test_images / "dicom_file01.dcm")
    assert im.shape == (512, 512)
    im = iio.imread(test_images / "dicom_file03.dcm")
    assert im.shape == (512, 512)
    im = iio.imread(test_images / "dicom_file04.dcm")
    assert im.shape == (512, 512)

    # Expected fails
    fname = test_images / "dicom_file90.dcm"
    with pytest.raises(RuntimeError):
        iio.imread(fname)  # 1.2.840.10008.1.2.4.91
    fname = test_images / "dicom_file91.dcm"
    with pytest.raises(RuntimeError):
        iio.imread(fname)  # not pixel data

    # This one *should* work, but does not, see issue #18
    try:
        iio.imread(test_images / "dicom_file02.dcm")
    except Exception:
        pass


def test_progress(examples):
    dname1, dname2, fname1, fname2 = examples

    iio.imread(fname1, progress=True)
    iio.imread(fname1, progress=core.StdoutProgressIndicator("test"))
    iio.imread(fname1, progress=None)
    with pytest.raises(ValueError):
        iio.imread(fname1, progress=3)


def test_different_read_modes(examples):
    dname1, dname2, fname1, fname2 = examples

    for fname, dname, n in [(fname1, dname1, 1), (fname2, dname2, 2)]:
        # Test imread()
        im = iio.imread(fname)
        assert isinstance(im, np.ndarray)
        assert im.shape == (512, 512)

        # Test mimread()
        ims = iio.mimread(fname)
        assert isinstance(ims, list)
        assert ims[0].shape == im.shape
        assert len(ims) > 1
        #
        ims2 = iio.mimread(dname, format="DICOM")
        assert len(ims) == len(ims2)

        # Test volread()
        vol = iio.volread(dname, format="DICOM")
        assert vol.ndim == 3
        assert vol.shape[0] > 10
        assert vol.shape[1:] == (512, 512)
        #
        vol2 = iio.volread(fname)  # fname works as well
        assert (vol == vol2).all()

        # Test mvolread()
        vols = iio.mvolread(dname, format="DICOM")
        assert isinstance(vols, list)
        assert len(vols) == n
        assert vols[0].shape == vol.shape
        assert sum([v.shape[0] for v in vols]) == len(ims)


def test_different_read_modes_with_readers(examples):
    dname1, dname2, fname1, fname2 = examples

    for fname, dname, n in [(fname1, dname1, 1), (fname2, dname2, 2)]:
        # Test imread()
        R = iio.read(fname, "DICOM", "i")
        assert len(R) == 1
        assert isinstance(R.get_meta_data(), dict)
        assert isinstance(R.get_meta_data(0), dict)

        # Test mimread()
        R = iio.read(fname, "DICOM", "I")
        if n == 1:
            assert len(R) > 10
        else:
            assert len(R) == 20 + 25
        assert isinstance(R.get_meta_data(), dict)
        assert isinstance(R.get_meta_data(0), dict)

        # Test volread()
        R = iio.read(fname, "DICOM", "v")
        assert len(R) == n  # we ask for one, but get an honest number
        assert isinstance(R.get_meta_data(), dict)
        assert isinstance(R.get_meta_data(0), dict)

        # Test mvolread()
        R = iio.read(fname, "DICOM", "V")
        assert len(R) == n
        assert isinstance(R.get_meta_data(), dict)
        assert isinstance(R.get_meta_data(0), dict)

        # Touch DicomSeries objects
        assert repr(R._series[0])
        assert R._series[0].description
        assert len(R._series[0].sampling) == 3

        R = iio.read(fname, "DICOM", "?")
        with pytest.raises(RuntimeError):
            R.get_length()


def test_v3_reading(test_images):
    # this is a regression test for
    # https://github.com/imageio/imageio/issues/862
    expected = iio.imread(test_images / "dicom_file01.dcm")
    actual = iio3.imread(test_images / "dicom_file01.dcm")

    assert np.allclose(actual, expected)


def test_contiguous_dicom_series(test_images, tmp_path):
    # this is a regression test for
    # https://github.com/imageio/imageio/issues/1067
    fname = test_images / "dicom_issue_1067.zip"
    with ZipFile(fname) as zip_ref:
        zip_ref.extractall(tmp_path)

    dname = tmp_path / "modified_dicom_sample1"
    ims = iio.volread(dname, "DICOM")
    assert ims.shape == (25, 512, 512)


def test_rescale_does_not_wrap_pixel_values():
    """Identity/offset rescale must not wrap stored values.

    The legacy reader cast pixels to a signed dtype of the same width
    before applying RescaleSlope/RescaleIntercept, so uint8 values
    above 127 (uint16 above 32767) silently became negative even for
    an identity rescale (slope 1, intercept 0).
    """
    import io
    import struct

    from imageio.plugins._dicom import SimpleDicomReader

    def elem(group, element, vr, value):
        if vr in (b"OB", b"OW", b"SQ", b"UN"):
            return (
                struct.pack("<HH", group, element)
                + vr
                + b"\0\0"
                + struct.pack("<I", len(value))
                + value
            )
        return (
            struct.pack("<HH", group, element)
            + vr
            + struct.pack("<H", len(value))
            + value
        )

    def us(group, element, v):
        return elem(group, element, b"US", struct.pack("<H", v))

    def ds(group, element, s):
        b = s.encode("ascii")
        return elem(group, element, b"DS", b + b" " * (len(b) % 2))

    def build(pixels, slope, intercept, bits):
        meta = elem(0x0002, 0x0010, b"UI", b"1.2.840.10008.1.2.1\0")
        body = b"".join(
            [
                us(0x0028, 0x0002, 1),
                us(0x0028, 0x0010, 1),
                us(0x0028, 0x0011, len(pixels) // (bits // 8)),
                us(0x0028, 0x0100, bits),
                us(0x0028, 0x0103, 0),
                ds(0x0028, 0x1052, str(intercept)),
                ds(0x0028, 0x1053, str(slope)),
                elem(0x7FE0, 0x0010, b"OB", pixels),
            ]
        )
        return b"\0" * 128 + b"DICM" + meta + body

    cases = [
        (bytes([0, 100, 200, 255]), 1, 0, 8, [0, 100, 200, 255]),
        (bytes([0, 100, 200, 255]), 1, -100, 8, [-100, 0, 100, 155]),
        (bytes([0, 100]), -2, 300, 8, [300, 100]),
        (struct.pack("<3H", 0, 40000, 65535), 1, 0, 16, [0, 40000, 65535]),
    ]
    for pixels, slope, intercept, bits, expected in cases:
        reader = SimpleDicomReader(io.BytesIO(build(pixels, slope, intercept, bits)))
        assert reader.get_numpy_array().flatten().tolist() == expected


@pytest.mark.parametrize(
    "vr", [b"UT", b"UR", b"UC", b"OF", b"OD", b"OL", b"OV", b"SV", b"UV"]
)
def test_long_form_vr_before_pixel_data(vr):
    # Regression test: explicit-VR elements whose VR uses the long
    # (32-bit) value-length form must be skipped correctly.  Previously
    # only OB/OW/SQ/UN were recognised, so e.g. a UT Text Value element
    # desynchronised the reader and the image elements after it (Rows,
    # Columns, SamplesPerPixel, PixelData) were lost.
    import io
    import struct

    from imageio.plugins._dicom import SimpleDicomReader

    def element(group, elem, vr_, value):
        if vr_ in (b"OB", b"OW", b"SQ", b"UN", vr):
            header = struct.pack("<HH", group, elem) + vr_ + b"\x00\x00"
            return header + struct.pack("<I", len(value)) + value
        header = struct.pack("<HH", group, elem) + vr_
        return header + struct.pack("<H", len(value)) + value

    def us(group, elem, value):
        return element(group, elem, b"US", struct.pack("<H", value))

    meta = element(0x0002, 0x0010, b"UI", b"1.2.840.10008.1.2.1\x00")
    body = b"".join(
        [
            element(0x0040, 0xA160, vr, b"TEST"),
            us(0x0028, 0x0010, 2),  # Rows
            us(0x0028, 0x0011, 3),  # Columns
            us(0x0028, 0x0002, 1),  # SamplesPerPixel
            us(0x0028, 0x0100, 8),  # BitsAllocated
            us(0x0028, 0x0101, 8),  # BitsStored
            us(0x0028, 0x0102, 7),  # HighBit
            us(0x0028, 0x0103, 0),  # PixelRepresentation
            element(0x7FE0, 0x0010, b"OB", bytes([1, 2, 3, 4, 5, 6])),
        ]
    )
    data = b"\x00" * 128 + b"DICM" + meta + body
    reader = SimpleDicomReader(io.BytesIO(data))
    assert reader.info["Rows"] == 2
    assert reader.info["Columns"] == 3
    assert reader.get_numpy_array().tolist() == [[1, 2, 3], [4, 5, 6]]


def test_series_volume_promotes_slice_dtype():
    # Regression test: DicomSeries.get_numpy_array allocated the volume
    # with the first slice's dtype, so a later slice needing a wider or
    # signed dtype (e.g. negative values after rescale) wrapped when
    # assigned into it.
    from imageio.plugins._dicom import DicomSeries

    class _Progress:
        def start(self, *args):
            pass

        def set_progress(self, *args):
            pass

        def finish(self):
            pass

    class _Entry:
        def __init__(self, array):
            self._array = array

        def get_numpy_array(self):
            return self._array

    series = DicomSeries("test", _Progress())
    series._entries = [
        _Entry(np.array([[0, 100]], dtype=np.uint16)),
        _Entry(np.array([[-5, 200]], dtype=np.int16)),
    ]
    series._info = {"shape": (2, 1, 2)}
    vol = series.get_numpy_array()
    assert vol.dtype == np.int32
    assert vol.tolist() == [[[0, 100]], [[-5, 200]]]
