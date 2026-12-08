from modules.audit.application.ports.audit_writer import AuditWriter
from modules.audit.domain.entities import AuditEvent


class RecordAuditEvent:
    def __init__(self, writer: AuditWriter) -> None:
        self.writer = writer

    def execute(self, event: AuditEvent) -> None:
        event.__post_init__()
        self.writer.append(event)
