from io import BytesIO

import pytest
import zxingcpp
from PIL import Image

from automarc.config import Settings
from automarc.vision.barcode import prepare_image, read_barcodes


@pytest.mark.parametrize(
    "number,expected",
    [("9780306406157", ["9780306406157"]), ("4006381333931", []), ("9790000000001", [])],
)
def test_real_ean(number, expected):
    code = zxingcpp.create_barcode(number, zxingcpp.EAN13)
    pixels = zxingcpp.write_barcode_to_image(code, scale=3)
    image = Image.frombytes("L", pixels.shape[::-1], bytes(pixels))
    assert read_barcodes(image.transpose(Image.Transpose.ROTATE_90)) == expected


def test_exif_and_limits(tmp_path):
    path = tmp_path / "camera.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (400, 200)).save(path, exif=exif)
    image = prepare_image(path, Settings(vision_max_side=100))
    assert image.size == (50, 100)
    assert not image.info and image.mode == "RGB"
    with pytest.raises(ValueError, match="pixels"):
        prepare_image(path, Settings(vision_max_pixels=100))
    with pytest.raises(ValueError, match="bytes"):
        prepare_image(path.read_bytes(), Settings(vision_max_bytes=20))


def test_transparency_and_invalid_input():
    buffer = BytesIO()
    Image.new("RGBA", (50, 50)).save(buffer, "PNG")
    image = prepare_image(buffer.getvalue())
    assert image.getpixel((0, 0)) == (255, 255, 255)
    assert not read_barcodes(image)
    with pytest.raises(ValueError, match="Imagem inválida"):
        prepare_image(b"texto")
