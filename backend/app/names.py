"""Limits for short names shown throughout the room UI."""

from typing import Annotated
from unicodedata import normalize

from pydantic import BeforeValidator, StringConstraints

SHORT_NAME_LIMIT = 20


def validated_text(value: str) -> str:
    if '\x00' in value:
        raise ValueError('Văn bản không được chứa ký tự NUL')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        raise ValueError('Văn bản phải là Unicode hợp lệ') from None
    return value


def normalize_name(value: object) -> object:
    return normalize("NFC", validated_text(value)) if isinstance(value, str) else value


ShortName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=SHORT_NAME_LIMIT),
    BeforeValidator(normalize_name),
]
