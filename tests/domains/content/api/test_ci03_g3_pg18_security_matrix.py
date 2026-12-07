"""CI03-G3 compact parameterized HTTP security matrix (#82 invariants)."""

from __future__ import annotations

import uuid
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

from aieos.development.coherent_school_context import (
    CLASS_REF_5A,
    development_coherent_school_context_provider,
)
from aieos.platform.security.authorization.decisions import PrincipalKind, PrincipalStatus
from tests.domains.content.api.helpers_ci03_g1_i01 import problem_code
from tests.domains.content.api.helpers_ci03_g3 import (
    build_ci03_g3_http_app,
    client_for_principal,
    g3_client_for,
    issue_assigned_review_http,
)
from tests.domains.content.api.helpers_ci03_g3_matrix import (
    issuance_count,
    revocation_count,
    slot_active_assignment_id,
)
from tests.domains.assessment.helpers_dev08_i02 import MutableSchoolContextClassReader
from aieos.domains.content.application.ports import (
    CONTENT_REVIEW_ASSIGN,
    CONTENT_REVIEW_DECIDE,
    CONTENT_REVIEW_SUBMIT,
)
from tests.domains.content.application.helpers_ci03_g2_i01 import (
    seed_worksheet_in_review_governed,
)
from tests.domains.education.test_aieos_v1_hint_t1_persistence import FIXED_NOW
from tests.platform.security.authorization.helpers import (
    revoke_grant,
    revoke_membership,
    seed_principal,
)

pytestmark = [pytest.mark.ci03_g3_pg18]

pytest_plugins = ["tests.domains.content.api.conftest_ci03_g3_pg18"]

MATRIX_CASES = (
    "wrong_content_version_pair",
    "cross_tenant_forged_header",
    "reviewer_class_eligibility_empty",
    "issuer_teacher_class_removed_read",
    "issuer_suspended_read",
    "reviewer_suspended_read",
    "issuer_kind_workload_read",
    "reviewer_kind_workload_read",
    "reviewer_membership_revoked_read",
    "issuer_membership_revoked_read",
    "issuer_assign_grant_revoked_issue",
    "issuer_submit_grant_revoked_issue",
    "reviewer_decide_grant_revoked_read",
    "unavailable_school_context_reader",
    "owner_self_assigned_read_404",
    "reviewer_cannot_issue",
    "reviewer_cannot_revoke",
    "stale_revoke_wrong_assignment",
    "assigned_read_anonymous",
    "issue_missing_idempotency_key",
    "revoke_idempotent_replay",
    "superseded_assignment_reissue",
)


