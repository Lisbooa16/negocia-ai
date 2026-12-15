from enum import StrEnum


class AuditOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    DENIED = "DENIED"
    FAILURE = "FAILURE"


class AuditActorKind(StrEnum):
    STAFF = "STAFF"
    CONSUMER = "CONSUMER"
    SYSTEM = "SYSTEM"
    DECLARED = "DECLARED"
    ANONYMOUS = "ANONYMOUS"


class AuditAction(StrEnum):
    DASHBOARD_READ = "dashboard.recovery.read"
    PAYMENT_PROJECTION = "payment.projection.initialize"
    PAYMENT_RESERVE = "payment.charge.reserve"
    PAYMENT_CREATE = "payment.charge.create"
    PAYMENT_READ = "payment.charge.read"
    PAYMENT_RECOVER = "payment.charge.recover"
    PAYMENT_WEBHOOK = "payment.webhook.receive"
    PAYMENT_WEBHOOK_PROCESS = "payment.webhook.process"
    PAYMENT_WEBHOOK_CONFLICT = "payment.webhook.conflict"
    PAYMENT_TRANSACTION = "payment.transaction.confirm"
    PAYMENT_MATCH = "payment.reconciliation.match"
    PAYMENT_DIVERGENT = "payment.reconciliation.divergent"
    PAYMENT_ALLOCATION = "payment.allocation.create"
    PAYMENT_OVERDUE = "payment.installment.overdue"
    AGREEMENT_TERMS = "agreement.terms.read"
    AGREEMENT_ACCEPT = "agreement.accept"
    AGREEMENT_CREATE = "agreement.create"
    AGREEMENT_READ = "agreement.read"
    AGREEMENT_RECEIPT = "agreement.receipt.read"
    AGREEMENT_TRANSITION = "agreement.transition"
    NEGOTIATION_HISTORY = "negotiation.history.read"
    NEGOTIATION_COUNTER = "negotiation.offer.counter"
    NEGOTIATION_HANDOFF = "negotiation.handoff"
    NEGOTIATION_OFFER_GENERATE = "negotiation.offer.generate"
    NEGOTIATION_OFFER_READ = "negotiation.offer.read"
    NEGOTIATION_ELIGIBILITY = "negotiation.eligibility"
    NEGOTIATION_START = "negotiation.start"
    NEGOTIATION_READ = "negotiation.read"
    NEGOTIATION_CLOSE = "negotiation.close"
    NEGOTIATION_EXPIRE = "negotiation.expire"
    POLICY_RESOLVE = "policy.resolve"
    POLICY_VERSION_CREATE = "policy.version.create"
    POLICY_VERSION_PUBLISH = "policy.version.publish"
    POLICY_STATUS_CHANGE = "policy.status.change"
    POLICY_CREATE = "policy.create"
    CONSUMER_ACCESS_REQUEST = "consumer.access.request"
    CONSUMER_VERIFICATION_CONFIRM = "consumer.verification.confirm"
    CONSUMER_VERIFICATION_REVOKE = "consumer.verification.revoke"
    CONSUMER_GRANT_ISSUE = "consumer.grant.issue"
    CONSUMER_GRANT_CONSUME = "consumer.grant.consume"
    CONSUMER_GRANT_REVOKE = "consumer.grant.revoke"
    CONSUMER_SESSION_LOGOUT = "consumer.session.logout"
    CONSUMER_DEBT_LIST = "consumer.debt.list"
    CONSUMER_DEBT_READ = "consumer.debt.read"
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
    NO_APPLICABLE_POLICY = "NO_APPLICABLE_POLICY"
    POLICY_CONFLICT = "POLICY_CONFLICT"
    DEBT_NOT_ELIGIBLE = "DEBT_NOT_ELIGIBLE"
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
    PAYMENT = "PAYMENT"
    AGREEMENT = "AGREEMENT"
    NEGOTIATION = "NEGOTIATION"
    POLICY_VERSION = "POLICY_VERSION"
    POLICY = "POLICY"
    CONSUMER_VERIFICATION = "CONSUMER_VERIFICATION"
    CONSUMER_GRANT = "CONSUMER_GRANT"
    CONSUMER_SESSION = "CONSUMER_SESSION"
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
    if action == AuditAction.POLICY_RESOLVE:
        return (
            (outcome == AuditOutcome.SUCCESS and reason is None)
            or (
                outcome == AuditOutcome.DENIED
                and reason
                in {
                    AuditReason.NO_APPLICABLE_POLICY,
                    AuditReason.POLICY_CONFLICT,
                    AuditReason.DEBT_NOT_ELIGIBLE,
                }
            )
            or (outcome == AuditOutcome.FAILURE and reason == AuditReason.PERSISTENCE_FAILURE)
        )
    consumer_actions = {
        AuditAction.PAYMENT_RESERVE,
        AuditAction.PAYMENT_READ,
        AuditAction.AGREEMENT_TERMS,
        AuditAction.AGREEMENT_ACCEPT,
        AuditAction.AGREEMENT_CREATE,
        AuditAction.AGREEMENT_READ,
        AuditAction.AGREEMENT_RECEIPT,
        AuditAction.NEGOTIATION_HISTORY,
        AuditAction.NEGOTIATION_COUNTER,
        AuditAction.NEGOTIATION_HANDOFF,
        AuditAction.NEGOTIATION_OFFER_GENERATE,
        AuditAction.NEGOTIATION_OFFER_READ,
        AuditAction.NEGOTIATION_ELIGIBILITY,
        AuditAction.NEGOTIATION_START,
        AuditAction.NEGOTIATION_READ,
        AuditAction.NEGOTIATION_CLOSE,
        AuditAction.NEGOTIATION_EXPIRE,
        AuditAction.CONSUMER_ACCESS_REQUEST,
        AuditAction.CONSUMER_VERIFICATION_CONFIRM,
        AuditAction.CONSUMER_VERIFICATION_REVOKE,
        AuditAction.CONSUMER_GRANT_ISSUE,
        AuditAction.CONSUMER_GRANT_CONSUME,
        AuditAction.CONSUMER_GRANT_REVOKE,
        AuditAction.CONSUMER_SESSION_LOGOUT,
        AuditAction.CONSUMER_DEBT_LIST,
        AuditAction.CONSUMER_DEBT_READ,
    }
    if action in consumer_actions:
        return (
            (outcome == AuditOutcome.SUCCESS and reason is None)
            or (
                outcome == AuditOutcome.DENIED
                and reason
                in {
                    AuditReason.CSRF_REJECTED,
                    AuditReason.INVALID_CREDENTIALS,
                    AuditReason.NOT_AUTHENTICATED,
                    AuditReason.RATE_LIMITED,
                    AuditReason.RESOURCE_NOT_FOUND_OR_OUT_OF_SCOPE,
                    AuditReason.INVALID_CONTEXT,
                    AuditReason.BUSINESS_RULE_VIOLATION,
                    AuditReason.DUPLICATE_RESOURCE,
                }
            )
            or (
                outcome == AuditOutcome.FAILURE
                and reason
                in {
                    AuditReason.PERSISTENCE_FAILURE,
                    AuditReason.AUTHENTICATION_UNAVAILABLE,
                    AuditReason.RATE_LIMITER_UNAVAILABLE,
                }
            )
        )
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
