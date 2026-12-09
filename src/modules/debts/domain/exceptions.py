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


class InvalidFinancialError(ValueError):
    pass


class ContractNotFoundError(Exception):
    pass


class DebtNotFoundError(Exception):
    pass


class DuplicateContractError(Exception):
    pass


class DuplicateDebtError(Exception):
    pass


class FinancialRelationshipError(Exception):
    pass
