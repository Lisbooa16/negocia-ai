from typing import Protocol

from modules.audit.domain.entities import AuditEvent


class AuditWriter(Protocol):
    def append(self, event: AuditEvent) -> None: ...
