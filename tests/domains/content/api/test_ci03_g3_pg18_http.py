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
from aieos.platform.api.etag import encode_revision_etag
from aieos.platform.security.authorization.decisions import PrincipalKind
from tests.domains.content.api.helpers_ci03_g1_i01 import auth_headers, problem_code
from tests.domains.content.api.helpers_ci03_g3 import (
    build_ci03_g3_http_app,
    client_for_principal,
    g3_client_for,
    issue_assigned_review_http,
    rsa_material,
    seed_g3_principals,
)
from tests.domains.content.application.helpers_ci03_g2_i02_contention import (
    ContendingContentUowFactory,
)
from tests.domains.content.application.helpers_ci03_g2_i02_snapshot import (
    assignment_valid_until,
)
from tests.domains.content.api.helpers_ci03_g3_matrix import (
    coerce_content_id,
    coerce_version_id,
    head_aggregate_revision,
    HeadHoldingContentUowFactory,
    run_read_wins_http_then_http_revoke,
    run_revoke_wins_http_read_denied,
)
from aieos.domains.content.domain.identities import ReviewAssignmentId
from tests.domains.education.test_aieos_v1_hint_t1_persistence import FIXED_NOW
from tests.domains.education.test_aieos_v1_hint_t2 import (
    _hinted_ids_from_version,
    _positive_outcomes,
)
from tests.platform.security.authorization.helpers import seed_active_authority

pytestmark = [pytest.mark.ci03_g3_pg18]

pytest_plugins = ["tests.domains.content.api.conftest_ci03_g3_pg18"]


