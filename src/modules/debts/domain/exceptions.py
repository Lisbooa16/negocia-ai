class InvalidCustomerError(ValueError):
    """Invalid customer attributes; messages never contain submitted values."""


class CustomerNotFoundError(Exception):
    pass


class DuplicateCustomerError(Exception):
    pass


class CustomerKeyUnavailableError(Exception):
    pass


class InvalidPortfolioError(ValueError):
    pass


class PortfolioNotFoundError(Exception):
    pass


class DuplicatePortfolioError(Exception):
    pass


class InactivePortfolioCreditorError(Exception):
    pass
