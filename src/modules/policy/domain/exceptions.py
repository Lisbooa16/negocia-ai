class InvalidPolicyError(ValueError):
    pass


class PolicyNotFoundError(Exception):
    pass


class DuplicatePolicyError(Exception):
    pass


class PolicyRelationshipError(Exception):
    pass


class PolicyStateUnavailableError(Exception):
    pass


class PolicyVersionConflictError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)
