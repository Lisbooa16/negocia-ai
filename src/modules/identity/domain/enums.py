from enum import StrEnum


class MembershipRole(StrEnum):
    MANAGER = "MANAGER"
    OPERATOR = "OPERATOR"


class MembershipStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
