"""CI03-G2-I02R4-E01 — final integrated current-authority loss evidence (PG18)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from aieos.domains.content.application.audit import api_mutation_audit_provenance
from aieos.domains.content.application.errors import ReviewAssignmentForbidden
from aieos.domains.content.domain.identities import ContentId, ContentVersionId
from aieos.domains.teaching.application.errors import ClassRefNotAssignable
from aieos.platform.events.models import MutationEventContext
from aieos.platform.security import UnauthorizedError
from aieos.platform.security.authorization import CurrentPrincipalClassificationAuthority
from aieos.platform.security.authorization.decisions import PrincipalKind, PrincipalStatus
from tests.domains.content.application.helpers_ci03_g2_i01 import integrated_attest_service
from tests.domains.content.application.helpers_ci03_g2_i02_snapshot import (
    DurableEffectSnapshot,
    WorkflowIntentCounts,
    assert_latest_denial_matches,
    assert_snapshot_unchanged_except_denial,
    assert_workflow_intents_unchanged,
    capture_durable_snapshot,
    capture_workflow_intent_counts,
    _assert_durable_unchanged_core,
)
from aieos.domains.content.application.review_assignment_denial_audit import (
    CONTENT_REVIEW_REVOKE_DENIED,
    REASON_ASSIGN_CAPABILITY,
    REASON_ISSUER_CLASS,
    REASON_PRINCIPAL_KIND,
    REASON_REVOKE_CAPABILITY,
)
from tests.domains.content.application.test_ci03_g2_i01_assignment_postgres import _NOW
from tests.domains.content.application.test_ci03_g2_i02_r4b1_acceptance_postgres import (
    _bound_hint_scenario,
)
from tests.domains.education.test_aieos_v1_hint_t2 import (
    _hinted_ids_from_version,
    _positive_outcomes,
)
from tests.platform.security.authorization.helpers import (
    revoke_membership,
    seed_principal,
)

pytestmark = pytest.mark.ci03_g2_i02

# Chief baseline mapping (pre-E01): reviewer membership → b3r1::test_reviewer_membership_revoked_denies_attest
I02_E01_BASELINE_CREDITS: tuple[dict[str, str], ...] = (
    {
        "id": "reviewer_membership_loss",
        "test": "test_ci03_g2_i02_r4b3r1_authority_sink_postgres::TestCi03G2I02R4B3R1AuthoritySink::test_reviewer_membership_revoked_denies_attest",
        "status": "CREDITED",
    },
    {
        "id": "issuer_submit_grant_loss",
        "test": "test_ci03_g2_i02_r4tc01_authority_receipt_postgres::test_issuer_submit_revoked_denies_reissue_new_effect",
        "status": "CREDITED",
    },
    {
        "id": "reviewer_class_empty",
        "test": "test_ci03_g2_i02_r4tc01_authority_receipt_postgres::test_new_effect_denied_when_reviewer_class_eligibility_empty",
        "status": "CREDITED",
    },
)

I02_E01_KIND_STATUS_EVIDENCE: tuple[dict[str, str], ...] = (
    {
        "topic": "HUMAN eligibility loss (status)",
        "proof": "PrincipalStatus.SUSPENDED while PrincipalKind.HUMAN unchanged",
        "nodes": "test_reviewer_suspended_human_denies_bound_attest; E01R1 issuer-suspend reviewer attest",
    },
    {
        "topic": "Principal kind transition (classification)",
        "proof": (
            "Bootstrap UPDATE security.principals principal_kind HUMAN→WORKLOAD "
            "(pedi090002); next CurrentPrincipalClassificationAuthority check; "
            "PrincipalStatus.ACTIVE unchanged — distinct from status suspension"
        ),
        "nodes": (
            "test_pedi090002_principal_kind_authority::TestIdentityAndRevalidation::"
            "test_kind_change_in_sor_observed_on_next_check; "
            "test_issuer_kind_workload_denies_reviewer_bound_attest; "
            "test_reviewer_kind_workload_denies_bound_attest"
        ),
    },
)

I02_E01_R2_KIND_REVIEWER_USE_MAP: tuple[dict[str, str], ...] = (
    {
        "requirement": "E01R2-01a",
        "test": "test_issuer_kind_workload_denies_reviewer_bound_attest",
        "transition": "issuer ACTIVE HUMAN → ACTIVE WORKLOAD (issuer revalidation)",
        "reason": REASON_PRINCIPAL_KIND,
    },
    {
        "requirement": "E01R2-01b",
        "test": "test_reviewer_kind_workload_denies_bound_attest",
        "transition": "reviewer ACTIVE HUMAN → ACTIVE WORKLOAD (direct reviewer guard)",
        "reason": REASON_PRINCIPAL_KIND,
    },
)

I02_E01_R1_REVIEWER_USE_MAP: tuple[dict[str, str], ...] = (
    {
        "requirement": "E01R1-01a",
        "test": "test_issuer_suspended_human_denies_reviewer_bound_attest",
        "transition": "issuer ACTIVE HUMAN → SUSPENDED",
        "reason": REASON_PRINCIPAL_KIND,
    },
    {
        "requirement": "E01R1-01b",
        "test": "test_issuer_membership_revoked_denies_reviewer_bound_attest",
        "transition": "issuer ACTIVE membership → REVOKED",
        "reason": REASON_ASSIGN_CAPABILITY,
    },
    {
        "requirement": "E01R1-01c",
        "test": "test_issuer_teacher_class_removed_denies_reviewer_bound_attest",
        "transition": "issuer teacher_authority(class) → ()",
        "reason": REASON_ISSUER_CLASS,
    },
)

I02_E01_CASE_MAP: tuple[dict[str, str], ...] = (
    {
        "requirement": "E01-01",
        "test": "test_issuer_suspended_human_denies_bound_revoke",
        "transition": "ACTIVE HUMAN → SUSPENDED (kind unchanged)",
        "reason": REASON_PRINCIPAL_KIND,
    },
    {
        "requirement": "E01-02",
        "test": "test_reviewer_suspended_human_denies_bound_attest",
        "transition": "ACTIVE HUMAN → SUSPENDED (kind unchanged)",
        "reason": REASON_PRINCIPAL_KIND,
    },
    {
        "requirement": "E01-03",
        "test": "test_issuer_membership_revoked_denies_bound_revoke",
        "transition": "ACTIVE membership → REVOKED",
        "reason": REASON_REVOKE_CAPABILITY,
    },
    {
        "requirement": "E01-04",
        "test": "test_issuer_teacher_class_removed_denies_bound_revoke",
        "transition": "teacher_authority(class) → () on provider",
        "reason": REASON_ISSUER_CLASS,
    },
)


def _assert_active_human_classification(
    runtime_engine: Engine, principal_id: uuid.UUID
) -> None:
    auth = CurrentPrincipalClassificationAuthority(runtime_engine)
    assert (
        auth.require_current_human_principal(principal_id) is PrincipalKind.HUMAN
    )


def _transition_principal_kind_to_workload(
    bootstrap_engine: Engine, principal_id: uuid.UUID
) -> None:
    """Same SOR pattern as pedi090002 kind-change authority proof."""
    with bootstrap_engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE security.principals
                SET principal_kind = 'WORKLOAD',
                    updated_at = clock_timestamp()
                WHERE principal_id = :id
                """
            ),
            {"id": principal_id},
        )


