class IdentityError(Exception):
    pass


class InvalidMembershipError(IdentityError):
    pass


class AccessDeniedError(IdentityError):
    """The public response must not disclose the denial reason."""

    def __init__(self, reason: str = "membership") -> None:
        self.reason = reason
        super().__init__("Permission denied.")


class BootstrapConflictError(IdentityError):
    pass


class InvalidCredentialsError(IdentityError):
    pass


class LoginUnavailableError(IdentityError):
    pass


class LoginLimitedError(IdentityError):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after
        super().__init__("Too many login attempts.")


class LastManagerError(Exception):
    pass


class InvitationLimitedError(LoginLimitedError):
    pass


class InvitationUnavailableError(LoginUnavailableError):
    pass
