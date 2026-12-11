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
