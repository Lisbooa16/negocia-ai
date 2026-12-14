from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class OutboxEnvelope:
    id: UUID
    tenant_id: UUID
    aggregate_id: UUID
    aggregate_version: int
    event_type: str
    schema_version: int
    occurred_at: datetime
    correlation_id: UUID
    payload_json: str = field(repr=False)


class EventPublisher(Protocol):
    def publish(self, envelope: OutboxEnvelope) -> None:
        """ACK after durable acceptance; destination deduplicates by stable envelope.id."""
        ...
