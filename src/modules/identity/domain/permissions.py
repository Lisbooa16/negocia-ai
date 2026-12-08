from types import MappingProxyType

from .enums import MembershipRole

ROLE_PERMISSIONS = MappingProxyType(
    {
        MembershipRole.MANAGER: frozenset(
            {
                "creditor:list",
                "creditor:read",
                "creditor:create",
                "creditor:update",
                "membership:list",
                "membership:manage",
                "audit:read",
            }
        ),
        MembershipRole.OPERATOR: frozenset({"creditor:list", "creditor:read"}),
    }
)


def permits(role: str, action: str) -> bool:
    try:
        return action in ROLE_PERMISSIONS[MembershipRole(role)]
    except (ValueError, TypeError, KeyError):
        return False
