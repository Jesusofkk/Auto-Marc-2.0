"""RapidOCR local e heurísticas para capas e catalogação na publicação (CIP)."""

import re
from collections.abc import Callable
from functools import cache
from threading import Lock

from PIL import Image, ImageOps

from automarc.sources.base import extent, year_of

from .models import ExtractedBookData, ImageDocumentKind

type OCREngine = Callable[[Image.Image], tuple[list | None, object]]
_lock = Lock()


@cache
def _engine() -> OCREngine:
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


_ISBN = re.compile(
    r"(?<!\d)(?:9 *7 *[89](?:[ ‐‑–—-]*\d){10}|\d(?:[ ‐‑–—-]*\d){8}[ ‐‑–—-]*[\dX])(?!\d)", re.I
)
# O modelo local pode suprimir acentos. Aceitar esses rótulos sem alterar a transcrição.
_CIP = re.compile(
    r"\bCIP\b|cataloga[çc][ãa]o na publica[çc][ãa]o|ficha catalogr[áa]fica|\b(?:CDD|CDU)\b",
    re.I,
)
_EDITION = re.compile(r"\b\d{1,3}\s*\.?\s*[ªaº]?\s*ed(?:i[çc][ãa]o|\.)?(?!\w)", re.I)
_PUBLICATION = re.compile(
    r"(?:^|--|[–—]|\.\s+)\s*(?P<place>[^\d:/;.\n–—-][^\d:/;.\n–—]{1,59}?)\s*:\s*"
    r"(?P<publisher>[^:/;]{1,100}?),\s*(?P<year>[12]\d{3})\b",
    re.M,
)
_CLASS = re.compile(r"\b(CDD|CDU)\s*[:–—-]?\s*(\d[\d.:/()+-]*)", re.I)
_CUTTER = re.compile(r"^[A-Z]\d{2,4}[a-z]?\b\s*", re.I)
_HEADERS = re.compile(
    r"^(?:dados internacionais|\(?c[âa]mara brasileira|biblioteca |"
    r"bibliotec[áa]ri[oa]|elabora[çcd]|[íi]ndices para|ISBN|inclui |bibliografia|"
    r"\d+\s*(?:p\.|p[áa]ginas|cm)|\d+\.\s|\d+-\d+|[IVX]+\.\s)",
    re.I,
)


def _description(lines: list[str], data: dict, cip: bool) -> None:
    """Isola a área de título antes da edição e do pé de imprensa."""
    candidates = []
    for line in lines:
        line = _CUTTER.sub("", line) if cip else line
        if not line or _HEADERS.search(line) or _CIP.search(line) or _ISBN.search(line):
            continue
        if not cip and (label := re.match(r"^(autora?|editora|t[íi]tulo)\s*:\s*(.+)", line, re.I)):
            key = label[1].lower()
            if key.startswith("autor"):
                data["authors"] = [label[2]]
            elif key == "editora":
                data["publisher"] = label[2]
            else:
                candidates.insert(0, label[2])
            continue
        if not cip and re.match(r"^editora\s+", line, re.I):
            data["publisher"] = line
            continue
        if cip and not candidates and re.fullmatch(r"[^,/:\d]+,\s*[^/:]+", line):
            data["authors"] = [re.sub(r",?\s*\d{4}[-–\d]*$", "", line).strip()]
            continue
        line = _EDITION.split(line, 1)[0].strip(" .-–—")
        if line and any(c.isalpha() for c in line):
            candidates.append(line)
        if "/" in line and line.split("/", 1)[1].strip():
            break
    if not candidates:
        return
    # A capa sem rótulos é ambígua. Só use uma segunda linha curta como autoria.
    if not cip and len(candidates) == 2 and "authors" not in data:
        first, second = candidates
        if first.istitle() and second.isupper():
            first, second = second, first
        if 2 <= len(second.split()) <= 6 and not re.search(r"[.:;!?/]", second):
            data["authors"] = [second]
        candidates = [first]
    description = " ".join(candidates) if cip else candidates[0]
    work, _, credit = description.partition("/")
    title, _, subtitle = work.partition(":")
    if title.strip():
        data["title"] = title.strip()
    if subtitle.strip():
        data["subtitle"] = subtitle.strip()
    if credit := credit.strip(" .-–—"):
        data["responsibility"] = credit
        data.setdefault("authors", [credit.split(";")[0].strip()])


def _subjects(text: str) -> list[str]:
    start = re.search(r"(?<!\S)1\.\s+(?!ed\b)(?=[^\W\d_])", text, re.I)
    if not start:
        return []
    section = re.split(
        r"\b[IVX]+\.\s|\b(?:CDD|CDU)\b|[íi]ndices para|\d{2}-\d{4,}",
        text[start.start() :],
        maxsplit=1,
        flags=re.I,
    )[0]
    parts = re.split(r"(?:^|\s)\d{1,2}\.\s+(?=[^\W\d_])", section)
    return list(dict.fromkeys(s for part in parts[1:] if (s := part.strip(" .;"))))


def parse_ocr_text(
    text: str, kind: ImageDocumentKind = ImageDocumentKind.UNKNOWN
) -> ExtractedBookData:
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    text = "\n".join(lines)
    if kind == ImageDocumentKind.UNKNOWN:
        kind = ImageDocumentKind.CIP if _CIP.search(text) else ImageDocumentKind.COVER
    cip = kind == ImageDocumentKind.CIP
    numbers = _ISBN.findall(re.sub(r"ISBN\s*[-–]?\s*1[03]\b\s*:?", "ISBN ", text, flags=re.I))
    data = {"kind": kind, "isbns": numbers}
    if edition := _EDITION.search(text):
        data["edition"] = edition[0]
    if pages := re.search(r"\b(\d+)\s*(?:p\.|p[áa]ginas\b)", text, re.I):
        data["extent"] = extent(pages[1])
    if size := re.search(r"\b\d+(?:,\d+)?\s*cm\b", text, re.I):
        data["dimensions"] = size[0]
    if re.search(r"\bil\.", text, re.I):
        data["illustrations"] = "il."
    for label, number in _CLASS.findall(text):
        data["ddc" if label.upper() == "CDD" else "udc"] = number.rstrip(".")
    if cip:
        data["subjects"] = _subjects(text)
    if publication := _PUBLICATION.search(text):
        place = publication["place"].strip(" .-")
        if place:
            data["place"] = place
        data["publisher"] = " ".join(publication["publisher"].split())
        data["year"] = int(publication["year"])
        lines = text[: publication.start()].splitlines()
    elif year := re.search(r"(?m)^(?:©\s*)?[12]\d{3}\.?$", text):
        data["year"] = year_of(year[0])
    if kind != ImageDocumentKind.BACK_COVER:
        _description(lines, data, cip)
    return ExtractedBookData.model_validate(data)


def read_ocr(
    image: Image.Image,
    *,
    engine: OCREngine | None = None,
    kind: ImageDocumentKind = ImageDocumentKind.UNKNOWN,
    min_confidence: float = 0.5,
) -> ExtractedBookData:
    gray = ImageOps.autocontrast(ImageOps.grayscale(image))
    if engine is None:
        # RapidOCR mantém parâmetros mutáveis. Compartilhar a instância de forma serial.
        with _lock:
            rows, _ = _engine()(gray)
    else:
        rows, _ = engine(gray)
    lines = [row[1] for row in rows or [] if float(row[2]) >= min_confidence]
    return parse_ocr_text("\n".join(lines), kind)