def _assert_active_workload_not_human(
    runtime_engine: Engine, principal_id: uuid.UUID
) -> None:
    auth = CurrentPrincipalClassificationAuthority(runtime_engine)
    with pytest.raises(UnauthorizedError):
        auth.require_current_human_principal(principal_id)
    assert (
        auth.require_current_workload_principal(principal_id) is PrincipalKind.WORKLOAD
    )


def _assert_reviewer_use_denial_durable_and_workflow_unchanged(
    before: DurableEffectSnapshot,
    after: DurableEffectSnapshot,
    wf_before: WorkflowIntentCounts,
    wf_after: WorkflowIntentCounts,
) -> None:
    assert before.slot_active_assignment is not None
    assert_snapshot_unchanged_except_denial(before, after)
    assert_workflow_intents_unchanged(wf_before, wf_after)


def _correlated_event(principal_id: uuid.UUID) -> MutationEventContext:
    return MutationEventContext(
        correlation_id=uuid.uuid7(),
        causation_id=uuid.uuid7(),
        actor_principal_id=principal_id,
        effective_actor_id=principal_id,
    )


def _assert_snapshot_unchanged_except_revoke_denial(
    before: DurableEffectSnapshot, after: DurableEffectSnapshot
) -> None:
    """Issuer revoke path records ``content.review.revoke.denied``, not mutation.denied."""
    _assert_durable_unchanged_core(before, after)
    assert after.slot_active_assignment == before.slot_active_assignment
    assert after.revocation_rows == before.revocation_rows
    assert after.mutation_denials == before.mutation_denials
    assert after.review_revoke_audits == before.review_revoke_audits


