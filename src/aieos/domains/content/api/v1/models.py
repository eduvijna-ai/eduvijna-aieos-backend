"""Pydantic HTTP DTOs. Not domain entities and not database rows."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt


class ContentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_type: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str
    locale: str = Field(min_length=1)


class ContentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: UUID
    content_type: str
    title: str
    description: str
    locale: str
    stewardship_state: str
    current_version_id: UUID | None
    published_version_id: UUID | None
    aggregate_revision: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class ContentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ContentResponse]
    next_cursor: str | None


class ResourceRefRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_type: str
    resource_id: UUID
    resource_revision: Annotated[StrictInt | None, Field(default=None, ge=0)] = None


class VersionAssetRefRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_ref: ResourceRefRequest
    role: str
    ordinal: Annotated[StrictInt, Field(ge=0)]
    required: StrictBool


class ContentVersionAppendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_id: str = Field(min_length=1)
    schema_version: int = Field(ge=1)
    payload: dict[str, object]
    asset_refs: list[VersionAssetRefRequest] = Field(default_factory=list)


class ContentVersionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: UUID
    content_id: UUID
    version_number: int
    parent_version_id: UUID | None
    schema_id: str
    schema_version: int
    payload: dict[str, object]
    payload_sha256: str
    origin: str
    created_at: datetime


class ReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: str | None = None
    comment: str | None = None


class ReviewSubmissionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: UUID
    version_id: UUID
    stewardship_state: str
    aggregate_revision: int


class ReviewDecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_decision_id: UUID
    content_id: UUID
    version_id: UUID
    decision: str
    reason_code: str | None
    comment: str | None
    decided_at: datetime
    stewardship_state: str
    aggregate_revision: int


class WorksheetLearnerHintVersionAppendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    authoring_class_ref: str = Field(min_length=1)
    payload: dict[str, object]
    asset_refs: list[VersionAssetRefRequest] = Field(default_factory=list)


class WorksheetHintAttestationQuestionOutcomeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1)
    hard_block_clear: StrictBool
    human_review_pass: StrictBool


class WorksheetLearnerHintAttestationRecordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    per_question_outcomes: list[WorksheetHintAttestationQuestionOutcomeRequest] = Field(
        min_length=1
    )


class WorksheetLearnerHintAttestationRecordResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attestation_id: UUID
    content_id: UUID
    version_id: UUID


class ContentPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: UUID


class PublicationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    publication_id: UUID
    content_id: UUID
    version_id: UUID
    approval_decision_id: UUID
    published_at: datetime
    published_version_id: UUID
    aggregate_revision: int


class TeacherReviewQueueItemResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: UUID
    version_id: UUID
    version_number: int
    content_type: str
    title: str
    description: str
    locale: str
    artifact_status: str
    origin: str
    aggregate_revision: int
    submitted_at: datetime
    version_created_at: datetime
    published_version_id: UUID | None


class TeacherReviewQueueDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: UUID
    version_id: UUID
    version_number: int
    content_type: str
    title: str
    description: str
    locale: str
    artifact_status: str
    origin: str
    aggregate_revision: int
    submitted_at: datetime
    version_created_at: datetime
    published_version_id: UUID | None
    schema_id: str
    schema_version: int
    payload: dict[str, object]
    payload_sha256: str


class TeacherReviewQueueListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[TeacherReviewQueueItemResponse]
    next_cursor: str | None


class TeacherLibraryReviewNavigation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: UUID
    version_id: UUID


class TeacherLibraryItemResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: UUID
    content_type: str
    title: str
    created_at: datetime
    updated_at: datetime
    stewardship_state: str
    current_version_id: UUID | None
    published_version_id: UUID | None
    teaching_work_id: UUID | None
    review_navigation: TeacherLibraryReviewNavigation | None


class TeacherLibraryDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: UUID
    content_type: str
    title: str
    created_at: datetime
    updated_at: datetime
    stewardship_state: str
    current_version_id: UUID | None
    published_version_id: UUID | None
    teaching_work_id: UUID | None
    review_navigation: TeacherLibraryReviewNavigation | None
    aggregate_revision: int


class TeacherLibraryVersionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: UUID
    version_id: UUID
    version_number: int
    content_type: str
    title: str
    stewardship_state: str
    schema_id: str
    schema_version: int
    payload: dict[str, object]
    payload_sha256: str
    origin: str
    created_at: datetime
    published_version_id: UUID | None
    current_version_id: UUID | None
    teaching_work_id: UUID | None
    aggregate_revision: int


class TeacherLibraryListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[TeacherLibraryItemResponse]
    next_cursor: str | None


class IssueAssignedReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer_principal_id: UUID


class RevokeAssignedReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assignment_id: UUID


class IssueAssignedReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assignment_id: UUID
    content_id: UUID
    version_id: UUID
    reviewer_principal_id: UUID
    valid_until: datetime


class RevokeAssignedReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assignment_id: UUID
    content_id: UUID
    version_id: UUID


class AssignedReviewQuestionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    question_type: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list)
    answer: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    learner_hint: str | None = None


class AssignedReviewQaAssessmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1)
    hard_block_clear: StrictBool
    flags: list[str] = Field(default_factory=list)


class AssignedReviewAttestationOutcomeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1)
    hard_block_clear: StrictBool
    human_review_pass: StrictBool


class AssignedReviewAttestationSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attestation_id: UUID
    payload_digest: str = Field(min_length=64, max_length=64)
    qa_policy_version: str = Field(min_length=1)
    per_question_outcomes: list[AssignedReviewAttestationOutcomeResponse] = Field(
        min_length=1
    )


class AssignedReviewWorksheetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    instructions: str = Field(min_length=1)
    questions: list[AssignedReviewQuestionResponse] = Field(min_length=1)
    qa_assessments: list[AssignedReviewQaAssessmentResponse] = Field(default_factory=list)
    attestation: AssignedReviewAttestationSummaryResponse | None = None


class AssignedReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_id: UUID
    version_id: UUID
    assignment_id: UUID
    reviewer_principal_id: UUID
    issuer_principal_id: UUID
    valid_until: datetime
    stewardship_state: str = Field(min_length=1)
    aggregate_revision: int = Field(ge=0)
    schema_id: str = Field(min_length=1)
    schema_version: Annotated[StrictInt, Field(ge=1)]
    worksheet: AssignedReviewWorksheetResponse
