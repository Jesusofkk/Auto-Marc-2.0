"""Entrada de imagem compartilhada pela cascata e detecção local de EAN-13."""

from io import BytesIO
from pathlib import Path

import zxingcpp
from PIL import Image, ImageOps

from automarc.config import Settings
from automarc.marc.isbn import is_valid_isbn

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:
    pillow_heif = None  # type: ignore[assignment]

type ImageInput = bytes | str | Path

_ALLOWED_FORMATS = (
    "JPEG",
    "PNG",
    "WEBP",
    "AVIF",
    "HEIF",
    "BMP",
    "TIFF",
    "GIF",
    "JPEG2000",
)


def _describe_unrecognized(raw: bytes) -> str:
    head = raw[:16]
    if head.startswith(b"%PDF"):
        return "Arquivo PDF não é aceito aqui; envie uma imagem (JPG, PNG, WEBP, AVIF ou HEIC)."
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12].decode("ascii", errors="ignore")
        return f"Formato de imagem não suportado ({brand}); tente converter para JPG ou PNG."
    return "Imagem inválida, corrompida ou em formato não suportado."


def prepare_image(source: ImageInput, settings: Settings | None = None) -> Image.Image:
    """Limita o arquivo e os pixels antes de descompactar. Descarta metadados da câmera."""
    settings = settings or Settings()
    if isinstance(source, bytes):
        raw = source
    else:
        with Path(source).open("rb") as stream:
            raw = stream.read(settings.vision_max_bytes + 1)
    if len(raw) > settings.vision_max_bytes:
        raise ValueError("Arquivo de imagem acima do limite de tamanho permitido.")
    prev_limit = Image.MAX_IMAGE_PIXELS
    if prev_limit is not None and prev_limit < settings.vision_max_pixels:
        Image.MAX_IMAGE_PIXELS = settings.vision_max_pixels
    try:
        with Image.open(BytesIO(raw), formats=_ALLOWED_FORMATS) as image:
            if image.width * image.height > settings.vision_max_pixels:
                raise ValueError("Imagem acima do limite de resolução (pixels) permitido.")
            size = settings.vision_max_side
            image.thumbnail((size, size), Image.Resampling.LANCZOS)
            try:
                oriented = ImageOps.exif_transpose(image)
            except Exception:
                oriented = image
            if oriented.has_transparency_data:
                rgba = oriented.convert("RGBA")
                result = Image.new("RGB", rgba.size, "white")
                result.paste(rgba, mask=rgba.getchannel("A"))
            else:
                result = oriented.convert("RGB")
            result.info.clear()
            return result
    except Image.DecompressionBombError as exc:
        raise ValueError("Imagem acima do limite de resolução (pixels) permitido.") from exc
    except (OSError, SyntaxError) as exc:
        raise ValueError(_describe_unrecognized(raw)) from exc


def read_barcodes(image: Image.Image) -> list[str]:
    gray = ImageOps.grayscale(image)
    w, h = gray.size
    candidates = [
        gray,
        ImageOps.autocontrast(gray),
        gray.rotate(90, expand=True),
        gray.crop((0, h // 2, w, h)),
        gray.crop((0, 0, w, h // 2)),
    ]
    for candidate in candidates:
        codes = zxingcpp.read_barcodes(candidate, formats=zxingcpp.EAN13)
        isbns = [c.text for c in codes if len(c.text) == 13 and is_valid_isbn(c.text)]
        if isbns:
            return list(dict.fromkeys(isbns))
    return []
