class TenancyError(Exception):
    """Expected business failure, safe to expose to operators."""


class InvalidAttributesError(TenancyError):
    pass


class TenantNotFoundError(TenancyError):
    pass


class CreditorNotFoundError(TenancyError):
    pass


class TenantSuspendedError(TenancyError):
    pass


class DuplicateSlugError(TenancyError):
    pass


class DuplicateReferenceError(TenancyError):
    pass


class TenantContextRequiredError(TenancyError):
    pass


class InvalidTenantContextError(TenancyError):
    pass


class TenantScopeViolationError(TenancyError):
    pass
