from typing import Protocol


class LoginRateLimiter(Protocol):
    def consume(self, identifier: str, origin: str) -> None:
        """Atomically consume both quotas or raise LoginLimitedError/LoginUnavailableError."""
        ...
