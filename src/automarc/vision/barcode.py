"""Entrada de imagem compartilhada pela cascata e detecção local de EAN-13."""

from io import BytesIO
from pathlib import Path

import zxingcpp
from PIL import Image, ImageOps

from automarc.config import Settings
from automarc.marc.isbn import is_valid_isbn

type ImageInput = bytes | str | Path


def prepare_image(source: ImageInput, settings: Settings | None = None) -> Image.Image:
    """Limita o arquivo e os pixels antes de descompactar. Descarta metadados da câmera."""
    settings = settings or Settings()
    if isinstance(source, bytes):
        raw = source
    else:
        with Path(source).open("rb") as stream:
            raw = stream.read(settings.vision_max_bytes + 1)
    if len(raw) > settings.vision_max_bytes:
        raise ValueError("Arquivo de imagem acima do limite de bytes")
    try:
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP", "BMP", "TIFF")) as image:
            if image.width * image.height > settings.vision_max_pixels:
                raise ValueError("Imagem acima do limite de pixels")
            size = settings.vision_max_side
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            oriented = ImageOps.exif_transpose(image)
            if oriented.has_transparency_data:
                rgba = oriented.convert("RGBA")
                result = Image.new("RGB", rgba.size, "white")
                result.paste(rgba, mask=rgba.getchannel("A"))
            else:
                result = oriented.convert("RGB")
            result.info.clear()
            return result
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Imagem inválida, corrompida ou grande demais") from exc


def read_barcodes(image: Image.Image) -> list[str]:
    gray = ImageOps.grayscale(image)
    for candidate in (gray, ImageOps.autocontrast(gray)):
        codes = zxingcpp.read_barcodes(candidate, formats=zxingcpp.EAN13)
        isbns = [c.text for c in codes if len(c.text) == 13 and is_valid_isbn(c.text)]
        if isbns:
            return list(dict.fromkeys(isbns))
    return []
