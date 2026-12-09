import re
from dataclasses import dataclass, field

from .exceptions import InvalidCustomerError


@dataclass(frozen=True, slots=True)
class CPF:
    digits: str = field(repr=False)

    def __post_init__(self) -> None:
        value = self.digits
        if not isinstance(value, str) or re.fullmatch(r"[0-9]{11}", value) is None:
            raise InvalidCustomerError("Invalid CPF")
        if len(set(value)) == 1:
            raise InvalidCustomerError("Invalid CPF")
        for length in (9, 10):
            total = sum(int(value[i]) * (length + 1 - i) for i in range(length))
            digit = (total * 10) % 11
            if int(value[length]) != (0 if digit == 10 else digit):
                raise InvalidCustomerError("Invalid CPF")

    @classmethod
    def from_value(cls, value: object) -> "CPF":
        if not isinstance(value, str):
            raise InvalidCustomerError("Invalid CPF")
        if re.fullmatch(r"[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}", value):
            value = value.replace(".", "").replace("-", "")
        return cls(value)