def _transition_kind_workload(bootstrap_engine: Engine, principal_id: UUID) -> None:
    with bootstrap_engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE security.principals
                SET principal_kind = 'WORKLOAD', updated_at = clock_timestamp()
                WHERE principal_id = :id
                """
            ),
            {"id": principal_id},
        )


@pytest.mark.parametrize("case_id", MATRIX_CASES)
def test_g3_security_matrix(
    case_id: str,
    g3_http_bundle: dict,
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
    g3_tenant: UUID,
    g3_owner: UUID,
    g3_reviewer: UUID,
) -> None:
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = g3_client_for(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    tenant_id = g3_http_bundle["tenant_id"]

    if case_id == "wrong_content_version_pair":
        other_cid, other_vid = seed_worksheet_in_review_governed(
            ci03_g2_bootstrap_engine,
            ci03_g2_runtime_engine,
            tenant_id=tenant_id,
            owner_id=g3_owner,
            class_ref=CLASS_REF_5A,
            now=FIXED_NOW,
        )
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{other_cid}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 404
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{other_vid}",
            headers=hdr({}),
        )
        assert response.status_code == 404
        assert response.headers.get("Cache-Control") == "no-store"
        return

    if case_id == "cross_tenant_forged_header":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        base = hdr({})
        forged = uuid.uuid7()
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers={"Authorization": base["Authorization"], "X-AIEOS-Tenant-ID": str(forged)},
        )
        assert response.status_code in {403, 404}
        assert response.headers.get("Cache-Control") == "no-store"
        return

    if case_id == "reviewer_class_eligibility_empty":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        provider = development_coherent_school_context_provider(tenant_id=tenant_id)
        provider.set_teacher_class_authority(g3_owner, (CLASS_REF_5A,))
        provider.set_reviewer_class_eligibility(g3_reviewer, ())
        app = build_ci03_g3_http_app(
            ci03_g2_runtime_engine,
            tenant_id=tenant_id,
            owner_id=g3_owner,
            public_jwk=g3_http_bundle["public_jwk"],
            school_context_provider=provider,
            clock=lambda: FIXED_NOW,
        )
        r_client = client_for_principal(
            app, g3_http_bundle["private_key"], tenant_id=tenant_id, principal_id=g3_reviewer
        )
        hdr = r_client._g3_hdr  # type: ignore[attr-defined]
        response = r_client.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 404
        assert problem_code(response) == "content_version_not_found"
        return

    if case_id == "issuer_teacher_class_removed_read":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        provider = development_coherent_school_context_provider(tenant_id=tenant_id)
        provider.set_teacher_class_authority(g3_owner, ())
        provider.set_reviewer_class_eligibility(g3_reviewer, (CLASS_REF_5A,))
        app = build_ci03_g3_http_app(
            ci03_g2_runtime_engine,
            tenant_id=tenant_id,
            owner_id=g3_owner,
            public_jwk=g3_http_bundle["public_jwk"],
            school_context_provider=provider,
            clock=lambda: FIXED_NOW,
        )
        r_client = client_for_principal(
            app, g3_http_bundle["private_key"], tenant_id=tenant_id, principal_id=g3_reviewer
        )
        hdr = r_client._g3_hdr  # type: ignore[attr-defined]
        response = r_client.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 404
        return

    if case_id == "issuer_suspended_read":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        seed_principal(
            ci03_g2_bootstrap_engine,
            g3_owner,
            principal_kind=PrincipalKind.HUMAN,
            status=PrincipalStatus.SUSPENDED,
        )
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 404
        assert response.headers.get("Cache-Control") == "no-store"
        return

    if case_id == "reviewer_suspended_read":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        seed_principal(
            ci03_g2_bootstrap_engine,
            g3_reviewer,
            principal_kind=PrincipalKind.HUMAN,
            status=PrincipalStatus.SUSPENDED,
        )
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 403
        assert problem_code(response) == "forbidden"
        assert response.headers.get("Cache-Control") == "no-store"
        return

    if case_id == "issuer_kind_workload_read":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        _transition_kind_workload(ci03_g2_bootstrap_engine, g3_owner)
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 404
        return

    if case_id == "reviewer_kind_workload_read":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        _transition_kind_workload(ci03_g2_bootstrap_engine, g3_reviewer)
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 404
        return

    if case_id == "reviewer_membership_revoked_read":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        revoke_membership(
            ci03_g2_bootstrap_engine, tenant_id=tenant_id, principal_id=g3_reviewer
        )
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 403
        assert problem_code(response) == "forbidden"
        assert response.headers.get("Cache-Control") == "no-store"
        return

    if case_id == "issuer_membership_revoked_read":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        revoke_membership(
            ci03_g2_bootstrap_engine, tenant_id=tenant_id, principal_id=g3_owner
        )
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 404
        return

    if case_id == "issuer_assign_grant_revoked_issue":
        revoke_grant(
            ci03_g2_bootstrap_engine,
            tenant_id=tenant_id,
            principal_id=g3_owner,
            capability=CONTENT_REVIEW_ASSIGN,
        )
        hdr = owner._g3_hdr  # type: ignore[attr-defined]
        response = owner.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/issue-assigned-review",
            json={"reviewer_principal_id": str(g3_reviewer)},
            headers=hdr({}),
        )
        assert response.status_code == 403
        assert problem_code(response) == "forbidden"
        assert slot_active_assignment_id(
            ci03_g2_bootstrap_engine, content_id=content_id, version_id=version_id
        ) is None
        return

    if case_id == "issuer_submit_grant_revoked_issue":
        revoke_grant(
            ci03_g2_bootstrap_engine,
            tenant_id=tenant_id,
            principal_id=g3_owner,
            capability=CONTENT_REVIEW_SUBMIT,
        )
        hdr = owner._g3_hdr  # type: ignore[attr-defined]
        response = owner.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/issue-assigned-review",
            json={"reviewer_principal_id": str(g3_reviewer)},
            headers=hdr({}),
        )
        assert response.status_code == 403
        assert problem_code(response) == "forbidden"
        assert slot_active_assignment_id(
            ci03_g2_bootstrap_engine, content_id=content_id, version_id=version_id
        ) is None
        return

    if case_id == "reviewer_decide_grant_revoked_read":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        revoke_grant(
            ci03_g2_bootstrap_engine,
            tenant_id=tenant_id,
            principal_id=g3_reviewer,
            capability=CONTENT_REVIEW_DECIDE,
        )
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 403
        assert problem_code(response) == "forbidden"
        return

    if case_id == "unavailable_school_context_reader":
        reader = MutableSchoolContextClassReader(
            tenant_id=tenant_id,
            teacher_principal_id=g3_owner,
            class_refs=(CLASS_REF_5A,),
        )
        reader.raise_unavailable = True
        app = build_ci03_g3_http_app(
            ci03_g2_runtime_engine,
            tenant_id=tenant_id,
            owner_id=g3_owner,
            public_jwk=g3_http_bundle["public_jwk"],
            school_context_class_reader=reader,
            clock=lambda: FIXED_NOW,
        )
        o_client = client_for_principal(
            app, g3_http_bundle["private_key"], tenant_id=tenant_id, principal_id=g3_owner
        )
        issue_assigned_review_http(
            o_client, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        r_client = client_for_principal(
            app, g3_http_bundle["private_key"], tenant_id=tenant_id, principal_id=g3_reviewer
        )
        hdr = r_client._g3_hdr  # type: ignore[attr-defined]
        response = r_client.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 503
        assert response.headers.get("Cache-Control") == "no-store"
        return

    if case_id == "owner_self_assigned_read_404":
        issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        hdr = owner._g3_hdr  # type: ignore[attr-defined]
        response = owner.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        assert response.status_code == 404
        assert response.headers.get("Cache-Control") == "no-store"
        return

    if case_id == "reviewer_cannot_issue":
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/issue-assigned-review",
            json={"reviewer_principal_id": str(g3_reviewer)},
            headers=hdr({}),
        )
        assert response.status_code in {403, 404}
        assert (
            slot_active_assignment_id(
                ci03_g2_bootstrap_engine, content_id=content_id, version_id=version_id
            )
            is None
        )
        return

    if case_id == "reviewer_cannot_revoke":
        assignment_id = issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/revoke-assigned-review",
            json={"assignment_id": assignment_id},
            headers=hdr({}),
        )
        assert response.status_code in {403, 404}
        active = slot_active_assignment_id(
            ci03_g2_bootstrap_engine, content_id=content_id, version_id=version_id
        )
        assert active is not None
        assert str(active) == assignment_id
        assert revocation_count(ci03_g2_bootstrap_engine, assignment_id=assignment_id) == 0
        return

    if case_id == "stale_revoke_wrong_assignment":
        assignment_id = issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        hdr = owner._g3_hdr  # type: ignore[attr-defined]
        stale = owner.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/revoke-assigned-review",
            json={"assignment_id": str(uuid.uuid7())},
            headers=hdr({}),
        )
        assert stale.status_code in {403, 404, 409}
        still = owner.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/revoke-assigned-review",
            json={"assignment_id": assignment_id},
            headers=hdr({"Idempotency-Key": f"stale-revoke-{uuid.uuid7()}"}),
        )
        assert still.status_code == 200
        return

    if case_id == "assigned_read_anonymous":
        response = TestClient(g3_http_bundle["app"], raise_server_exceptions=False).get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers={"X-AIEOS-Tenant-ID": str(tenant_id)},
        )
        assert response.status_code in {401, 403}
        assert response.headers.get("Cache-Control") == "no-store"
        return

    if case_id == "issue_missing_idempotency_key":
        hdr = owner._g3_hdr  # type: ignore[attr-defined]
        base = hdr({})
        del base["Idempotency-Key"]
        response = owner.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/issue-assigned-review",
            json={"reviewer_principal_id": str(g3_reviewer)},
            headers=base,
        )
        assert response.status_code == 400
        assert problem_code(response) == "idempotency_key_required"
        assert response.headers.get("Cache-Control") == "no-store"
        return

    if case_id == "revoke_idempotent_replay":
        assignment_id = issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        hdr = owner._g3_hdr  # type: ignore[attr-defined]
        key = f"revoke-replay-{uuid.uuid7()}"
        first = owner.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/revoke-assigned-review",
            json={"assignment_id": assignment_id},
            headers=hdr({"Idempotency-Key": key}),
        )
        second = owner.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/revoke-assigned-review",
            json={"assignment_id": assignment_id},
            headers=hdr({"Idempotency-Key": key}),
        )
        assert first.status_code == 200
        assert second.status_code == 200
        assert issuance_count(
            ci03_g2_bootstrap_engine,
            tenant_id=tenant_id,
            assignment_id=assignment_id,
        ) == 1
        assert revocation_count(ci03_g2_bootstrap_engine, assignment_id=assignment_id) == 1
        assert (
            slot_active_assignment_id(
                ci03_g2_bootstrap_engine, content_id=content_id, version_id=version_id
            )
            is None
        )
        return

    if case_id == "superseded_assignment_reissue":
        first = issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        hdr = owner._g3_hdr  # type: ignore[attr-defined]
        owner.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/revoke-assigned-review",
            json={"assignment_id": first},
            headers=hdr({"Idempotency-Key": f"reissue-revoke-{uuid.uuid7()}"}),
        )
        second = issue_assigned_review_http(
            owner, content_id, version_id, g3_http_bundle["reviewer_id"]
        )
        assert first != second
        stale = owner.post(
            f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/revoke-assigned-review",
            json={"assignment_id": first},
            headers=hdr({"Idempotency-Key": f"stale-first-{uuid.uuid7()}"}),
        )
        assert stale.status_code == 200
        assert slot_active_assignment_id(
            ci03_g2_bootstrap_engine, content_id=content_id, version_id=version_id
        ) == UUID(second)
        assert revocation_count(ci03_g2_bootstrap_engine, assignment_id=first) == 1
        assert revocation_count(ci03_g2_bootstrap_engine, assignment_id=second) == 0
        r_hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        active = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=r_hdr({}),
        )
        assert active.status_code == 200
        return

    raise AssertionError(f"unhandled case {case_id}")