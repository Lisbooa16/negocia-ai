class InvalidCustomerError(ValueError):
    """Invalid customer attributes; messages never contain submitted values."""


class CustomerNotFoundError(Exception):
    pass


class DuplicateCustomerError(Exception):
    pass


class CustomerKeyUnavailableError(Exception):
    pass
