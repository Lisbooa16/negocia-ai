from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from modules.policy.application.version_commands import (
    CreateVersionCommand,
    PublicationResult,
    VersionFilters,
    VersionPage,
)
from modules.policy.domain.exceptions import InvalidPolicyError
from modules.policy.domain.policy import NegotiationPolicy
from modules.policy.domain.policy_version import NegotiationPolicyVersion, PolicyAggregate
from modules.policy.domain.validation import identity
from modules.tenancy.application.tenant_context import TenantContext


@dataclass(frozen=True, slots=True)
class PolicyFilters:
    creditor_id: UUID | None = None
    portfolio_id: UUID | None = None
    enabled: bool | None = None

    def __post_init__(self) -> None:
        for value in (self.creditor_id, self.portfolio_id):
            if value is not None:
                identity(value)
        if self.enabled is not None and type(self.enabled) is not bool:
            raise InvalidPolicyError("Boolean required")


@dataclass(frozen=True, slots=True)
class PolicyPage:
    results: tuple[PolicyAggregate, ...]
    count: int
    offset: int
    limit: int


class PolicyRepository(Protocol):
    def create_with_initial_version(
        self,
        context: TenantContext,
        policy: NegotiationPolicy,
        version: NegotiationPolicyVersion,
    ) -> PolicyAggregate: ...

    def get_by_id(self, context: TenantContext, policy_id: UUID) -> PolicyAggregate: ...

    def list_page(
        self,
        context: TenantContext,
        filters: PolicyFilters,
        offset: int,
        limit: int,
    ) -> PolicyPage: ...

    def create_version(
        self,
        context: TenantContext,
        policy_id: UUID,
        command: CreateVersionCommand,
    ) -> NegotiationPolicyVersion: ...

    def publish_version(
        self,
        context: TenantContext,
        policy_id: UUID,
        version_id: UUID,
    ) -> PublicationResult: ...

    def change_status(
        self,
        context: TenantContext,
        policy_id: UUID,
        enabled: bool,
    ) -> PolicyAggregate: ...

    def list_versions(
        self,
        context: TenantContext,
        policy_id: UUID,
        filters: VersionFilters,
        offset: int,
        limit: int,
    ) -> VersionPage: ...

    def get_version(
        self,
        context: TenantContext,
        policy_id: UUID,
        version_id: UUID,
    ) -> NegotiationPolicyVersion: ...

    def get_effective_version(
        self,
        context: TenantContext,
        policy_id: UUID,
        as_of: datetime,
    ) -> NegotiationPolicyVersion | None: ...
