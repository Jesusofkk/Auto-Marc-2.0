"""ISBN de livros. A forma canônica de armazenamento é ISBN-13."""

import re


def clean_isbn(value: str) -> str:
    """Retira rótulo e separadores, sem esconder letras ou dígitos indevidos."""
    value = re.sub(r"^\s*ISBN(?:-1[03])?\s*:?\s*", "", value, flags=re.I)
    return re.sub(r"[\s‐‑–—-]", "", value).upper()


def _check13(body: str) -> str:
    return str(-sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(body)) % 10)


def _check10(body: str) -> str:
    digit = -sum(int(d) * (10 - i) for i, d in enumerate(body)) % 11
    return "X" if digit == 10 else str(digit)


def is_valid_isbn(value: str) -> bool:
    isbn = clean_isbn(value)
    if re.fullmatch(r"[0-9]{9}[0-9X]", isbn):
        return isbn != "0000000000" and isbn[-1] == _check10(isbn[:-1])
    if re.fullmatch(r"97[89][0-9]{10}", isbn) and not isbn.startswith("9790"):
        # 979-0 é reservado ao ISMN (música impressa).
        return isbn[-1] == _check13(isbn[:-1])
    return False


def to_isbn13(value: str) -> str:
    isbn = clean_isbn(value)
    if not is_valid_isbn(value):
        raise ValueError(f"ISBN inválido: {value!r}")
    if len(isbn) == 13:
        return isbn
    body = "978" + isbn[:-1]
    return body + _check13(body)


def to_isbn10(value: str) -> str:
    isbn = to_isbn13(value)
    if isbn.startswith("979"):
        raise ValueError("ISBN com prefixo 979 não possui equivalente ISBN-10")
    body = isbn[3:-1]
    return body + _check10(body)
