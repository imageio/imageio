"""Read/Write images using OpenImageIO.

Backend Library: `OpenImageIO <https://github.com/AcademySoftwareFoundation/OpenImageIO>`_

This plugin wraps OpenImageIO (``oiio``), a library for reading and writing
images with a focus on VFX and animation formats. Besides common formats
such as PNG, JPEG, and TIFF, OpenImageIO supports formats such as OpenEXR,
DPX, DDS (read-only), HDR, IFF, PNM, PSD (read-only), RLA, and SGI. The full
list of formats depends on the OpenImageIO build that is installed; see the
`OpenImageIO documentation <https://openimageio.readthedocs.io/>`_ for
details.

Each subimage stored in a file is treated as one ndimage. For example, the
pages of a multi-page TIFF or the parts of a multipart EXR file are read as
individual ndimages (see the ``index`` parameter of :meth:`read`). Volumetric
images (``depth > 1`` in OpenImageIO terms) are returned with the depth axis
first.

Methods
-------
.. note::
    Check the respective function for a list of supported kwargs and their
    documentation.

.. autosummary::
    :toctree:

    OpenImageIOPlugin.read
    OpenImageIOPlugin.iter
    OpenImageIOPlugin.write
    OpenImageIOPlugin.properties
    OpenImageIOPlugin.metadata

Pixel Formats (Colorspaces)
---------------------------

Image data is returned in the format it is stored in (e.g. a PNG is returned
as ``uint8`` and an EXR as ``float32``) unless a different ``format`` is
requested. No color conversion is performed. Single-channel images are
returned without a trailing channel axis, i.e. as ``(height, width)`` arrays.

"""

from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union

import numpy as np
import OpenImageIO as oiio

from ..core.request import URI_BYTES, InitializationError, IOMode, Request
from ..core.v3_plugin_api import ImageProperties, PluginV3
from ..typing import ArrayLike

# numpy dtype (by ``kind`` and ``itemsize``) -> OpenImageIO base type
_NUMPY_TO_OIIO_BASETYPE = {
    ("u", 1): "UCHAR",
    ("i", 1): "CHAR",
    ("u", 2): "USHORT",
    ("i", 2): "SHORT",
    ("u", 4): "UINT",
    ("i", 4): "INT",
    ("u", 8): "ULONGLONG",
    ("i", 8): "LONGLONG",
    ("f", 2): "HALF",
    ("f", 4): "FLOAT",
    ("f", 8): "DOUBLE",
}

# OpenImageIO type name (as returned by ``str(TypeDesc)``) -> numpy dtype
_OIIO_NAME_TO_NUMPY = {
    "uint8": np.dtype(np.uint8),
    "int8": np.dtype(np.int8),
    "uint16": np.dtype(np.uint16),
    "int16": np.dtype(np.int16),
    "int": np.dtype(np.int32),
    "uint": np.dtype(np.uint32),
    "int32": np.dtype(np.int32),
    "uint32": np.dtype(np.uint32),
    "longlong": np.dtype(np.int64),
    "ulonglong": np.dtype(np.uint64),
    "int64": np.dtype(np.int64),
    "uint64": np.dtype(np.uint64),
    "float": np.dtype(np.float32),
    "double": np.dtype(np.float64),
    "half": np.dtype(np.float16),
}


def _spec_value(spec, name):
    """Get an attribute of an ImageSpec.

    OpenImageIO 3 exposes most ImageSpec fields as properties while older
    versions use plain attributes (some of which are methods), so resolve
    both calling conventions here.
    """

    value = getattr(spec, name)
    return value() if callable(value) else value


def _typedesc_for_dtype(dtype) -> "oiio.TypeDesc":
    dtype = np.dtype(dtype)
    basetype_name = _NUMPY_TO_OIIO_BASETYPE.get((dtype.kind, dtype.itemsize))
    if basetype_name is None or not hasattr(oiio, basetype_name):
        raise TypeError(
            f"OpenImageIO can not handle arrays with dtype `{dtype}`. "
            "Cast the image to uint8, int8, uint16, int16, uint32, int32, "
            "uint64, int64, float16, float32, or float64 first."
        )
    return oiio.TypeDesc(getattr(oiio, basetype_name))


