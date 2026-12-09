from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from modules.identity.domain.enums import MembershipRole, MembershipStatus

from .exceptions import AuditValidationError


class AuditSource(StrEnum):
    HTTP = "HTTP"
    CLI = "CLI"
    INTERNAL = "INTERNAL"


@dataclass(frozen=True, slots=True)
class AuditMetadata:
    source: AuditSource = AuditSource.INTERNAL
    previous_role: MembershipRole | None = None
    new_role: MembershipRole | None = None
    previous_status: MembershipStatus | None = None
    new_status: MembershipStatus | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.source, AuditSource):
            raise AuditValidationError("Invalid audit source")
        for previous, new, enum in (
            (self.previous_role, self.new_role, MembershipRole),
            (self.previous_status, self.new_status, MembershipStatus),
        ):
            if previous is None and new is None:
                continue
            if not isinstance(previous, enum) or not isinstance(new, enum):
                raise AuditValidationError("Invalid membership transition")

    @classmethod
    def sanitize(cls, data: Mapping[str, object]) -> "AuditMetadata":
        if set(data) - {"source", "previous_role", "new_role", "previous_status", "new_status"}:
            raise AuditValidationError("Unknown metadata field")
        try:
            source = data.get("source", "INTERNAL")
            if not isinstance(source, str):
                raise AuditValidationError("Invalid source type")

            def role(key: str) -> MembershipRole | None:
                value = data.get(key)
                return MembershipRole(str(value)) if value is not None else None

            def status(key: str) -> MembershipStatus | None:
                value = data.get(key)
                return MembershipStatus(str(value)) if value is not None else None

            return cls(
                AuditSource(source),
                role("previous_role"),
                role("new_role"),
                status("previous_status"),
                status("new_status"),
            )
        except (ValueError, TypeError) as exc:
            raise AuditValidationError("Invalid metadata") from exc

    def as_dict(self) -> dict[str, str]:
        result = {"source": self.source.value}
        for field in ("previous_role", "new_role", "previous_status", "new_status"):
            value = getattr(self, field)
            if value is not None:
                result[field] = value.value
        return result
