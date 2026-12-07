"""Assigned-reviews exact-version private read (ADR-AIEOS-064 O64-03-C / O64-07)."""

from __future__ import annotations

from uuid import UUID

from aieos.domains.content.application.assigned_review_models import AssignedReviewReadModel
from pydantic import ValidationError

from aieos.domains.content.application.errors import (
    ContentApplicationError,
    ContentPayloadInvalid,
    ContentVersionNotFound,
    ReviewAssignmentConflict,
    ReviewAssignmentForbidden,
    ReviewAssignmentNotAllowed,
    ReviewForbidden,
)
from aieos.domains.content.application.ports import ContentUnitOfWorkFactory
from aieos.domains.content.application.review_assignment_bound_mutations import (
    AssignmentBoundMutationDependencies,
    assignment_bound_deps_configured,
)
from aieos.domains.content.application.review_assignment_guard import (
    ReviewerUseGuardContext,
    ReviewerUseGuardDependencies,
    enforce_reviewer_use_guard,
)
from aieos.domains.content.application.review_assignment_state import (
    resolve_slot_active_assignment,
)
from aieos.domains.content.application.worksheet_reviewer_projection import (
    ReviewerWorksheetAttestationOutcome,
    ReviewerWorksheetAttestationSummary,
    materialize_reviewer_worksheet_body,
)
from aieos.domains.content.domain.identities import ContentId, ContentVersionId
from aieos.domains.education.schema import WORKSHEET_SCHEMA_ID, WORKSHEET_SCHEMA_VERSION_V2
from aieos.domains.teaching.application.errors import (
    ClassRefNotAssignable,
    SchoolContextContractError,
    SchoolContextUnavailable,
)
from aieos.platform.security import UnauthorizedError
from aieos.platform.security.context import AuthorizationUnavailableError

_READ_DENIED_EXCEPTIONS = (
    ReviewAssignmentForbidden,
    ReviewAssignmentNotAllowed,
    ReviewAssignmentConflict,
    ReviewForbidden,
    UnauthorizedError,
    ClassRefNotAssignable,
)


def _deny_not_visible() -> ContentVersionNotFound:
    return ContentVersionNotFound(
        "Assigned review is not visible for the requested resource"
    )


def _guard_deps(
    deps: AssignmentBoundMutationDependencies,
) -> ReviewerUseGuardDependencies:
    return ReviewerUseGuardDependencies(
        assign_authorization=deps.assign_authorization,
        authorization=deps.review_authorization,
        principal_classification=deps.principal_classification,
        reviewer_eligibility=deps.reviewer_eligibility,
        issuer_class_authority=deps.issuer_class_authority,
        clock=deps.clock,
    )


def _attestation_summary(stored) -> ReviewerWorksheetAttestationSummary | None:
    if stored is None:
        return None
    return ReviewerWorksheetAttestationSummary(
        attestation_id=str(stored.attestation_id.value),
        payload_digest=stored.payload_digest,
        qa_policy_version=stored.qa_policy_version,
        per_question_outcomes=tuple(
            ReviewerWorksheetAttestationOutcome(
                question_id=outcome.question_id,
                hard_block_clear=outcome.hard_block_clear,
                human_review_pass=outcome.human_review_pass,
            )
            for outcome in stored.per_question_outcomes
        ),
    )


class GetAssignedReviewService:
    def __init__(
        self,
        uow_factory: ContentUnitOfWorkFactory,
        *,
        assignment_bound: AssignmentBoundMutationDependencies | None,
    ) -> None:
        self._uow_factory = uow_factory
        self._assignment_bound = assignment_bound

    def get(
        self,
        execution_tenant_id: UUID,
        principal_id: UUID,
        *,
        effective_actor_id: UUID,
        content_id: ContentId,
        version_id: ContentVersionId,
    ) -> AssignedReviewReadModel:
        if not assignment_bound_deps_configured(self._assignment_bound):
            raise SchoolContextUnavailable(
                "Assigned review is not composed in this runtime"
            )
        deps = self._assignment_bound
        assert deps is not None
        try:
            with self._uow_factory(execution_tenant_id) as uow:
                head = uow.contents.get_head_for_update(content_id)
                if head is None or head.tenant_id != execution_tenant_id:
                    raise _deny_not_visible()
                effect_at = deps.clock()
                active = resolve_slot_active_assignment(
                    uow.review_assignments,
                    tenant_id=execution_tenant_id,
                    content_id=content_id,
                    version_id=version_id,
                    now=effect_at,
                )
                if active is None:
                    raise _deny_not_visible()
                active_assignment, _ = enforce_reviewer_use_guard(
                    uow,
                    ctx=ReviewerUseGuardContext(
                        execution_tenant_id=execution_tenant_id,
                        principal_id=principal_id,
                        effective_actor_id=effective_actor_id,
                        content_id=content_id,
                        version_id=version_id,
                        assignment_id=active.assignment_id,
                    ),
                    deps=_guard_deps(deps),
                )
                version = uow.versions.get(version_id)
                if version is None:
                    raise _deny_not_visible()
                if str(version.schema_id) != WORKSHEET_SCHEMA_ID:
                    raise _deny_not_visible()
                if int(version.schema_version) != WORKSHEET_SCHEMA_VERSION_V2:
                    raise _deny_not_visible()
                attestation_row = uow.worksheet_hint_attestations.get_for_version(
                    content_id, version_id
                )
                try:
                    worksheet = materialize_reviewer_worksheet_body(
                        version.payload.body,
                        attestation=_attestation_summary(attestation_row),
                    )
                except (ValidationError, ContentPayloadInvalid) as exc:
                    raise _deny_not_visible() from exc
                return AssignedReviewReadModel(
                    content_id=content_id,
                    version_id=version_id,
                    assignment_id=active_assignment.assignment_id,
                    reviewer_principal_id=active_assignment.reviewer_principal_id,
                    issuer_principal_id=active_assignment.issuer_principal_id,
                    valid_until=active_assignment.valid_until,
                    stewardship_state=head.stewardship_state,
                    aggregate_revision=int(head.aggregate_revision),
                    schema_id=str(version.schema_id),
                    schema_version=int(version.schema_version),
                    worksheet=worksheet,
                )
        except _READ_DENIED_EXCEPTIONS as exc:
            raise _deny_not_visible() from exc
        except SchoolContextContractError as exc:
            raise SchoolContextUnavailable(
                "School context authority is unavailable"
            ) from exc
        except (SchoolContextUnavailable, AuthorizationUnavailableError):
            raise
        except ContentApplicationError:
            raise