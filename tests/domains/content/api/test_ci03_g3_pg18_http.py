"""CI03-G3 governed assigned-reviews HTTP matrix (PG18, ADR-AIEOS-064 O64-03/07)."""

from __future__ import annotations

import uuid
from uuid import UUID

import pytest
from sqlalchemy.engine import Engine

from aieos.development.coherent_school_context import development_coherent_school_context_provider
from aieos.domains.content.application.ports import CONTENT_REVIEW_DECIDE
from aieos.platform.security.authorization.decisions import PrincipalKind
from tests.domains.content.api.helpers_ci03_g1_i01 import CLASS_REF, problem_code
from tests.domains.content.api.helpers_ci03_g3 import (
    build_ci03_g3_http_app,
    client_for_principal,
    rsa_material,
    seed_g3_principals,
)
from tests.domains.content.application.helpers_ci03_g2_i01 import (
    seed_worksheet_in_review_governed,
)
from tests.domains.education.test_aieos_v1_hint_t1_persistence import FIXED_NOW
from tests.platform.security.authorization.helpers import seed_active_authority

pytestmark = [pytest.mark.ci03_g3_pg18]

pytest_plugins = ["tests.conftest_ci03_g2_i01"]


@pytest.fixture
def g3_tenant() -> UUID:
    return uuid.uuid7()


@pytest.fixture
def g3_owner() -> UUID:
    return uuid.uuid7()


@pytest.fixture
def g3_reviewer() -> UUID:
    return uuid.uuid7()


@pytest.fixture
def g3_publisher() -> UUID:
    return uuid.uuid7()


@pytest.fixture
def g3_worksheet_in_review(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
    g3_tenant: UUID,
    g3_owner: UUID,
) -> tuple[UUID, UUID]:
    return seed_worksheet_in_review_governed(
        ci03_g2_bootstrap_engine,
        ci03_g2_runtime_engine,
        tenant_id=g3_tenant,
        owner_id=g3_owner,
        class_ref=CLASS_REF,
        now=FIXED_NOW,
    )


@pytest.fixture
def g3_http_bundle(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
    g3_tenant: UUID,
    g3_owner: UUID,
    g3_reviewer: UUID,
    g3_publisher: UUID,
    g3_worksheet_in_review: tuple[UUID, UUID],
):
    private_key, public_jwk = rsa_material()
    seed_g3_principals(
        ci03_g2_bootstrap_engine,
        tenant_id=g3_tenant,
        owner_id=g3_owner,
        reviewer_id=g3_reviewer,
        publisher_id=g3_publisher,
    )
    provider = development_coherent_school_context_provider(tenant_id=g3_tenant)
    provider.set_teacher_class_authority(g3_owner, (CLASS_REF,))
    provider.set_reviewer_class_eligibility(g3_reviewer, (CLASS_REF,))
    app = build_ci03_g3_http_app(
        ci03_g2_runtime_engine,
        tenant_id=g3_tenant,
        owner_id=g3_owner,
        public_jwk=public_jwk,
        school_context_provider=provider,
        clock=lambda: FIXED_NOW,
    )
    content_id, version_id = g3_worksheet_in_review
    return {
        "app": app,
        "private_key": private_key,
        "tenant_id": g3_tenant,
        "content_id": content_id,
        "version_id": version_id,
        "owner_id": g3_owner,
        "reviewer_id": g3_reviewer,
        "publisher_id": g3_publisher,
    }


def _client(bundle: dict, principal_id: UUID):
    return client_for_principal(
        bundle["app"],
        bundle["private_key"],
        tenant_id=bundle["tenant_id"],
        principal_id=principal_id,
    )


def _issue(owner, content_id, version_id, reviewer_id: UUID) -> str:
    hdr = owner._g3_hdr  # type: ignore[attr-defined]
    response = owner.post(
        f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/issue-assigned-review",
        json={"reviewer_principal_id": str(reviewer_id)},
        headers=hdr({}),
    )
    assert response.status_code == 200, response.text
    assert response.headers.get("Cache-Control") == "no-store"
    return response.json()["assignment_id"]


def test_g3_issue_and_reviewer_get_minimal_qa(g3_http_bundle: dict) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    assignment_id = _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    response = reviewer.get(
        f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
        headers=hdr({}),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["assignment_id"] == assignment_id
    assert "ETag" in response.headers
    assert response.headers.get("Cache-Control") == "no-store"
    question = body["worksheet"]["questions"][0]
    assert question["answer"]
    assert question["explanation"]
    assert question["learner_hint"]


def test_g3_reviewer_review_queue_still_404(g3_http_bundle: dict) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    response = reviewer.get(
        f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}",
        headers=hdr({}),
    )
    assert response.status_code == 404
    assert problem_code(response) == "review_queue_item_not_found"


def test_g3_unassigned_decide_holder_get_404(
    g3_http_bundle: dict,
    ci03_g2_bootstrap_engine: Engine,
) -> None:
    third = uuid.uuid7()
    tenant_id = g3_http_bundle["tenant_id"]
    seed_active_authority(
        ci03_g2_bootstrap_engine,
        tenant_id=tenant_id,
        principal_id=third,
        principal_kind=PrincipalKind.HUMAN,
        capabilities=(CONTENT_REVIEW_DECIDE,),
    )
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    third_client = _client(g3_http_bundle, third)
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    hdr = third_client._g3_hdr  # type: ignore[attr-defined]
    response = third_client.get(
        f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
        headers=hdr({}),
    )
    assert response.status_code == 404
    assert problem_code(response) == "content_version_not_found"


def test_g3_generic_version_get_owner_only(g3_http_bundle: dict) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    response = reviewer.get(
        f"/api/v1/contents/{content_id}/versions/{version_id}",
        headers=hdr({}),
    )
    assert response.status_code == 404
    assert problem_code(response) == "content_version_not_found"


def test_g3_issue_idempotent_same_assignment(g3_http_bundle: dict) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    hdr = owner._g3_hdr  # type: ignore[attr-defined]
    key = f"idempotent-{uuid.uuid7()}"
    first = owner.post(
        f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/issue-assigned-review",
        json={"reviewer_principal_id": str(g3_http_bundle["reviewer_id"])},
        headers=hdr({"Idempotency-Key": key}),
    )
    second = owner.post(
        f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/issue-assigned-review",
        json={"reviewer_principal_id": str(g3_http_bundle["reviewer_id"])},
        headers=hdr({"Idempotency-Key": key}),
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["assignment_id"] == second.json()["assignment_id"]


def test_g3_revoke_then_reviewer_get_404(g3_http_bundle: dict) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    assignment_id = _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    hdr = owner._g3_hdr  # type: ignore[attr-defined]
    revoke = owner.post(
        f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/revoke-assigned-review",
        json={"assignment_id": assignment_id},
        headers=hdr({}),
    )
    assert revoke.status_code == 200
    r_hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    response = reviewer.get(
        f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
        headers=r_hdr({}),
    )
    assert response.status_code == 404
    assert problem_code(response) == "content_version_not_found"