from types import MappingProxyType

from .enums import MembershipRole

ROLE_PERMISSIONS = MappingProxyType(
    {
        MembershipRole.MANAGER: frozenset(
            {
                "dashboard:read",
                "negotiation:history:read",
                "policy:candidates:read",
                "policy:resolve",
                "policy:list",
                "policy:read",
                "policy:version:read",
                "creditor:list",
                "contract:list",
                "contract:read",
                "debt:list",
                "debt:read",
                "portfolio:list",
                "portfolio:read",
                "contract:create",
                "debt:create",
                "debt:import",
                "debt:import:read",
                "debt:balance:update",
                "debt:history:read",
                "portfolio:create",
                "portfolio:update",
                "customer:list",
                "customer:read",
                "customer:create",
                "customer:update",
                "creditor:read",
                "policy:create",
                "policy:version:create",
                "policy:version:publish",
                "policy:manage",
                "creditor:create",
                "creditor:update",
                "membership:list",
                "membership:manage",
                "audit:read",
            }
        ),
        MembershipRole.OPERATOR: frozenset(
            {
                "negotiation:history:read",
                "policy:candidates:read",
                "policy:resolve",
                "debt:history:read",
                "policy:list",
                "policy:read",
                "policy:version:read",
                "creditor:list",
                "creditor:read",
                "customer:list",
                "customer:read",
                "contract:list",
                "contract:read",
                "debt:list",
                "debt:read",
                "portfolio:list",
                "portfolio:read",
            }
        ),
    }
)


def permits(role: str, action: str) -> bool:
    try:
        return action in ROLE_PERMISSIONS[MembershipRole(role)]
    except (ValueError, TypeError, KeyError):
        return False
