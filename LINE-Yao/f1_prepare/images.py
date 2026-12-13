"""Resize any photo the bot stores or shows to a small JPEG."""

from io import BytesIO

from PIL import Image, ImageOps

MAX_PIXELS = 24_000_000


def thumbnail(data: bytes, size: int = 768) -> bytes:
    """EXIF-rotated JPEG at most `size` px on its long side. Transparent areas become white."""
    try:
        with Image.open(BytesIO(data)) as original:
            if original.width * original.height > MAX_PIXELS:
                raise ValueError("Photo resolution is too large.")
            image = ImageOps.exif_transpose(original)
            image.thumbnail((size, size))
            if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
            output = BytesIO()
            image.convert("RGB").save(output, "JPEG", quality=85, optimize=True)
            return output.getvalue()
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError("Invalid medication photo.") from error
