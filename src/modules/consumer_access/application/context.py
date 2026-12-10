from dataclasses import dataclass, field

from modules.consumer_access.domain.entities import ConsumerAccessError, ConsumerPrincipal


@dataclass(frozen=True, slots=True)
class ConsumerContext:
    """A principal alone is not authentication. Adapters must revalidate the credential.

    The transient secret is never serialized or logged. It lets the SQL reader
    reauthenticate direct callers and manually fabricated contexts as well as HTTP.
    """

    principal: ConsumerPrincipal
    credential: str = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if type(self.principal) is not ConsumerPrincipal or not isinstance(self.credential, str):
            raise ConsumerAccessError()
        self.principal.__post_init__()


def require_consumer(context: ConsumerContext) -> None:
    if type(context) is not ConsumerContext:
        raise ConsumerAccessError()
    context.__post_init__()
