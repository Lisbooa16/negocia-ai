from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from .exceptions import AuditValidationError


class AuditSource(StrEnum):
    HTTP = "HTTP"
    CLI = "CLI"
    INTERNAL = "INTERNAL"


@dataclass(frozen=True, slots=True)
class AuditMetadata:
    source: AuditSource = AuditSource.INTERNAL

    def __post_init__(self) -> None:
        if not isinstance(self.source, AuditSource):
            raise AuditValidationError("Invalid audit source")

    @classmethod
    def sanitize(cls, data: Mapping[str, object]) -> "AuditMetadata":
        if set(data) - {"source"}:
            raise AuditValidationError("Unknown metadata field")
        try:
            source = data.get("source", "INTERNAL")
            if not isinstance(source, str):
                raise AuditValidationError("Invalid source type")
            return cls(AuditSource(source))
        except (ValueError, TypeError) as exc:
            raise AuditValidationError("Invalid metadata") from exc

    def as_dict(self) -> dict[str, str]:
        return {"source": self.source.value}
