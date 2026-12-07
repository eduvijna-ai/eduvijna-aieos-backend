"""CI03-G2-I02R4-E01 — final integrated current-authority loss evidence (PG18)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.engine import Engine

from aieos.domains.content.application.audit import api_mutation_audit_provenance
from aieos.domains.content.application.errors import ReviewForbidden
from aieos.domains.teaching.application.errors import ClassRefNotAssignable
from aieos.platform.events.models import MutationEventContext
from aieos.platform.security import UnauthorizedError
from aieos.platform.security.authorization.decisions import PrincipalKind, PrincipalStatus
from tests.domains.content.application.helpers_ci03_g2_i01 import integrated_attest_service
from tests.domains.content.application.helpers_ci03_g2_i02_snapshot import (
    assert_latest_denial_matches,
    assert_snapshot_unchanged_except_denial,
    capture_durable_snapshot,
)
from aieos.domains.content.application.review_assignment_denial_audit import (
    REASON_ISSUER_CLASS,
    REASON_PRINCIPAL_KIND,
    REASON_REVIEW_CAPABILITY,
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
        "reason": REASON_REVIEW_CAPABILITY,
    },
    {
        "requirement": "E01-04",
        "test": "test_issuer_teacher_class_removed_denies_bound_revoke",
        "transition": "teacher_authority(class) → () on provider",
        "reason": REASON_ISSUER_CLASS,
    },
)


def _correlated_event(principal_id: uuid.UUID) -> MutationEventContext:
    return MutationEventContext(
        correlation_id=uuid.uuid7(),
        causation_id=uuid.uuid7(),
        actor_principal_id=principal_id,
        effective_actor_id=principal_id,
    )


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
    assert_snapshot_unchanged_except_denial(before, after)
    assert_latest_denial_matches(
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
    with pytest.raises(ReviewForbidden):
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
    assert_snapshot_unchanged_except_denial(before, after)
    assert_latest_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=owner_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_REVIEW_CAPABILITY,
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
    assert_snapshot_unchanged_except_denial(before, after)
    assert_latest_denial_matches(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        principal_id=owner_id,
        content_id=content_id,
        version_id=version_id,
        correlation_id=event.correlation_id,
        reason_code=REASON_ISSUER_CLASS,
    )