"""CI03-G3 governed assigned-reviews HTTP matrix (PG18, ADR-AIEOS-064 O64-03/07)."""

from __future__ import annotations

import threading
import uuid
from uuid import UUID

import pytest
from sqlalchemy.engine import Engine

from aieos.development.coherent_school_context import (
    CLASS_REF_5A,
    development_coherent_school_context_provider,
)
from aieos.domains.content.application.ports import CONTENT_REVIEW_DECIDE
from aieos.domains.content.domain.identities import ContentId, ContentVersionId
from aieos.platform.api.etag import encode_revision_etag
from aieos.platform.security.authorization.decisions import PrincipalKind
from tests.domains.content.api.helpers_ci03_g1_i01 import auth_headers, problem_code
from tests.domains.content.api.helpers_ci03_g3 import (
    build_ci03_g3_http_app,
    client_for_principal,
    rsa_material,
    seed_g3_principals,
)
from tests.domains.content.application.helpers_ci03_g2_i01 import (
    seed_worksheet_in_review_governed,
)
from tests.domains.content.application.helpers_ci03_g2_i02_contention import (
    passive_head_slot_blocker,
)
from tests.domains.education.test_aieos_v1_hint_t1_persistence import FIXED_NOW
from tests.domains.education.test_aieos_v1_hint_t2 import (
    _hinted_ids_from_version,
    _positive_outcomes,
)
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
        class_ref=CLASS_REF_5A,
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
    provider.set_teacher_class_authority(g3_owner, (CLASS_REF_5A,))
    provider.set_reviewer_class_eligibility(g3_reviewer, (CLASS_REF_5A,))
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
        "public_jwk": public_jwk,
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


def test_g3_issue_and_reviewer_get_allowlisted_dto(g3_http_bundle: dict) -> None:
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
    assert body["content_id"] == str(content_id)
    assert body["version_id"] == str(version_id)
    etag = response.headers.get("ETag")
    assert etag == encode_revision_etag(int(body["aggregate_revision"]))
    assert response.headers.get("Cache-Control") == "no-store"
    worksheet = body["worksheet"]
    assert worksheet["title"]
    assert worksheet["instructions"]
    assert worksheet["questions"]
    assert worksheet["qa_assessments"]
    question = worksheet["questions"][0]
    assert question["question_id"]
    assert question["prompt"]
    assert question["question_type"] in {
        "multiple_choice",
        "short_answer",
        "true_false",
    }
    assert isinstance(question["options"], list)
    assert question["answer"]
    assert question["explanation"]
    assert question["learner_hint"]
    for assessment in worksheet["qa_assessments"]:
        assert "question_id" in assessment
        assert isinstance(assessment["hard_block_clear"], bool)
        assert isinstance(assessment["flags"], list)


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
    assert response.headers.get("Cache-Control") == "no-store"
    assert "answer" not in response.text.lower()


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
    assert response.headers.get("Cache-Control") == "no-store"
    assert "answer" not in response.text.lower()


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
    assert response.headers.get("Cache-Control") == "no-store"
    assert "answer" not in response.text.lower()


def test_g3_http_issue_get_attest_approve_publish(
    g3_http_bundle: dict,
    ci03_g2_runtime_engine: Engine,
) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    publisher = _client(g3_http_bundle, g3_http_bundle["publisher_id"])
    tenant_id = g3_http_bundle["tenant_id"]
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    r_hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    assigned = reviewer.get(
        f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
        headers=r_hdr({}),
    )
    assert assigned.status_code == 200, assigned.text
    etag = assigned.headers["ETag"]
    hinted_ids = _hinted_ids_from_version(
        ci03_g2_runtime_engine, tenant_id, version_id
    )
    attest = reviewer.post(
        f"/api/v1/contents/{content_id}/versions/{version_id}/actions/record-worksheet-hint-attestation",
        json={"per_question_outcomes": _positive_outcomes(hinted_ids)},
        headers=r_hdr({"If-Match": etag}),
    )
    assert attest.status_code == 201, attest.text
    approve = reviewer.post(
        f"/api/v1/contents/{content_id}/versions/{version_id}/actions/approve",
        json={},
        headers=r_hdr({"If-Match": attest.headers.get("ETag", etag)}),
    )
    assert approve.status_code == 200, approve.text
    pub_hdr = publisher._g3_hdr  # type: ignore[attr-defined]
    publish = publisher.post(
        f"/api/v1/contents/{content_id}/actions/publish",
        json={"version_id": str(version_id)},
        headers=pub_hdr({"If-Match": approve.headers["ETag"]}),
    )
    assert publish.status_code == 200, publish.text
    assert publish.json()["published_version_id"] == str(version_id)


def test_g3_attest_without_assigned_get_remains_governed(
    g3_http_bundle: dict,
    ci03_g2_runtime_engine: Engine,
) -> None:
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    tenant_id = g3_http_bundle["tenant_id"]
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    hinted_ids = _hinted_ids_from_version(
        ci03_g2_runtime_engine, tenant_id, version_id
    )
    response = reviewer.post(
        f"/api/v1/contents/{content_id}/versions/{version_id}/actions/record-worksheet-hint-attestation",
        json={"per_question_outcomes": _positive_outcomes(hinted_ids)},
        headers=hdr({"If-Match": encode_revision_etag(99)}),
    )
    assert response.status_code in {403, 404, 409, 412, 428}


