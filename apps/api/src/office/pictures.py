"""A picture from a bot's Files, ready to stand in a document or on a slide: as big as it needs to be, in a form
every Office program and PDF reader knows."""

import io
from dataclasses import dataclass

from PIL import Image, ImageOps

FORMATS = ("PNG", "JPEG", "WEBP", "GIF", "BMP")
_LONGEST_SIDE = 2_000  # pixels: sharp across a page
_MAX_PIXELS = 50_000_000


@dataclass(frozen=True)
class Ready:
    data: bytes
    width: int
    height: int


def ready(data: bytes) -> Ready:
    """Raises `ValueError` or `OSError` for one that can't be opened, or is too large to."""
    with Image.open(io.BytesIO(data), formats=FORMATS) as opened:
        if opened.width * opened.height > _MAX_PIXELS:
            raise ValueError("it's too large")
        photo = opened.format == "JPEG"
        picture = ImageOps.exif_transpose(opened)
        picture.thumbnail((_LONGEST_SIDE, _LONGEST_SIDE))
        out = io.BytesIO()
        if photo:
            picture.convert("RGB").save(out, "JPEG", quality=88)
        else:
            picture.convert("RGBA" if picture.has_transparency_data else "RGB").save(out, "PNG")
        return Ready(out.getvalue(), picture.width, picture.height)
