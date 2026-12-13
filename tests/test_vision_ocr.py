import pytest
from PIL import Image

from automarc.vision.models import ImageDocumentKind
from automarc.vision.ocr_local import parse_ocr_text, read_ocr


def test_cip():
    book = parse_ocr_text("""Dados Internacionais de Catalogação na Publicação (CIP)
    (Câmara Brasileira do Livro, SP, Brasil)
    Silva, João da, 1960-
    S586t Teoria do livro : uma introdução / João da Silva. -- 2. ed. -- São Paulo : Atlas, 2021.
    220 p. : il. ; 21 cm.
    ISBN 978-0-306-40615-7
    1. Livros 2. Bibliotecas - Brasil I. Título.
    21-12345 CDD-020.1
    CDU: 02(81)""")
    assert book.kind == ImageDocumentKind.CIP
    assert book.title == "Teoria do livro" and book.subtitle == "uma introdução"
    assert book.authors == ["Silva, João da"] and book.responsibility == "João da Silva"
    assert (book.place, book.publisher, book.year) == ("São Paulo", "Atlas", 2021)
    assert book.edition == "2. ed." and book.extent == "220 páginas"
    assert book.illustrations == "il." and book.dimensions == "21 cm"
    assert book.isbns == ["9780306406157"]
    assert book.subjects == ["Livros", "Bibliotecas - Brasil"]
    assert (book.ddc, book.udc) == ("020.1", "02(81)")
    assert book.to_query().author == "Silva, João da"


def test_cip_no_heading_and_same_line_publication():
    book = parse_ocr_text("""Ficha catalográfica
    Histórias de casa / Maria Reis. -- Rio de Janeiro : Lua, 2020.
    ISBN-10: 0-306-40615-2""")
    assert book.authors == ["Maria Reis"]
    assert book.place == "Rio de Janeiro"
    assert book.isbns == ["9780306406157"]


def test_cip_with_wrapped_title_and_edition():
    book = parse_ocr_text("""Catalogação na publicação
    Uma história
    do Brasil / Ana Maria.
    1. ed. — Curitiba : Editora Sul,
    2018.
    105 p.
    ISBN 9780306406158""")
    assert book.title == "Uma história do Brasil"
    assert book.subjects == [] and book.isbns == []
    assert book.edition == "1. ed." and book.year == 2018


@pytest.mark.parametrize(
    "lines",
    [
        "O JARDIM\nMaria Santos\nEditora Sol",
        "Maria Santos\nO JARDIM\nEditora Sol",
        "Título: O JARDIM\nAutora: Maria Santos\nEditora: Editora Sol",
    ],
)
def test_cover(lines):
    book = parse_ocr_text(lines)
    assert book.kind == ImageDocumentKind.COVER and book.title == "O JARDIM"
    assert book.authors == ["Maria Santos"] and book.publisher == "Editora Sol"


def test_back_cover_and_empty():
    book = parse_ocr_text(
        "Uma emocionante história.\nISBN-13 978 0 306 40615 7", ImageDocumentKind.BACK_COVER
    )
    assert book.isbns == ["9780306406157"] and book.title is None
    for text in ("", "123", "ISBN 9780306406158", "CDD 020"):
        assert parse_ocr_text(text).to_query() is None


def test_unaccented_labels_and_spaced_ean():
    book = parse_ocr_text("""Dados Internacionais de Catalogacao na Publicacao
    (Camara Brasileira do Livro, SP, Brasil)
    Silva, Joao
    S586t Teoria do livro / Joao Silva.
    2a edicao -- Sao Paulo : Atlas, 2021.
    220 paginas
    9 780306 406157""")
    assert book.kind == ImageDocumentKind.CIP and book.title == "Teoria do livro"
    assert book.authors == ["Silva, Joao"] and book.extent == "220 páginas"
    assert book.edition == "2a edicao" and book.isbns == ["9780306406157"]


def test_injected_engine():
    def engine(image):
        assert image.mode == "L"
        return [[[], "ruído", 0.25], [[], "Título: Um livro", 0.97]], [0.1]

    image = Image.new("RGB", (10, 10))
    assert read_ocr(image, engine=engine).title == "Um livro"
    assert read_ocr(image, engine=lambda _: (None, None)).to_query() is None
