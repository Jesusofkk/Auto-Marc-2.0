"""Windows x64: uv run --locked --with pyinstaller==6.22.3 scripts/build_windows.py"""

import hashlib
import platform
import shutil
import subprocess
import sys
import tomllib
from importlib.util import find_spec
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DIST = ROOT / "dist"
RELEASE = DIST / "release"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
NAME = f"AutoMARC-{VERSION}-windows-x64"
ICON = BUILD / "automarc.ico"


def make_icon() -> None:
    """Reproduz o monograma M21 do favicon.svg em seis resoluções."""
    image = Image.new("RGBA", (1024, 1024))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 1023, 1023), 224, fill="#1b4d5c")
    font = ImageFont.truetype("consolab.ttf", 416)
    draw.text((512, 672), "M21", font=font, anchor="ms", fill="white")
    image.save(ICON, sizes=[(n, n) for n in (16, 32, 48, 64, 128, 256)])


def freeze(mode: str) -> None:
    name = NAME if mode == "onefile" else "AutoMARC"
    args = [
        sys.executable, "-m", "PyInstaller", f"--{mode}", "--windowed", "--noconfirm",
        "--noupx", "--name", name, "--icon", str(ICON), "--paths", "src",
        "--distpath", str(RELEASE if mode == "onefile" else DIST),
        "--workpath", str(BUILD / mode), "--specpath", str(BUILD),
    ]
    for folder in ("data", "web/templates", "web/static"):
        args.extend(["--add-data", f"{ROOT / 'src/automarc' / folder};automarc/{folder}"])
    args.extend(["--add-data", f"{ICON};automarc/web/static"])
    for package in (
        "rapidocr_onnxruntime",
        "onnxruntime",
        "zxingcpp",
        "certifi",
        "pymarc",
        "pillow_heif",
        "webview",
        "pythonnet",
        "clr_loader",
        "proxy_tools",
    ):
        args.extend(["--collect-all", package])
    # A wheel do zxing-cpp instala o runtime C++ ao lado do pacote Python.
    libs = Path(find_spec("zxingcpp").origin).parent.parent / "zxing_cpp.libs"
    for dll in libs.glob("*.dll"):
        args.extend(["--add-binary", f"{dll};zxing_cpp.libs"])
    for module in (
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan.on",
        "websockets",
        "cryptography",
        "lxml",
        "segno",
        "clr",
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
    ):
        args.extend(["--hidden-import", module])
    subprocess.run([*args, "src/automarc/main.py"], cwd=ROOT, check=True)


def main() -> None:
    if sys.platform != "win32" or platform.machine() != "AMD64" or sys.maxsize <= 2**32:
        raise SystemExit("Use Python x64 no Windows x64.")
    if (DIST / "AutoMARC" / "data").exists() or (DIST / "AutoMARC" / "portable.flag").exists():
        raise SystemExit("Mova a cópia portátil de dist/AutoMARC antes de recompilar.")
    BUILD.mkdir(exist_ok=True)
    RELEASE.mkdir(parents=True, exist_ok=True)
    make_icon()
    freeze("onedir")
    archive = shutil.make_archive(str(RELEASE / NAME), "zip", DIST, "AutoMARC")
    freeze("onefile")
    lines = []
    for artifact in (Path(archive), RELEASE / f"{NAME}.exe"):
        with artifact.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines.append(f"{digest}  {artifact.name}\n")
    (RELEASE / "SHA256SUMS.txt").write_text("".join(lines), encoding="ascii", newline="\n")
    print("".join(lines), end="")


if __name__ == "__main__":
    main()
