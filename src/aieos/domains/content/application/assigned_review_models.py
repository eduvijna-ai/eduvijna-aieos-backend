"""Read models for governed assigned-reviews HTTP (ADR-AIEOS-064 O64-07)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from aieos.domains.content.application.worksheet_reviewer_projection import (
    ReviewerWorksheetReviewBody,
)
from aieos.domains.content.domain.identities import (
    ContentId,
    ContentVersionId,
    ReviewAssignmentId,
)


@dataclass(frozen=True, slots=True)
class AssignedReviewReadModel:
    content_id: ContentId
    version_id: ContentVersionId
    assignment_id: ReviewAssignmentId
    reviewer_principal_id: UUID
    issuer_principal_id: UUID
    valid_until: datetime
    stewardship_state: str
    aggregate_revision: int
    schema_id: str
    schema_version: int
    worksheet: ReviewerWorksheetReviewBody


@dataclass(frozen=True, slots=True)
class IssueAssignedReviewResult:
    assignment_id: ReviewAssignmentId
    content_id: ContentId
    version_id: ContentVersionId
    reviewer_principal_id: UUID
    valid_until: datetime


@dataclass(frozen=True, slots=True)
class RevokeAssignedReviewResult:
    assignment_id: ReviewAssignmentId
    content_id: ContentId
    version_id: ContentVersionId