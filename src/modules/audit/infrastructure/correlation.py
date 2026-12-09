from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID, uuid4

_current: ContextVar[UUID | None] = ContextVar("audit_correlation", default=None)


def correlation_id() -> UUID:
    return _current.get() or uuid4()


@contextmanager
def correlation_scope(value: UUID | None = None) -> Iterator[UUID]:
    value = value or uuid4()
    token = _current.set(value)
    try:
        yield value
    finally:
        _current.reset(token)
