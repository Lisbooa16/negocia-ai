from enum import StrEnum


class AuditOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    DENIED = "DENIED"
    FAILURE = "FAILURE"


class AuditAction(StrEnum):
    IMPORT_COMPLETE = "import.complete"
    DEBT_BALANCE_UPDATE = "debt.balance.update"
    CONTRACT_CREATE = "contract.create"
    DEBT_CREATE = "debt.create"
    PORTFOLIO_CREATE = "portfolio.create"
    PORTFOLIO_UPDATE = "portfolio.update"
    CUSTOMER_CREATE = "customer.create"
    CUSTOMER_UPDATE = "customer.update"
    LOGIN = "auth.login"
    LOGOUT = "auth.logout"
    ACCESS_DENIED = "access.denied"
    TENANT_CREATE = "tenant.create"
    TENANT_CHANGE_STATUS = "tenant.change_status"
    CREDITOR_CREATE = "creditor.create"
    CREDITOR_UPDATE = "creditor.update"
    CREDITOR_CHANGE_STATUS = "creditor.change_status"
    INVITATION_CREATE = "invitation.create"
    INVITATION_ACCEPT = "invitation.accept"
    INVITATION_REVOKE = "invitation.revoke"
    INVITATION_DELIVERY_FAILED = "invitation.delivery_failed"
    MEMBERSHIP_CREATE = "membership.create"
    MEMBERSHIP_BOOTSTRAP = "membership.bootstrap"
    MEMBERSHIP_CHANGE_ROLE = "membership.change_role"
    MEMBERSHIP_CHANGE_STATUS = "membership.change_status"


class AuditReason(StrEnum):
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    RATE_LIMITED = "RATE_LIMITED"
    AUTHENTICATION_UNAVAILABLE = "AUTHENTICATION_UNAVAILABLE"
    DELIVERY_UNAVAILABLE = "DELIVERY_UNAVAILABLE"
    RATE_LIMITER_UNAVAILABLE = "RATE_LIMITER_UNAVAILABLE"
    NOT_AUTHENTICATED = "NOT_AUTHENTICATED"
    CSRF_REJECTED = "CSRF_REJECTED"
    MEMBERSHIP_DENIED = "MEMBERSHIP_DENIED"
    ROLE_DENIED = "ROLE_DENIED"
    RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE = "RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE"
    INVALID_CONTEXT = "INVALID_CONTEXT"
    DUPLICATE_RESOURCE = "DUPLICATE_RESOURCE"
    BUSINESS_RULE_VIOLATION = "BUSINESS_RULE_VIOLATION"
    PERSISTENCE_FAILURE = "PERSISTENCE_FAILURE"


class AuditTargetType(StrEnum):
    IMPORT = "IMPORT"
    CONTRACT = "CONTRACT"
    DEBT = "DEBT"
    PORTFOLIO = "PORTFOLIO"
    CUSTOMER = "CUSTOMER"
    TENANT = "TENANT"
    CREDITOR = "CREDITOR"
    MEMBERSHIP = "MEMBERSHIP"
    INVITATION = "INVITATION"


def valid_result(action: AuditAction, outcome: AuditOutcome, reason: AuditReason | None) -> bool:
    if outcome == AuditOutcome.SUCCESS:
        return reason is None and action != AuditAction.ACCESS_DENIED
    if outcome == AuditOutcome.FAILURE:
        return (
            reason == AuditReason.PERSISTENCE_FAILURE
            or (action == AuditAction.LOGIN and reason == AuditReason.AUTHENTICATION_UNAVAILABLE)
            or (
                action == AuditAction.INVITATION_DELIVERY_FAILED
                and reason == AuditReason.DELIVERY_UNAVAILABLE
            )
            or (
                action
                in (
                    AuditAction.INVITATION_CREATE,
                    AuditAction.INVITATION_ACCEPT,
                    AuditAction.IMPORT_COMPLETE,
                )
                and reason == AuditReason.RATE_LIMITER_UNAVAILABLE
            )
        )
    if (
        action
        in (
            AuditAction.INVITATION_CREATE,
            AuditAction.INVITATION_ACCEPT,
            AuditAction.IMPORT_COMPLETE,
        )
        and reason == AuditReason.RATE_LIMITED
    ):
        return True
    allowed = {
        AuditAction.LOGIN: {
            AuditReason.INVALID_CREDENTIALS,
            AuditReason.RATE_LIMITED,
            AuditReason.CSRF_REJECTED,
        },
        AuditAction.ACCESS_DENIED: {
            AuditReason.NOT_AUTHENTICATED,
            AuditReason.CSRF_REJECTED,
            AuditReason.MEMBERSHIP_DENIED,
            AuditReason.ROLE_DENIED,
            AuditReason.RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE,
            AuditReason.INVALID_CONTEXT,
        },
    }
    return reason in allowed.get(
        action,
        {
            AuditReason.DUPLICATE_RESOURCE,
            AuditReason.BUSINESS_RULE_VIOLATION,
            AuditReason.INVALID_CONTEXT,
        },
    )
