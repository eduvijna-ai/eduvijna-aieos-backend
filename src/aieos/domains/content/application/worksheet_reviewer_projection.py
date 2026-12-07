"""Allowlisted worksheet@2 private projection for assigned reviewers (ADR-AIEOS-064 O64-07)."""

from __future__ import annotations

from dataclasses import dataclass

from aieos.domains.education.worksheet_hint_qa import (
    HintQuestionQaAssessment,
    assess_worksheet_hint_qa,
)
from aieos.domains.education.worksheet_v2 import WorksheetV2, parse_worksheet_v2


@dataclass(frozen=True, slots=True)
class ReviewerWorksheetQuestion:
    question_id: str
    prompt: str
    question_type: str
    options: tuple[str, ...]
    answer: str
    explanation: str
    learner_hint: str | None


@dataclass(frozen=True, slots=True)
class ReviewerWorksheetAttestationOutcome:
    question_id: str
    hard_block_clear: bool
    human_review_pass: bool


@dataclass(frozen=True, slots=True)
class ReviewerWorksheetAttestationSummary:
    attestation_id: str
    payload_digest: str
    qa_policy_version: str
    per_question_outcomes: tuple[ReviewerWorksheetAttestationOutcome, ...]


@dataclass(frozen=True, slots=True)
class ReviewerWorksheetQaAssessment:
    question_id: str
    hard_block_clear: bool
    flags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReviewerWorksheetReviewBody:
    title: str
    instructions: str
    questions: tuple[ReviewerWorksheetQuestion, ...]
    qa_assessments: tuple[ReviewerWorksheetQaAssessment, ...]
    attestation: ReviewerWorksheetAttestationSummary | None


def _question_projection(question: object) -> ReviewerWorksheetQuestion:
    q = question  # WorksheetQuestionV2
    learner_hint = getattr(q, "learner_hint", None)
    return ReviewerWorksheetQuestion(
        question_id=str(q.id),
        prompt=str(q.prompt),
        question_type=str(q.question_type.value),
        options=tuple(str(opt) for opt in q.options),
        answer=str(q.answer),
        explanation=str(q.explanation),
        learner_hint=None if learner_hint is None else str(learner_hint),
    )


def _qa_assessment_projection(item: HintQuestionQaAssessment) -> ReviewerWorksheetQaAssessment:
    return ReviewerWorksheetQaAssessment(
        question_id=item.question_id,
        hard_block_clear=item.hard_block_clear,
        flags=tuple(flag.value for flag in item.flags),
    )


def materialize_reviewer_worksheet_body(
    raw_payload: object,
    *,
    attestation: ReviewerWorksheetAttestationSummary | None,
) -> ReviewerWorksheetReviewBody:
    worksheet: WorksheetV2 = (
        raw_payload
        if isinstance(raw_payload, WorksheetV2)
        else parse_worksheet_v2(raw_payload)  # type: ignore[arg-type]
    )
    assessments = tuple(
        _qa_assessment_projection(item) for item in assess_worksheet_hint_qa(worksheet)
    )
    questions = tuple(_question_projection(q) for q in worksheet.questions)
    return ReviewerWorksheetReviewBody(
        title=worksheet.title,
        instructions=worksheet.instructions,
        questions=questions,
        qa_assessments=assessments,
        attestation=attestation,
    )