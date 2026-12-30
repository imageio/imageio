from typing import Union, IO, Type
from pathlib import Path

try:
    from numpy.typing import ArrayLike
except ImportError:
    # numpy<1.20 fall back to using ndarray
    from numpy import ndarray as ArrayLike

# `Type[bytes]` (the bytes type itself) is a write-only alias for "<bytes>".
ImageResource = Union[str, bytes, Path, IO[bytes], Type[bytes]]


__all__ = [
    "ArrayLike",
    "ImageResource",
]
