# -*- coding: utf-8 -*-
# imageio is distributed under the terms of the (new) BSD License.

"""Read/Write PNG images using PyPNG.

Backend: `pypng <https://pypng.readthedocs.io/en/latest/>`_

.. note::
    To use this plugin you have to install its backend::

        pip install imageio[pypng]

PyPNG is a pure-Python PNG encoder/decoder. It supports all PNG bit depths
and common color modes (greyscale, RGB, RGBA, palette, and greyscale+alpha).

Parameters
----------
request : Request
    A request object representing the resource to be operated on.

"""

from typing import Any, Dict, Optional

import numpy as np

from ..core.request import Request, IOMode, URI_BYTES
from ..core.v3_plugin_api import ImageProperties, PluginV3


class PyPNGPlugin(PluginV3):
    """A plugin for reading and writing PNG images using pypng.

    Methods
    -------

    .. autosummary::
        :toctree: _plugins/pypng

        PyPNGPlugin.read
        PyPNGPlugin.write
        PyPNGPlugin.properties
        PyPNGPlugin.metadata
        PyPNGPlugin.iter

    """

    def __init__(self, request: Request) -> None:
        super().__init__(request)

        try:
            import png  # type: ignore
        except ImportError:
            raise ImportError(
                "The PyPNG plugin requires the `pypng` package. "
                "Install it with `pip install imageio[pypng]`."
            )

        self._png = png
        self._png_data = None

        if request.mode.io_mode == IOMode.read:
            self._png_data = self._read_png()

    def _read_png(self):
        file = self._request.get_file()
        reader = self._png.Reader(file=file)
        width, height, rows, info = reader.asDirect()
        bitdepth = info.get("bitdepth", 8)
        dtype = np.uint16 if bitdepth > 8 else np.uint8
        planes = info.get("planes", 1)
        image = np.vstack([np.asarray(row, dtype=dtype) for row in rows])
        if planes > 1:
            image = image.reshape(height, width, planes)
        else:
            image = image.reshape(height, width)
        return image, info

    def read(self, *, index: int = 0, **kwargs) -> np.ndarray:
        """Read a PNG image.

        Parameters
        ----------
        index : int
            The index of the image to read. PNG files contain a single image,
            so only ``0``, ``None``, and ``...`` are accepted.

        Returns
        -------
        ndimage : np.ndarray
            The image data.

        """
        if index is None:
            index = 0

        if index is ...:
            image, _ = self._png_data
            return image[None, ...]

        if not isinstance(index, int) or index != 0:
            raise IndexError(f"PyPNG does not support index {index!r}.")

        image, _ = self._png_data
        return image

    def iter(self, **kwargs):
        """Iterate over images in the PNG file."""
        yield self.read(**kwargs)

    def write(
        self, ndimage: Any, *, compression: Optional[int] = None
    ) -> Optional[bytes]:
        """Write a PNG image.

        Parameters
        ----------
        ndimage : ArrayLike
            The image data to write. Must be 2D (greyscale) or 3D
            (greyscale+alpha, RGB, or RGBA).
        compression : int, optional
            zlib compression level (0-9). Passed to pypng as ``compression``.

        Returns
        -------
        encoded_image : bytes or None
            The encoded PNG bytes when writing to ``<bytes>``, otherwise None.

        """
        image = np.asarray(ndimage)

        if image.ndim == 2:
            height, width = image.shape
            planes = 1
            greyscale = True
            alpha = False
        elif image.ndim == 3:
            height, width, planes = image.shape
            if planes not in (1, 2, 3, 4):
                raise ValueError(
                    f"Unsupported channel count {planes}. Expected 1, 2, 3, or 4."
                )
            if planes == 1:
                image = image[:, :, 0]
                greyscale = True
                alpha = False
            elif planes == 2:
                greyscale = True
                alpha = True
            elif planes == 3:
                greyscale = False
                alpha = False
            else:
                greyscale = False
                alpha = True
        else:
            raise ValueError(
                f"Unsupported image ndim {image.ndim}. Expected 2 or 3 dimensions."
            )

        if image.dtype == np.uint16:
            bitdepth = 16
        elif image.dtype == np.uint8:
            bitdepth = 8
        elif np.issubdtype(image.dtype, np.unsignedinteger):
            maxval = int(image.max()) if image.size else 0
            if maxval > 255:
                bitdepth = 16
                image = image.astype(np.uint16)
            else:
                bitdepth = 8
                image = image.astype(np.uint8)
        elif np.issubdtype(image.dtype, np.integer):
            if image.size and (int(image.min()) < 0):
                raise ValueError("PyPNG does not support signed image data.")
            maxval = int(image.max()) if image.size else 0
            if maxval > 255:
                bitdepth = 16
                image = image.astype(np.uint16)
            else:
                bitdepth = 8
                image = image.astype(np.uint8)
        elif np.issubdtype(image.dtype, np.floating):
            if image.size and (float(image.min()) < 0 or float(image.max()) > 1):
                raise ValueError(
                    "Floating point PNG data must be in the range [0, 1]."
                )
            image = (image * 255).astype(np.uint8)
            bitdepth = 8
        else:
            raise ValueError(f"Unsupported dtype {image.dtype}.")

        if image.ndim == 2:
            rows = image.reshape(height, width).tolist()
        else:
            rows = image.reshape(height, width * planes).tolist()

        writer_kwargs = dict(
            width=width,
            height=height,
            greyscale=greyscale,
            alpha=alpha,
            bitdepth=bitdepth,
        )
        if compression is not None:
            writer_kwargs["compression"] = compression

        writer = self._png.Writer(**writer_kwargs)

        file = self._request.get_file()
        writer.write(file, rows)

        if self._request._uri_type == URI_BYTES:
            file.seek(0)
            return file.read()
        return None

    def properties(self, index: int = None) -> ImageProperties:
        """Standardized ndimage metadata.

        Parameters
        ----------
        index : int
            The index of the ndimage. Only 0 and None are supported for PNG.

        Returns
        -------
        properties : ImageProperties
            The image properties.

        """
        if index not in (None, 0):
            raise IndexError(f"PyPNG does not support index {index!r}.")
        image, _ = self._png_data
        return ImageProperties(
            shape=image.shape,
            dtype=image.dtype,
            n_images=None,
            is_batch=False,
        )

    def metadata(
        self, index: int = None, exclude_applied: bool = True
    ) -> Dict[str, Any]:
        """Format-specific PNG metadata.

        Parameters
        ----------
        index : int
            The index of the ndimage. Only 0 and None are supported for PNG.
        exclude_applied : bool
            Currently unused. Present for API compatibility.

        Returns
        -------
        metadata : dict
            A dictionary of PNG metadata.

        """
        if index not in (None, 0):
            raise IndexError(f"PyPNG does not support index {index!r}.")
        _, info = self._png_data
        return dict(info)