def test_g3_issue_and_reviewer_get_allowlisted_dto(
    g3_http_bundle: dict, ci03_g2_runtime_engine: Engine
) -> None:
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = g3_client_for(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    assignment_id = issue_assigned_review_http(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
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
    types = {question["question_type"] for question in worksheet["questions"]}
    assert {"multiple_choice", "short_answer", "true_false"} <= types
    stored_revision = head_aggregate_revision(
        ci03_g2_runtime_engine,
        tenant_id=g3_http_bundle["tenant_id"],
        content_id=content_id,
    )
    assert int(body["aggregate_revision"]) == stored_revision
    assert etag == encode_revision_etag(stored_revision)


def test_g3_reviewer_review_queue_still_404(g3_http_bundle: dict) -> None:
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = g3_client_for(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    issue_assigned_review_http(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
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
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    third_client = g3_client_for(g3_http_bundle, third)
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    issue_assigned_review_http(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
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
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = g3_client_for(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    issue_assigned_review_http(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    response = reviewer.get(
        f"/api/v1/contents/{content_id}/versions/{version_id}",
        headers=hdr({}),
    )
    assert response.status_code == 404
    assert problem_code(response) == "content_version_not_found"
    assert "answer" not in response.text.lower()
    assert response.headers.get("Cache-Control") is None


def test_g3_issue_idempotent_same_assignment(g3_http_bundle: dict) -> None:
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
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
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = g3_client_for(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    assignment_id = issue_assigned_review_http(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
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
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = g3_client_for(g3_http_bundle, g3_http_bundle["reviewer_id"])
    publisher = g3_client_for(g3_http_bundle, g3_http_bundle["publisher_id"])
    tenant_id = g3_http_bundle["tenant_id"]
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    issue_assigned_review_http(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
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


def test_g3_attest_without_assignment_denied(
    g3_http_bundle: dict,
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    reviewer = g3_client_for(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    tenant_id = g3_http_bundle["tenant_id"]
    revision = head_aggregate_revision(
        ci03_g2_runtime_engine, tenant_id=tenant_id, content_id=content_id
    )
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    hinted_ids = _hinted_ids_from_version(
        ci03_g2_runtime_engine, tenant_id, version_id
    )
    response = reviewer.post(
        f"/api/v1/contents/{content_id}/versions/{version_id}/actions/record-worksheet-hint-attestation",
        json={"per_question_outcomes": _positive_outcomes(hinted_ids)},
        headers=hdr({"If-Match": encode_revision_etag(revision)}),
    )
    assert response.status_code in {403, 404}
    assert head_aggregate_revision(
        ci03_g2_runtime_engine, tenant_id=tenant_id, content_id=content_id
    ) == revision


def test_g3_attest_with_assignment_without_prior_get(
    g3_http_bundle: dict,
    ci03_g2_runtime_engine: Engine,
) -> None:
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    reviewer = g3_client_for(g3_http_bundle, g3_http_bundle["reviewer_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    tenant_id = g3_http_bundle["tenant_id"]
    issue_assigned_review_http(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    revision = head_aggregate_revision(
        ci03_g2_runtime_engine, tenant_id=tenant_id, content_id=content_id
    )
    hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
    hinted_ids = _hinted_ids_from_version(
        ci03_g2_runtime_engine, tenant_id, version_id
    )
    response = reviewer.post(
        f"/api/v1/contents/{content_id}/versions/{version_id}/actions/record-worksheet-hint-attestation",
        json={"per_question_outcomes": _positive_outcomes(hinted_ids)},
        headers=hdr({"If-Match": encode_revision_etag(revision)}),
    )
    assert response.status_code == 201, response.text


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


def test_g3_contention_revoke_wins_http_read_denied(
    g3_http_bundle: dict,
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    tenant_id = g3_http_bundle["tenant_id"]
    assignment_id = issue_assigned_review_http(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    contending = threading.Event()
    waiter_pid: list[int | None] = [None]
    contend_factory = ContendingContentUowFactory(
        ci03_g2_runtime_engine,
        contending=contending,
        waiter_pid=waiter_pid,
    )
    provider = development_coherent_school_context_provider(tenant_id=tenant_id)
    provider.set_teacher_class_authority(g3_http_bundle["owner_id"], (CLASS_REF_5A,))
    provider.set_reviewer_class_eligibility(g3_http_bundle["reviewer_id"], (CLASS_REF_5A,))
    read_app = build_ci03_g3_http_app(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        owner_id=g3_http_bundle["owner_id"],
        public_jwk=g3_http_bundle["public_jwk"],
        school_context_provider=provider,
        clock=lambda: FIXED_NOW,
        uow_factory=contend_factory,
    )
    reviewer = client_for_principal(
        read_app,
        g3_http_bundle["private_key"],
        tenant_id=tenant_id,
        principal_id=g3_http_bundle["reviewer_id"],
    )
    run_revoke_wins_http_read_denied(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        runtime_engine=ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        owner_id=g3_http_bundle["owner_id"],
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        reviewer_client=reviewer,
        provider=provider,
        clock=lambda: FIXED_NOW,
        contending=contending,
        waiter_pid=waiter_pid,
    )


def test_g3_contention_read_wins_then_http_revoke(
    g3_http_bundle: dict,
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    owner = g3_client_for(g3_http_bundle, g3_http_bundle["owner_id"])
    content_id = g3_http_bundle["content_id"]
    version_id = g3_http_bundle["version_id"]
    tenant_id = g3_http_bundle["tenant_id"]
    assignment_id = issue_assigned_review_http(owner, content_id, version_id, g3_http_bundle["reviewer_id"])
    provider = development_coherent_school_context_provider(tenant_id=tenant_id)
    provider.set_teacher_class_authority(g3_http_bundle["owner_id"], (CLASS_REF_5A,))
    provider.set_reviewer_class_eligibility(g3_http_bundle["reviewer_id"], (CLASS_REF_5A,))
    head_held = threading.Event()
    release = threading.Event()
    holder_pid: list[int | None] = [None]
    contending = threading.Event()
    waiter_pid: list[int | None] = [None]
    read_factory = HeadHoldingContentUowFactory(
        ci03_g2_runtime_engine,
        head_held=head_held,
        release=release,
        holder_pid=holder_pid,
    )
    revoke_contend_factory = ContendingContentUowFactory(
        ci03_g2_runtime_engine,
        contending=contending,
        waiter_pid=waiter_pid,
    )
    read_app = build_ci03_g3_http_app(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        owner_id=g3_http_bundle["owner_id"],
        public_jwk=g3_http_bundle["public_jwk"],
        school_context_provider=provider,
        clock=lambda: FIXED_NOW,
        uow_factory=read_factory,
    )
    revoke_app = build_ci03_g3_http_app(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        owner_id=g3_http_bundle["owner_id"],
        public_jwk=g3_http_bundle["public_jwk"],
        school_context_provider=provider,
        clock=lambda: FIXED_NOW,
        uow_factory=revoke_contend_factory,
    )
    read_client = client_for_principal(
        read_app,
        g3_http_bundle["private_key"],
        tenant_id=tenant_id,
        principal_id=g3_http_bundle["reviewer_id"],
    )
    owner_client = client_for_principal(
        revoke_app,
        g3_http_bundle["private_key"],
        tenant_id=tenant_id,
        principal_id=g3_http_bundle["owner_id"],
    )
    run_read_wins_http_then_http_revoke(
        bootstrap_engine=ci03_g2_bootstrap_engine,
        read_client=read_client,
        owner_client=owner_client,
        content_id=content_id,
        version_id=version_id,
        assignment_id=assignment_id,
        contending=contending,
        waiter_pid=waiter_pid,
        head_held=head_held,
        release=release,
        holder_pid=holder_pid,
    )


def test_g3_expiry_crosses_lock_wait_assigned_read(
    g3_http_bundle: dict,
    ci03_g2_bootstrap_engine: Engine,
    ci03_g2_runtime_engine: Engine,
) -> None:
    from datetime import UTC, datetime, timedelta

    from tests.domains.content.application.helpers_ci03_g2_i02_contention import (
        passive_head_slot_blocker,
    )
    from tests.domains.learning.helpers_aieos_v1_hint_b_r2 import assert_genuine_lock_contention

    clock_at = {"now": FIXED_NOW}
    clock = lambda: clock_at["now"]

    tenant_id = g3_http_bundle["tenant_id"]
    provider = development_coherent_school_context_provider(tenant_id=tenant_id)
    provider.set_teacher_class_authority(g3_http_bundle["owner_id"], (CLASS_REF_5A,))
    provider.set_reviewer_class_eligibility(g3_http_bundle["reviewer_id"], (CLASS_REF_5A,))
    app = build_ci03_g3_http_app(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        owner_id=g3_http_bundle["owner_id"],
        public_jwk=g3_http_bundle["public_jwk"],
        school_context_provider=provider,
        clock=clock,
    )
    owner = client_for_principal(
        app,
        g3_http_bundle["private_key"],
        tenant_id=tenant_id,
        principal_id=g3_http_bundle["owner_id"],
    )
    contending = threading.Event()
    waiter_pid: list[int | None] = [None]
    contend_factory = ContendingContentUowFactory(
        ci03_g2_runtime_engine,
        contending=contending,
        waiter_pid=waiter_pid,
    )
    read_app = build_ci03_g3_http_app(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        owner_id=g3_http_bundle["owner_id"],
        public_jwk=g3_http_bundle["public_jwk"],
        school_context_provider=provider,
        clock=clock,
        uow_factory=contend_factory,
    )
    reviewer = client_for_principal(
        read_app,
        g3_http_bundle["private_key"],
        tenant_id=tenant_id,
        principal_id=g3_http_bundle["reviewer_id"],
    )
    content_id = coerce_content_id(g3_http_bundle["content_id"])
    version_id = coerce_version_id(g3_http_bundle["version_id"])
    assignment_id = issue_assigned_review_http(
        owner, content_id, version_id, g3_http_bundle["reviewer_id"]
    )
    persisted_valid_until = assignment_valid_until(
        ci03_g2_runtime_engine,
        tenant_id=tenant_id,
        assignment_id=ReviewAssignmentId(UUID(assignment_id)),
    )

    blocker_ready = threading.Event()
    release = threading.Event()
    blocker_pid: list[int | None] = [None]
    waiter_status: list[int] = []
    blocker_errors: list[BaseException] = []

    def blocker() -> None:
        try:
            passive_head_slot_blocker(
                ci03_g2_runtime_engine,
                tenant_id,
                content_id=content_id,
                version_id=version_id,
                locks_acquired=blocker_ready,
                release=release,
                blocker_pid=blocker_pid,
            )
        except BaseException as exc:  # noqa: BLE001
            blocker_errors.append(exc)

    def worker() -> None:
        hdr = reviewer._g3_hdr  # type: ignore[attr-defined]
        response = reviewer.get(
            f"/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}",
            headers=hdr({}),
        )
        waiter_status.append(response.status_code)

    blocker_thread = threading.Thread(target=blocker, name="expiry-blocker")
    worker_thread: threading.Thread | None = None
    try:
        blocker_thread.start()
        assert blocker_ready.wait(timeout=30)
        worker_thread = threading.Thread(target=worker, name="expiry-read")
        worker_thread.start()
        assert contending.wait(timeout=30)
        clock_at["now"] = persisted_valid_until + timedelta(seconds=1)
        assert clock_at["now"] > persisted_valid_until
        assert_genuine_lock_contention(
            ci03_g2_bootstrap_engine,
            waiter_thread=worker_thread,
            waiter_pid=waiter_pid[0],
            holder_pid=blocker_pid[0],
            locks_held=blocker_ready,
            release=release,
        )
    finally:
        release.set()
        blocker_thread.join(timeout=30)
        if worker_thread is not None:
            worker_thread.join(timeout=30)
    assert not blocker_errors
    assert waiter_status == [404]