"""Unit tests for worksheet reviewer projection allowlist."""

from __future__ import annotations

from aieos.domains.content.application.worksheet_reviewer_projection import (
    materialize_reviewer_worksheet_body,
)
from tests.domains.education.test_aieos_v1_hint_t1 import _worksheet_v2_payload


def test_materialize_reviewer_worksheet_body_allowlists_private_fields() -> None:
    body = materialize_reviewer_worksheet_body(_worksheet_v2_payload(), attestation=None)
    assert body.questions
    first = body.questions[0]
    assert first.answer
    assert first.explanation
    assert first.learner_hint
    assert first.question_type in {"multiple_choice", "short_answer", "true_false"}