def test_g3_wrong_content_correlation_404(g3_http_bundle: dict) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    other_content = uuid.uuid7()
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    response = reviewer.get(
        f"/api/v1/teacher-os/assigned-reviews/{other_content}/versions/{version_id}",
        headers=hdr({}),
    )
    assert response.status_code == 404
    assert response.headers.get("Cache-Control") == "no-store"


def test_g3_wrong_version_correlation_404(g3_http_bundle: dict) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    response = reviewer.get(
        f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{uuid.uuid7()}",
        headers=hdr({}),
    )
    assert response.status_code == 404


def test_g3_cross_tenant_assigned_read_404(
    g3_http_bundle: dict,
) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    forged_tenant = uuid.uuid7()
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    base = hdr({})
    token = base["Authorization"]
    response = reviewer.get(
        f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
        headers={"X-AIEOS-Tenant-ID": str(forged_tenant), "Authorization": token},
    )
    assert response.status_code in {403, 404}


def test_g3_uncomposed_assignment_bound_503(
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
    g3_tenant: UUID,
    g3_owner: UUID,
    g3_reviewer: UUID,
    g3_publisher: UUID,
    g3_worksheet_in_review: tuple[UUID, UUID],
) -> None:
    private_key, public_jwk = rsa_material()
    seed_g3_principals(
        ci03_g2_bootstrap_engine,
        tenant_id=g3_tenant,
        owner_id=g3_owner,
        reviewer_id=g3_reviewer,
        publisher_id=g3_publisher,
    )
    app = build_ci03_g3_http_app(
        ci03_g2_runtime_engine,
        tenant_id=g3_tenant,
        owner_id=g3_owner,
        public_jwk=public_jwk,
        compose_assignment_bound=False,
        clock=lambda: FIXED_NOW,
    )
    reviewer = client_for_principal(
        app, private_key, tenant_id=g3_tenant, principal_id=g3_reviewer
    )
    content_id, version_id = g3_worksheet_in_review
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    response = reviewer.get(
        f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
        headers=hdr({}),
    )
    assert response.status_code == 503
    assert response.headers.get("Cache-Control") == "no-store"


def test_g3_reviewer_class_loss_get_404(
    g3_http_bundle: dict,
    ci03_g2_runtime_engine: Engine,
) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    tenant_id = g3_http_bundle["tenant_id"]
    owner_id = g3_http_bundle["owner_id"]
    reviewer_id = g3_http_bundle["reviewer_id"]
    _issue(owner, content_id, version_id, reviewer_id)
    provider = development_coherent_school_context_provider(tenant_id=tenant_id)
    provider.set_teacher_class_authority(owner_id, (CLASS_REF_5A,))
    provider.set_reviewer_class_eligibility(reviewer_id, ())
    app = build_ci03_g3_http_app(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        owner_id=owner_id,
        public_jwk=g3_http_bundle["public_jwk"],
        school_context_provider=provider,
        clock=lambda: FIXED_NOW,
    )
    reviewer = client_for_principal(
        app,
        g3_http_bundle["private_key"],
        tenant_id=tenant_id,
        principal_id=reviewer_id,
    )
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    response = reviewer.get(
        f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
        headers=hdr({}),
    )
    assert response.status_code == 404
    assert problem_code(response) == "content_version_not_found"


def test_g3_http_get_waits_on_real_slot_lock(
    g3_http_bundle: dict,
    ci03_g2_runtime_engine: Engine,
) -> None:
    owner = _client(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = _client(g3_http_bundle, g3_http_bundle["reviewer_id"])
    tenant_id = g3_http_bundle["tenant_id"]
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    _issue(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    locks_acquired = threading.Event()
    release = threading.Event()
    blocker_pid: list[int | None] = [None]
    done = threading.Event()
    statuses: list[int] = []

    def blocker() -> None:
        passive_head_slot_blocker(
            ci03_g2_runtime_engine,
            tenant_id,
            content_id=ContentId(content_id),
            version_id=ContentVersionId(version_id),
            locks_acquired=locks_acquired,
            release=release,
            blocker_pid=blocker_pid,
            while_holding=lambda: release.wait(timeout=45),
        )

    def http_get() -> None:
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        statuses.append(response.status_code)
        done.set()

    blocker_thread = threading.Thread(target=blocker, name="g3-slot-blocker")
    blocker_thread.start()
    assert locks_acquired.wait(timeout=45)
    waiter = threading.Thread(target=http_get, name="g3-http-waiter")
    waiter.start()
    assert not done.wait(timeout=0.25)
    release.set()
    blocker_thread.join(timeout=45)
    assert done.wait(timeout=45)
    waiter.join(timeout=45)
    assert statuses == [200]
    assert blocker_pid[0] is not None