"""HTTP-facing assigned review issue/revoke adapters (ADR-AIEOS-064 O64-03-A/B)."""

from __future__ import annotations

from uuid import UUID

from aieos.domains.content.application.assigned_review_models import (
    IssueAssignedReviewResult,
    RevokeAssignedReviewResult,
)
from aieos.domains.content.application.audit import MutationAuditProvenance
from aieos.domains.content.application.errors import ReviewAssignmentNotFound
from aieos.domains.content.application.ports import ContentUnitOfWorkFactory
from aieos.domains.content.application.review_assignment_issue import IssueReviewAssignmentService
from aieos.domains.content.application.review_assignment_revoke import (
    RevokeReviewAssignmentService,
)
from aieos.domains.content.domain.identities import (
    ContentId,
    ContentVersionId,
    ReviewAssignmentId,
)
from aieos.platform.events.models import MutationEventContext


class HttpIssueAssignedReviewService:
    def __init__(
        self,
        issue_service: IssueReviewAssignmentService,
        uow_factory: ContentUnitOfWorkFactory,
    ) -> None:
        self._issue_service = issue_service
        self._uow_factory = uow_factory

    def issue(
        self,
        execution_tenant_id: UUID,
        issuer_principal_id: UUID,
        *,
        content_id: ContentId,
        version_id: ContentVersionId,
        reviewer_principal_id: UUID,
        idempotency_key: str,
        event_context: MutationEventContext,
        audit_provenance: MutationAuditProvenance,
    ) -> IssueAssignedReviewResult:
        assignment_id = self._issue_service.issue(
            execution_tenant_id,
            issuer_principal_id,
            content_id=content_id,
            version_id=version_id,
            reviewer_principal_id=reviewer_principal_id,
            idempotency_key=idempotency_key,
            event_context=event_context,
            audit_provenance=audit_provenance,
        )
        with self._uow_factory(execution_tenant_id) as uow:
            assigned = uow.review_assignments.get_assigned(assignment_id)
            if assigned is None:
                raise ReviewAssignmentNotFound("assignment not found after issue")
            return IssueAssignedReviewResult(
                assignment_id=assignment_id,
                content_id=content_id,
                version_id=version_id,
                reviewer_principal_id=assigned.reviewer_principal_id,
                valid_until=assigned.valid_until,
            )


class HttpRevokeAssignedReviewService:
    def __init__(self, revoke_service: RevokeReviewAssignmentService) -> None:
        self._revoke_service = revoke_service

    def revoke(
        self,
        execution_tenant_id: UUID,
        issuer_principal_id: UUID,
        *,
        content_id: ContentId,
        version_id: ContentVersionId,
        assignment_id: ReviewAssignmentId,
        idempotency_key: str,
        event_context: MutationEventContext,
        audit_provenance: MutationAuditProvenance,
    ) -> RevokeAssignedReviewResult:
        self._revoke_service.revoke(
            execution_tenant_id,
            issuer_principal_id,
            content_id=content_id,
            version_id=version_id,
            assignment_id=assignment_id,
            idempotency_key=idempotency_key,
            event_context=event_context,
            audit_provenance=audit_provenance,
        )
        return RevokeAssignedReviewResult(
            assignment_id=assignment_id,
            content_id=content_id,
            version_id=version_id,
        )