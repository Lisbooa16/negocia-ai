import unicodedata
from datetime import datetime, timedelta
from uuid import UUID

from modules.tenancy.domain.entities import normalize_reference
from modules.tenancy.domain.exceptions import InvalidAttributesError

from .exceptions import InvalidPolicyError

MAX_INTEGER = 2**31 - 1


def integer(value: int, minimum: int, maximum: int) -> None:
    if type(value) is not int or not minimum <= value <= maximum:
        raise InvalidPolicyError("Integer outside supported range")


def identity(value: UUID) -> None:
    if not isinstance(value, UUID):
        raise InvalidPolicyError("UUID required")


def utc(value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise InvalidPolicyError("UTC aware timestamp required")


def text(value: str, maximum: int) -> str:
    if not isinstance(value, str) or any(
        unicodedata.category(char) in {"Cc", "Cs", "Cf"} for char in value
    ):
        raise InvalidPolicyError("Invalid text")
    result = value.strip()
    if not result or len(result) > maximum:
        raise InvalidPolicyError("Invalid text length")
    return result


def reference(value: str) -> str:
    value = text(value, 100)
    if not value.isascii():
        raise InvalidPolicyError("ASCII reference required")
    try:
        return normalize_reference(value)
    except InvalidAttributesError:
        raise InvalidPolicyError("Invalid reference") from None