def _dtype_for_typedesc(typedesc) -> np.dtype:
    # ``basetype`` is an enum in OpenImageIO 3; fall back to the type name.
    name = str(typedesc).lower()
    if name == "unknown":
        basetype = getattr(typedesc, "basetype", None)
        basetype_name = str(basetype).rsplit(".", 1)[-1]
        for dtype in _OIIO_NAME_TO_NUMPY.values():
            candidate = _NUMPY_TO_OIIO_BASETYPE.get((dtype.kind, dtype.itemsize), "")
            if candidate == basetype_name:
                return dtype
        return np.dtype(np.float32)
    return _OIIO_NAME_TO_NUMPY.get(name, np.dtype(np.float32))


def _resolve_format(format, default):
    """Convert a user-supplied ``format`` to an OpenImageIO TypeDesc."""

    if format is None:
        return default
    if isinstance(format, oiio.TypeDesc):
        return format
    if isinstance(format, str):
        if str(oiio.TypeDesc(format)).lower() != "unknown":
            return oiio.TypeDesc(format)
        if format.lower() in _OIIO_NAME_TO_NUMPY:
            return _typedesc_for_dtype(_OIIO_NAME_TO_NUMPY[format.lower()])
        raise ValueError(f"Unknown OpenImageIO format `{format}`.")
    # numpy dtypes, python types, and OpenImageIO base type enums
    try:
        return _typedesc_for_dtype(np.dtype(format))
    except TypeError:
        pass
    try:
        return oiio.TypeDesc(format)
    except (TypeError, ValueError):
        raise ValueError(f"Unknown OpenImageIO format `{format}`.") from None


def _image_shape(spec) -> Tuple[int, ...]:
    width = int(_spec_value(spec, "width"))
    height = int(_spec_value(spec, "height"))
    depth = int(_spec_value(spec, "depth"))
    n_channels = int(_spec_value(spec, "nchannels"))

    if depth > 1:
        shape = (depth, height, width)
    else:
        shape = (height, width)

    if n_channels != 1:
        shape = (*shape, n_channels)

    return shape