def _assert_latest_revoke_denial_matches(
    runtime_engine: Engine,
    *,
    tenant_id: uuid.UUID,
    principal_id: uuid.UUID,
    content_id: ContentId,
    version_id: ContentVersionId,
    correlation_id: uuid.UUID,
    reason_code: str,
) -> None:
    with runtime_engine.connect() as conn:
        conn.execute(
            text("SELECT set_config('aieos.tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
        row = conn.execute(
            text(
                """
                SELECT reason_code, correlation_id
                FROM security.authorization_denial_records
                WHERE tenant_id = :tid
                  AND action = :action
                  AND principal_id = :pid
                  AND content_id = :cid
                  AND version_id = :vid
                ORDER BY occurred_at DESC
                LIMIT 1
                """
            ),
            {
                "tid": tenant_id,
                "action": CONTENT_REVIEW_REVOKE_DENIED,
                "pid": principal_id,
                "cid": content_id.value,
                "vid": version_id.value,
            },
        ).first()
    assert row is not None
    got_reason, got_correlation = row
    assert got_reason == reason_code
    assert got_correlation == correlation_id


def test_issuer_suspended_human_denies_bound_revoke(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    (
        tenant_id,
        owner_id,
        reviewer_id,
        provider,
        revoke,
        assignment_id,
        content_id,
        version_id,
        _revision,
    ) = _bound_hint_scenario(
        ci03_g2_bootstrap_engine, ci03_g2_runtime_engine, clock=lambda: _NOW
    )
    seed_principal(
        ci03_g2_bootstrap_engine,
        owner_id,
        principal_kind=PrincipalKind.HUMAN,
        status=PrincipalStatus.SUSPENDED,
    )
    event = _correlated_event(owner_id)
    before = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    with pytest.raises(UnauthorizedError, match="not authorized"):
        revoke.revoke(
            tenant_id,
            owner_id,
            content_id=content_id,
            version_id=version_id,
            assignment_id=assignment_id,
            idempotency_key=f"e01-issuer-suspend-{uuid.uuid7()}",
            event_context=event,
            audit_provenance=api_mutation_audit_provenance(owner_id),
        )
    after = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    _assert_snapshot_unchanged_except_revoke_denial(before, after)
    _assert_latest_revoke_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=owner_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_PRINCIPAL_KIND,
    )
    _ = provider


def test_reviewer_suspended_human_denies_bound_attest(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    (
        tenant_id,
        _owner,
        reviewer_id,
        provider,
        _revoke,
        assignment_id,
        content_id,
        version_id,
        revision,
    ) = _bound_hint_scenario(
        ci03_g2_bootstrap_engine, ci03_g2_runtime_engine, clock=lambda: _NOW
    )
    seed_principal(
        ci03_g2_bootstrap_engine,
        reviewer_id,
        principal_kind=PrincipalKind.HUMAN,
        status=PrincipalStatus.SUSPENDED,
    )
    event = _correlated_event(reviewer_id)
    before = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    attest = integrated_attest_service(
        ci03_g2_runtime_engine,
        tenant_id,
        clock=lambda: _NOW,
        school_context_provider=provider,
    )
    with pytest.raises(UnauthorizedError, match="not authorized"):
        attest.record(
            tenant_id,
            reviewer_id,
            content_id=content_id,
            version_id=version_id,
            expected_aggregate_revision=revision,
            per_question_outcomes=_positive_outcomes(
                _hinted_ids_from_version(ci03_g2_runtime_engine, tenant_id, version_id)
            ),
            idempotency_key=f"e01-reviewer-suspend-{uuid.uuid7()}",
            event_context=event,
            audit_provenance=api_mutation_audit_provenance(reviewer_id),
            now=_NOW,
        )
    after = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    assert_snapshot_unchanged_except_denial(before, after)
    assert_latest_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=reviewer_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_PRINCIPAL_KIND,
    )


def test_issuer_membership_revoked_denies_bound_revoke(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    (
        tenant_id,
        owner_id,
        reviewer_id,
        provider,
        revoke,
        assignment_id,
        content_id,
        version_id,
        _revision,
    ) = _bound_hint_scenario(
        ci03_g2_bootstrap_engine, ci03_g2_runtime_engine, clock=lambda: _NOW
    )
    revoke_membership(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        principal_id=owner_id,
    )
    event = _correlated_event(owner_id)
    before = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    with pytest.raises(ReviewAssignmentForbidden, match="capability denied"):
        revoke.revoke(
            tenant_id,
            owner_id,
            content_id=content_id,
            version_id=version_id,
            assignment_id=assignment_id,
            idempotency_key=f"e01-issuer-memb-{uuid.uuid7()}",
            event_context=event,
            audit_provenance=api_mutation_audit_provenance(owner_id),
        )
    after = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    _assert_snapshot_unchanged_except_revoke_denial(before, after)
    _assert_latest_revoke_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=owner_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_REVOKE_CAPABILITY,
    )
    _ = provider


def test_issuer_teacher_class_removed_denies_bound_revoke(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    (
        tenant_id,
        owner_id,
        reviewer_id,
        provider,
        revoke,
        assignment_id,
        content_id,
        version_id,
        _revision,
    ) = _bound_hint_scenario(
        ci03_g2_bootstrap_engine, ci03_g2_runtime_engine, clock=lambda: _NOW
    )
    provider.set_teacher_class_authority(owner_id, ())
    event = _correlated_event(owner_id)
    before = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    with pytest.raises(ClassRefNotAssignable):
        revoke.revoke(
            tenant_id,
            owner_id,
            content_id=content_id,
            version_id=version_id,
            assignment_id=assignment_id,
            idempotency_key=f"e01-issuer-class-{uuid.uuid7()}",
            event_context=event,
            audit_provenance=api_mutation_audit_provenance(owner_id),
        )
    after = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    _assert_snapshot_unchanged_except_revoke_denial(before, after)
    _assert_latest_revoke_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=owner_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_ISSUER_CLASS,
    )


def test_issuer_suspended_human_denies_reviewer_bound_attest(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    (
        tenant_id,
        owner_id,
        reviewer_id,
        provider,
        _revoke,
        assignment_id,
        content_id,
        version_id,
        revision,
    ) = _bound_hint_scenario(
        ci03_g2_bootstrap_engine, ci03_g2_runtime_engine, clock=lambda: _NOW
    )
    seed_principal(
        ci03_g2_bootstrap_engine,
        owner_id,
        principal_kind=PrincipalKind.HUMAN,
        status=PrincipalStatus.SUSPENDED,
    )
    event = _correlated_event(reviewer_id)
    wf_before = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    before = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    attest = integrated_attest_service(
        ci03_g2_runtime_engine,
        tenant_id,
        clock=lambda: _NOW,
        school_context_provider=provider,
    )
    with pytest.raises(UnauthorizedError, match="not authorized"):
        attest.record(
            tenant_id,
            reviewer_id,
            content_id=content_id,
            version_id=version_id,
            expected_aggregate_revision=revision,
            per_question_outcomes=_positive_outcomes(
                _hinted_ids_from_version(ci03_g2_runtime_engine, tenant_id, version_id)
            ),
            idempotency_key=f"e01r1-issuer-suspend-attest-{uuid.uuid7()}",
            event_context=event,
            audit_provenance=api_mutation_audit_provenance(reviewer_id),
            now=_NOW,
        )
    after = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    wf_after = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    _assert_reviewer_use_denial_durable_and_workflow_unchanged(
        before, after, wf_before, wf_after
    )
    assert_latest_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=reviewer_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_PRINCIPAL_KIND,
    )


def test_issuer_membership_revoked_denies_reviewer_bound_attest(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    (
        tenant_id,
        owner_id,
        reviewer_id,
        provider,
        _revoke,
        assignment_id,
        content_id,
        version_id,
        revision,
    ) = _bound_hint_scenario(
        ci03_g2_bootstrap_engine, ci03_g2_runtime_engine, clock=lambda: _NOW
    )
    revoke_membership(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        principal_id=owner_id,
    )
    event = _correlated_event(reviewer_id)
    wf_before = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    before = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    attest = integrated_attest_service(
        ci03_g2_runtime_engine,
        tenant_id,
        clock=lambda: _NOW,
        school_context_provider=provider,
    )
    with pytest.raises(ReviewAssignmentForbidden, match="capability denied"):
        attest.record(
            tenant_id,
            reviewer_id,
            content_id=content_id,
            version_id=version_id,
            expected_aggregate_revision=revision,
            per_question_outcomes=_positive_outcomes(
                _hinted_ids_from_version(ci03_g2_runtime_engine, tenant_id, version_id)
            ),
            idempotency_key=f"e01r1-issuer-memb-attest-{uuid.uuid7()}",
            event_context=event,
            audit_provenance=api_mutation_audit_provenance(reviewer_id),
            now=_NOW,
        )
    after = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    wf_after = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    _assert_reviewer_use_denial_durable_and_workflow_unchanged(
        before, after, wf_before, wf_after
    )
    assert_latest_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=reviewer_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_ASSIGN_CAPABILITY,
    )
    _ = owner_id


def test_issuer_teacher_class_removed_denies_reviewer_bound_attest(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    (
        tenant_id,
        owner_id,
        reviewer_id,
        provider,
        _revoke,
        assignment_id,
        content_id,
        version_id,
        revision,
    ) = _bound_hint_scenario(
        ci03_g2_bootstrap_engine, ci03_g2_runtime_engine, clock=lambda: _NOW
    )
    provider.set_teacher_class_authority(owner_id, ())
    event = _correlated_event(reviewer_id)
    wf_before = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    before = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    attest = integrated_attest_service(
        ci03_g2_runtime_engine,
        tenant_id,
        clock=lambda: _NOW,
        school_context_provider=provider,
    )
    with pytest.raises(ClassRefNotAssignable):
        attest.record(
            tenant_id,
            reviewer_id,
            content_id=content_id,
            version_id=version_id,
            expected_aggregate_revision=revision,
            per_question_outcomes=_positive_outcomes(
                _hinted_ids_from_version(ci03_g2_runtime_engine, tenant_id, version_id)
            ),
            idempotency_key=f"e01r1-issuer-class-attest-{uuid.uuid7()}",
            event_context=event,
            audit_provenance=api_mutation_audit_provenance(reviewer_id),
            now=_NOW,
        )
    after = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    wf_after = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    _assert_reviewer_use_denial_durable_and_workflow_unchanged(
        before, after, wf_before, wf_after
    )
    assert_latest_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=reviewer_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_ISSUER_CLASS,
    )
    _ = owner_id


def test_issuer_kind_workload_denies_reviewer_bound_attest(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    (
        tenant_id,
        owner_id,
        reviewer_id,
        provider,
        _revoke,
        assignment_id,
        content_id,
        version_id,
        revision,
    ) = _bound_hint_scenario(
        ci03_g2_bootstrap_engine, ci03_g2_runtime_engine, clock=lambda: _NOW
    )
    _assert_active_human_classification(ci03_g2_runtime_engine, owner_id)
    _assert_active_human_classification(ci03_g2_runtime_engine, reviewer_id)
    wf_before = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    before = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    _transition_principal_kind_to_workload(ci03_g2_bootstrap_engine, owner_id)
    _assert_active_workload_not_human(ci03_g2_runtime_engine, owner_id)
    _assert_active_human_classification(ci03_g2_runtime_engine, reviewer_id)
    event = _correlated_event(reviewer_id)
    attest = integrated_attest_service(
        ci03_g2_runtime_engine,
        tenant_id,
        clock=lambda: _NOW,
        school_context_provider=provider,
    )
    with pytest.raises(UnauthorizedError, match="not authorized"):
        attest.record(
            tenant_id,
            reviewer_id,
            content_id=content_id,
            version_id=version_id,
            expected_aggregate_revision=revision,
            per_question_outcomes=_positive_outcomes(
                _hinted_ids_from_version(ci03_g2_runtime_engine, tenant_id, version_id)
            ),
            idempotency_key=f"e01r2-issuer-kind-workload-{uuid.uuid7()}",
            event_context=event,
            audit_provenance=api_mutation_audit_provenance(reviewer_id),
            now=_NOW,
        )
    after = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    wf_after = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    _assert_reviewer_use_denial_durable_and_workflow_unchanged(
        before, after, wf_before, wf_after
    )
    assert_latest_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=reviewer_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_PRINCIPAL_KIND,
    )


def test_reviewer_kind_workload_denies_bound_attest(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    (
        tenant_id,
        owner_id,
        reviewer_id,
        provider,
        _revoke,
        assignment_id,
        content_id,
        version_id,
        revision,
    ) = _bound_hint_scenario(
        ci03_g2_bootstrap_engine, ci03_g2_runtime_engine, clock=lambda: _NOW
    )
    _assert_active_human_classification(ci03_g2_runtime_engine, owner_id)
    _assert_active_human_classification(ci03_g2_runtime_engine, reviewer_id)
    wf_before = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    before = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    _transition_principal_kind_to_workload(ci03_g2_bootstrap_engine, reviewer_id)
    _assert_active_workload_not_human(ci03_g2_runtime_engine, reviewer_id)
    _assert_active_human_classification(ci03_g2_runtime_engine, owner_id)
    event = _correlated_event(reviewer_id)
    attest = integrated_attest_service(
        ci03_g2_runtime_engine,
        tenant_id,
        clock=lambda: _NOW,
        school_context_provider=provider,
    )
    with pytest.raises(UnauthorizedError, match="not authorized"):
        attest.record(
            tenant_id,
            reviewer_id,
            content_id=content_id,
            version_id=version_id,
            expected_aggregate_revision=revision,
            per_question_outcomes=_positive_outcomes(
                _hinted_ids_from_version(ci03_g2_runtime_engine, tenant_id, version_id)
            ),
            idempotency_key=f"e01r2-reviewer-kind-workload-{uuid.uuid7()}",
            event_context=event,
            audit_provenance=api_mutation_audit_provenance(reviewer_id),
            now=_NOW,
        )
    after = capture_durable_snapshot(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_principal_id=reviewer_id,
    )
    wf_after = capture_workflow_intent_counts(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        content_id=content_id,
    )
    _assert_reviewer_use_denial_durable_and_workflow_unchanged(
        before, after, wf_before, wf_after
    )
    assert_latest_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=reviewer_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_PRINCIPAL_KIND,
    )