class OpenImageIOPlugin(PluginV3):
    def __init__(self, request: Request) -> None:
        super().__init__(request)

        self._input = None
        self._n_images: Optional[int] = None
        self._format_name: Optional[str] = None

        # OpenImageIO works on filenames, so bytes/file-like resources are
        # staged through a temporary file by the request.
        self._filename = request.get_local_filename()
        if request._uri_type is URI_BYTES:
            display_name = "<bytes>"
        else:
            display_name = request.raw_uri

        mode = request.mode.io_mode
        if mode == IOMode.read:
            try:
                image_input = oiio.ImageInput.open(self._filename)
            except Exception as err:
                raise InitializationError(
                    f"OpenImageIO can not read `{display_name}`."
                ) from err

            if image_input is None:
                err = oiio.geterror()
                raise InitializationError(
                    f"OpenImageIO can not read `{display_name}`. {err}".strip()
                )

            if getattr(image_input, "has_error", False):
                err = image_input.geterror()
                image_input.close()
                raise InitializationError(
                    f"OpenImageIO can not read `{display_name}`. {err}".strip()
                )

            spec = image_input.spec()
            if (
                spec is None
                or int(_spec_value(spec, "width")) <= 0
                or int(_spec_value(spec, "nchannels")) <= 0
            ):
                image_input.close()
                raise InitializationError(f"OpenImageIO can not read `{display_name}`.")

            try:
                is_deep = bool(_spec_value(spec, "deep"))
            except Exception:
                is_deep = False

            if is_deep:
                image_input.close()
                raise InitializationError(
                    f"OpenImageIO can not read deep images (`{display_name}`)."
                )

            self._input = image_input
            try:
                self._format_name = image_input.format_name()
            except Exception:
                self._format_name = None
        elif mode == IOMode.write:
            # Validate that a writer exists for the target. OpenImageIO
            # deduces the format from the filename extension, so resources
            # without an extension (e.g. ``"<bytes>"`` without one) fail
            # here instead of silently writing garbage.
            probe = oiio.ImageOutput.create(self._filename)
            if probe is None:
                err = oiio.geterror()
                raise InitializationError(
                    f"OpenImageIO can not write to `{display_name}`. {err}".strip()
                )
            probe.close()

    def close(self) -> None:
        if self._input is not None:
            self._input.close()
            self._input = None

        super().close()

    # ---------------------
    # helper methods
    # ---------------------

    def _n_subimages(self) -> int:
        if self._n_images is None:
            # Some formats (e.g. OpenEXR) report the count directly.
            count = None
            try:
                count = self._input.spec().get("oiio:subimages")
            except Exception:
                count = None

            if not isinstance(count, (int, np.integer)) or count <= 0:
                count = 0
                while True:
                    spec = self._input.spec_dimensions(count, 0)
                    if (
                        spec is None
                        or int(_spec_value(spec, "width")) <= 0
                        or int(_spec_value(spec, "nchannels")) <= 0
                    ):
                        break
                    count += 1

            self._n_images = int(count)

        return self._n_images

    def _normalize_index(self, index) -> int:
        n_images = self._n_subimages()
        if isinstance(index, int) and index < 0:
            index += n_images

        if not isinstance(index, int) or index < 0 or index >= n_images:
            raise ValueError(
                f"Index `{index}` is out of bounds for a resource with "
                f"{n_images} image(s)."
            )

        return index

    def _spec(self, index: int):
        spec = self._input.spec_dimensions(index, 0)
        if spec is None or int(_spec_value(spec, "width")) <= 0:
            raise ValueError(f"Index `{index}` is out of bounds.")
        return spec

    def _seek(self, index: int) -> None:
        try:
            ok = self._input.seek_subimage(index, 0)
        except TypeError:
            # OpenImageIO 2 only takes the subimage index.
            ok = self._input.seek_subimage(index)

        if ok is False:
            err = self._input.geterror()
            raise ValueError(f"Index `{index}` is out of bounds. {err}".strip())

    def _read_single(self, index: int, format=None) -> np.ndarray:
        spec = self._spec(index)
        n_channels = int(_spec_value(spec, "nchannels"))
        format_td = _resolve_format(format, _spec_value(spec, "format"))

        self._seek(index)

        # The read_image signature changed between OpenImageIO 2 and 3;
        # try the modern ``read_image(format)`` first and fall back to the
        # explicit subimage/miplevel/channel range form.
        data = None
        attempts = (
            lambda: self._input.read_image(format_td),
            lambda: self._input.read_image(index, 0, 0, n_channels, format_td),
            lambda: self._input.read_image(0, n_channels, format_td),
        )
        last_error: Optional[TypeError] = None
        for attempt in attempts:
            try:
                data = attempt()
                last_error = None
                break
            except TypeError as err:
                last_error = err

        if data is None:
            err = self._input.geterror()
            if last_error is not None and not err:
                err = str(last_error)
            raise IOError(f"OpenImageIO failed to read index `{index}`. {err}".strip())

        ndimage = np.asarray(data)

        # OpenImageIO returns a trailing channel axis even for
        # single-channel images; drop it to match the other imageio
        # backends (which return 2D arrays for grayscale images).
        if n_channels == 1 and ndimage.ndim >= 3 and ndimage.shape[-1] == 1:
            ndimage = ndimage[..., 0]

        return ndimage

    # ---------------------
    # Standard V3 Interface
    # ---------------------

    def read(self, *, index: int = None, format=None) -> np.ndarray:
        """Read an image from the ImageResource.

        Parameters
        ----------
        index : int, Ellipsis
            If int, read the index-th subimage from the ImageResource. If
            ``...``, read all subimages and stack them along a new,
            prepended, batch dimension (this requires all subimages to have
            the same shape and dtype). If None (default), use ``index=0`` if
            the resource contains exactly one subimage and ``index=...``
            otherwise. Negative indices count from the end.
        format : str, np.dtype, OpenImageIO.TypeDesc
            The pixel format to convert the image to while reading. If None
            (default), the image is returned in its native format (e.g.
            ``uint8`` for PNG and ``float32`` for OpenEXR). Possible values
            are numpy dtypes understood by OpenImageIO (``uint8``, ``int8``,
            ``uint16``, ``int16``, ``uint32``, ``int32``, ``uint64``,
            ``int64``, ``float16``, ``float32``, ``float64``), the
            corresponding OpenImageIO type names (``"uint8"``, ``"float"``,
            ``"half"``, ...), or an ``OpenImageIO.TypeDesc``.

        Returns
        -------
        ndimage : np.ndarray
            The decoded image as a numpy array.

        """

        if self._input is None:
            raise IOError("The OpenImageIO plugin is not open for reading.")

        n_images = self._n_subimages()
        if index is None:
            index = 0 if n_images == 1 else ...

        if index is Ellipsis:
            try:
                images = [self._read_single(i, format) for i in range(n_images)]
                return np.stack(images, axis=0)
            except ValueError as err:
                raise ValueError(
                    "Can not stack all subimages into a single ndimage "
                    "(they may have different shapes or dtypes). "
                    "Use an explicit `index` or `imiter` instead."
                ) from err

        return self._read_single(self._normalize_index(index), format)

    def iter(self, format=None) -> Iterator[np.ndarray]:
        """Yield images from the ImageResource.

        Parameters
        ----------
        format : str, np.dtype, OpenImageIO.TypeDesc
            The pixel format to convert the images to while reading. See
            :meth:`read` for details.

        Yields
        ------
        ndimage : np.ndarray
            The decoded images as numpy arrays.

        """

        if self._input is None:
            raise IOError("The OpenImageIO plugin is not open for reading.")

        for index in range(self._n_subimages()):
            yield self._read_single(index, format)

    def write(
        self,
        ndimage: Union[ArrayLike, List[ArrayLike]],
        is_batch: bool = False,
        metadata: Dict[str, Any] = None,
    ) -> Optional[bytes]:
        """Save an ndimage in the ImageResource.

        Parameters
        ----------
        ndimage : ArrayLike, List[ArrayLike]
            The image data that will be written to the file. It is either a
            single image, a batch of images, or a list of images. A single
            image may be 2D ``(height, width)``, 3D ``(height, width,
            channels)``, or 4D ``(depth, height, width, channels)`` for
            volumetric images. Each image in a batch or list must be 2D or
            3D. The dtype of each image becomes the pixel format stored in
            the file.
        is_batch : bool
            If True, the provided ndimage is a batch of images. If False
            (default), the provided ndimage is a single image. If the
            provided ndimage is a list of images, this parameter has no
            effect. Writing a batch or list requires a format that supports
            multiple subimages (e.g. TIFF or OpenEXR); otherwise a
            ``ValueError`` is raised.
        metadata : dict
            Additional OpenImageIO image specifications (attributes) to
            store in the file, e.g. ``{"compression": "zip"}`` for OpenEXR.
            Keys and values are passed to ``ImageSpec.attribute`` unchanged.

        Returns
        -------
        encoded_image : bytes, None
            If the ImageResource is ``"<bytes>"`` the call to write returns
            the encoded image as a bytes string. Otherwise it returns None.

        """

        if isinstance(ndimage, list):
            images = list(ndimage)
        elif is_batch:
            images = list(np.asarray(ndimage))
        else:
            images = [ndimage]

        if len(images) == 0:
            raise ValueError("Can not write an empty list/batch of images.")

        specs = []
        arrays = []
        for image in images:
            spec, array = self._make_spec(image, is_batch or isinstance(ndimage, list))
            if metadata:
                for key, value in metadata.items():
                    try:
                        spec.attribute(key, value)
                    except Exception as err:
                        raise ValueError(
                            f"Can not set OpenImageIO attribute `{key}` "
                            f"to `{value!r}`: {err}"
                        ) from err
            specs.append(spec)
            arrays.append(array)

        output = oiio.ImageOutput.create(self._filename)
        if output is None:
            err = oiio.geterror()
            raise IOError(
                f"OpenImageIO can not write to `{self._filename}`. {err}".strip()
            )

        try:
            if len(specs) > 1:
                try:
                    supports_multi = bool(output.supports("multiimage"))
                except Exception:
                    supports_multi = False

                if not supports_multi:
                    raise ValueError(
                        "The target format does not support writing "
                        "multiple subimages. Write a single image instead."
                    )

                try:
                    opened = output.open(self._filename, tuple(specs))
                except TypeError:
                    opened = output.open(self._filename, specs[0])
            else:
                opened = output.open(self._filename, specs[0])

            if not opened:
                err = output.geterror()
                raise IOError(
                    f"OpenImageIO failed to open `{self._filename}` "
                    f"for writing. {err}".strip()
                )

            for i, (spec, array) in enumerate(zip(specs, arrays)):
                if i > 0 and not output.open(self._filename, spec, "AppendSubimage"):
                    err = output.geterror()
                    raise IOError(
                        f"OpenImageIO failed to append subimage {i} to "
                        f"`{self._filename}`. {err}".strip()
                    )

                if not output.write_image(array):
                    err = output.geterror()
                    raise IOError(
                        f"OpenImageIO failed to write subimage {i} to "
                        f"`{self._filename}`. {err}".strip()
                    )
        finally:
            output.close()

        if self.request._uri_type is URI_BYTES:
            return Path(self._filename).read_bytes()

    def _make_spec(self, image, is_batch_element: bool):
        array = np.asarray(image)

        if array.ndim == 2:
            depth, height, width, n_channels = 1, array.shape[0], array.shape[1], 1
            array = array[..., None]
        elif array.ndim == 3:
            height, width, n_channels = array.shape
            depth = 1
        elif array.ndim == 4 and not is_batch_element:
            depth, height, width, n_channels = array.shape
        else:
            kind = "batch element" if is_batch_element else "image"
            raise ValueError(
                f"Can not write a {kind} with shape `{array.shape}`. "
                "Images must be 2D `(height, width)` or 3D "
                "`(height, width, channels)` arrays"
                + ("" if is_batch_element else " (or 4D volumetric arrays)")
                + "."
            )

        # Raises a TypeError for dtypes OpenImageIO can not represent.
        typedesc = _typedesc_for_dtype(array.dtype)

        if array.dtype.byteorder not in ("=", "|"):
            array = array.astype(array.dtype.newbyteorder("="))
        array = np.ascontiguousarray(array)

        spec = oiio.ImageSpec(width, height, n_channels, typedesc)
        if depth > 1:
            try:
                spec.depth = depth
            except Exception:
                roi = oiio.ROI(0, width, 0, height, 0, depth, 0, n_channels)
                spec = oiio.ImageSpec(roi, typedesc)

        return spec, array

    def properties(self, index: int = None, format=None) -> ImageProperties:
        """Standardized image metadata.

        Parameters
        ----------
        index : int, Ellipsis
            If int, get the properties of the index-th subimage in the
            ImageResource. If ``...``, get the properties of the image stack
            that contains all subimages. If None (default), use ``index=0``
            if the resource contains exactly one subimage and
            ``index=...`` otherwise. Negative indices count from the end.
        format : str, np.dtype, OpenImageIO.TypeDesc
            The pixel format the image would be converted to by
            :meth:`read`. If None (default), report the native format.

        Returns
        -------
        props : ImageProperties
            A dataclass filled with standardized image metadata.

        """

        if self._input is None:
            raise IOError("The OpenImageIO plugin is not open for reading.")

        n_images = self._n_subimages()
        if index is None:
            index = 0 if n_images == 1 else ...

        if index is Ellipsis:
            first_spec = self._spec(0)
            shape = _image_shape(first_spec)
            for i in range(1, n_images):
                if _image_shape(self._spec(i)) != shape:
                    raise ValueError(
                        "Subimages have different shapes and can not be "
                        "stacked into a single ndimage. Use an explicit "
                        "`index` instead."
                    )
            dtype = _dtype_for_typedesc(
                _resolve_format(format, _spec_value(first_spec, "format"))
            )
            return ImageProperties(
                shape=(n_images, *shape),
                dtype=dtype,
                n_images=n_images,
                is_batch=True,
            )

        spec = self._spec(self._normalize_index(index))
        dtype = _dtype_for_typedesc(
            _resolve_format(format, _spec_value(spec, "format"))
        )
        return ImageProperties(shape=_image_shape(spec), dtype=dtype, is_batch=False)

    def metadata(
        self, index: int = None, exclude_applied: bool = True
    ) -> Dict[str, Any]:
        """Format-specific metadata.

        Parameters
        ----------
        index : int, Ellipsis
            If int, select the index-th subimage from among them and return
            its metadata. If ``...``, return metadata of the first subimage
            (OpenImageIO has no separate file-level metadata). If None
            (default), use ``index=0``. Negative indices count from the end.
        exclude_applied : bool
            This parameter has no effect because this plugin does not apply
            any metadata (such as rotation or gamma) to the pixel data while
            reading.

        Returns
        -------
        metadata : dict
            A dictionary filled with format-specific metadata fields and
            their values, e.g. the ``compression`` of an OpenEXR file.

        """

        if self._input is None:
            raise IOError("The OpenImageIO plugin is not open for reading.")

        if index is None or index is Ellipsis:
            index = 0
        else:
            index = self._normalize_index(index)

        self._seek(index)
        spec = self._input.spec()

        metadata: Dict[str, Any] = {}
        try:
            extra_attribs = _spec_value(spec, "extra_attribs")
        except Exception:
            extra_attribs = []
        for param in extra_attribs or []:
            try:
                metadata[param.name] = param.value
            except Exception:
                continue

        metadata.setdefault("format", self._format_name)
        metadata.setdefault("width", int(_spec_value(spec, "width")))
        metadata.setdefault("height", int(_spec_value(spec, "height")))
        metadata.setdefault("depth", int(_spec_value(spec, "depth")))
        metadata.setdefault("n_channels", int(_spec_value(spec, "nchannels")))
        try:
            metadata.setdefault(
                "channel_names", tuple(_spec_value(spec, "channelnames"))
            )
        except Exception:
            pass
        metadata.setdefault("dtype", str(_spec_value(spec, "format")))
        metadata.setdefault("oiio:subimages", self._n_subimages())

        return metadata
