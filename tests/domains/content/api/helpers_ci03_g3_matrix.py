"""CI03-G3 PG18 security matrix helpers (contention + identity coercion)."""

from __future__ import annotations

import threading
import uuid
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

from aieos.domains.content.application.audit import api_mutation_audit_provenance
from aieos.domains.content.domain.identities import (
    ContentId,
    ContentVersionId,
    ReviewAssignmentId,
)
from aieos.domains.content.infrastructure.persistence.uow import SqlAlchemyContentUnitOfWork
from aieos.platform.events.models import MutationEventContext
from tests.domains.content.application.helpers_ci03_g2_i02_contention import (
    ContendingContentUowFactory,
    revoke_service_with_factory,
    run_two_party_contention,
    SlotHoldingContentUowFactory,
)
# Chief traceability: #82 invariant -> executed G3 test id or credited G2 baseline.
G3_HTTP_TRACEABILITY: tuple[tuple[str, str], ...] = (
    ("issue_get_attest_approve_publish", "test_g3_http_issue_get_attest_approve_publish"),
    ("allowlisted_dto_etag_no_store", "test_g3_issue_and_reviewer_get_allowlisted_dto"),
    ("reviewer_queue_404", "test_g3_reviewer_review_queue_still_404"),
    ("unassigned_decide_holder_404", "test_g3_unassigned_decide_holder_get_404"),
    ("generic_version_owner_only_404", "test_g3_generic_version_get_owner_only"),
    ("issue_idempotency", "test_g3_issue_idempotent_same_assignment"),
    ("revoke_then_read_404", "test_g3_revoke_then_reviewer_get_404"),
    ("attest_without_assignment", "test_g3_attest_without_assignment_denied"),
    ("attest_with_assignment_no_get", "test_g3_attest_with_assignment_without_prior_get"),
    ("wrong_content_correlation", "test_g3_security_matrix[wrong_content_version_pair]"),
    ("cross_tenant", "test_g3_security_matrix[cross_tenant_forged_header]"),
    ("uncomposed_503", "test_g3_uncomposed_assignment_bound_503"),
    ("reviewer_class_loss", "test_g3_security_matrix[reviewer_class_eligibility_empty]"),
    ("issuer_class_loss_read", "test_g3_security_matrix[issuer_teacher_class_removed_read]"),
    ("issuer_suspended_read", "test_g3_security_matrix[issuer_suspended_read]"),
    ("reviewer_suspended_read", "test_g3_security_matrix[reviewer_suspended_read]"),
    ("issuer_workload_read", "test_g3_security_matrix[issuer_kind_workload_read]"),
    ("reviewer_workload_read", "test_g3_security_matrix[reviewer_kind_workload_read]"),
    ("issuer_membership_revoked_read", "test_g3_security_matrix[issuer_membership_revoked_read]"),
    ("reviewer_membership_revoked", "test_g3_security_matrix[reviewer_membership_revoked_read]"),
    ("issuer_assign_capability_revoked", "test_g3_security_matrix[issuer_assign_grant_revoked_issue]"),
    ("issuer_submit_capability_revoked", "test_g3_security_matrix[issuer_submit_grant_revoked_issue]"),
    ("reviewer_decide_capability_revoked", "test_g3_security_matrix[reviewer_decide_grant_revoked_read]"),
    ("unavailable_school_context", "test_g3_security_matrix[unavailable_school_context_reader]"),
    ("owner_self_assigned_read_404", "test_g3_security_matrix[owner_self_assigned_read_404]"),
    ("issue_unauthorized_reviewer", "test_g3_security_matrix[reviewer_cannot_issue]"),
    ("revoke_unauthorized_reviewer", "test_g3_security_matrix[reviewer_cannot_revoke]"),
    ("stale_revoke_assignment_id", "test_g3_security_matrix[stale_revoke_wrong_assignment]"),
    ("revoke_replay_idempotency", "test_g3_security_matrix[revoke_idempotent_replay]"),
    ("assigned_anonymous_401", "test_g3_security_matrix[assigned_read_anonymous]"),
    ("issue_missing_idempotency_400", "test_g3_security_matrix[issue_missing_idempotency_key]"),
    ("contention_revoke_wins", "test_g3_contention_revoke_wins_http_read_denied"),
    ("contention_read_wins", "test_g3_contention_read_wins_then_http_revoke"),
    ("expiry_crosses_lock_wait", "test_g3_expiry_crosses_lock_wait_assigned_read"),
    ("hint_free_worksheet_at_1", "G2:helpers_ci03_g2_i02_historical_hinted (unchanged)"),
    ("terminal_approved_state", "G2:test_ci03_g2_i02_r4b3r1 terminal APPROVE (unchanged)"),
    ("superseded_assignment_reissue", "test_g3_security_matrix[superseded_assignment_reissue]"),
)


def coerce_content_id(value: ContentId | UUID) -> ContentId:
    if isinstance(value, ContentId):
        return value
    return ContentId(value)


def coerce_version_id(value: ContentVersionId | UUID) -> ContentVersionId:
    if isinstance(value, ContentVersionId):
        return value
    return ContentVersionId(value)


def head_aggregate_revision(
    runtime_engine: Engine, *, tenant_id: UUID, content_id: ContentId | UUID
) -> int:
    cid = coerce_content_id(content_id).value
    with runtime_engine.connect() as conn:
        conn.execute(
            text("SELECT set_config('aieos.tenant_id', :tid, true)"),
            {"tid": str(tenant_id)},
        )
        return int(
            conn.execute(
                text(
                    """
                    SELECT aggregate_revision FROM content.contents
                    WHERE content_id = :cid
                    """
                ),
                {"cid": cid},
            ).scalar_one()
        )


def slot_active_assignment_id(
    bootstrap_engine: Engine,
    *,
    content_id: ContentId | UUID,
    version_id: ContentVersionId | UUID,
) -> UUID | None:
    cid = coerce_content_id(content_id).value
    vid = coerce_version_id(version_id).value
    with bootstrap_engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT active_assignment_id
                FROM content.review_current_assignments
                WHERE content_id = :cid AND version_id = :vid
                """
            ),
            {"cid": cid, "vid": vid},
        ).scalar_one_or_none()
        return UUID(str(row)) if row is not None else None


def issuance_count(
    bootstrap_engine: Engine,
    *,
    tenant_id: UUID,
    assignment_id: UUID | str,
) -> int:
    aid = str(assignment_id)
    with bootstrap_engine.connect() as conn:
        return int(
            conn.execute(
                text(
                    """
                    SELECT count(*) FROM content.review_assignment_issuances
                    WHERE tenant_id = :tid AND assignment_id = :aid
                    """
                ),
                {"tid": tenant_id, "aid": aid},
            ).scalar_one()
        )


def revocation_count(bootstrap_engine: Engine, *, assignment_id: UUID | str) -> int:
    aid = str(assignment_id)
    with bootstrap_engine.connect() as conn:
        return int(
            conn.execute(
                text(
                    """
                    SELECT count(*) FROM content.review_assignment_revocations
                    WHERE assignment_id = :aid
                    """
                ),
                {"aid": aid},
            ).scalar_one()
        )


class _HeadHoldingContentUow(SqlAlchemyContentUnitOfWork):
    """Holds content head FOR UPDATE until release is set (read-path contention)."""

    def __init__(
        self,
        engine: Engine,
        execution_tenant_id: UUID,
        *,
        head_held: threading.Event,
        release: threading.Event,
        holder_pid: list[int | None],
    ) -> None:
        super().__init__(engine, execution_tenant_id)
        self._head_held = head_held
        self._release = release
        self._holder_pid = holder_pid

    def __enter__(self) -> _HeadHoldingContentUow:
        super().__enter__()
        original = self.contents.get_head_for_update
        connection = self._connection
        assert connection is not None

        def get_head_for_update(content_id: ContentId) -> Any:
            row = original(content_id)
            self._holder_pid[0] = connection.execute(
                text("SELECT pg_backend_pid()")
            ).scalar_one()
            self._head_held.set()
            if not self._release.wait(timeout=30.0):
                raise TimeoutError("head hold release timed out")
            return row

        self.contents.get_head_for_update = get_head_for_update  # type: ignore[method-assign]
        return self


class HeadHoldingContentUowFactory:
    """Factory wiring HTTP GET assigned-read head-lock contention."""

    def __init__(
        self,
        engine: Engine,
        *,
        head_held: threading.Event,
        release: threading.Event,
        holder_pid: list[int | None],
    ) -> None:
        self._engine = engine
        self._head_held = head_held
        self._release = release
        self._holder_pid = holder_pid

    def __call__(self, execution_tenant_id: UUID) -> _HeadHoldingContentUow:
        return _HeadHoldingContentUow(
            self._engine,
            execution_tenant_id,
            head_held=self._head_held,
            release=self._release,
            holder_pid=self._holder_pid,
        )


def _event_context(principal_id: UUID) -> MutationEventContext:
    return MutationEventContext(
        correlation_id=uuid.uuid7(),
        causation_id=uuid.uuid7(),
        actor_principal_id=principal_id,
        effective_actor_id=principal_id,
    )


def run_revoke_wins_http_read_denied(
    *,
    bootstrap_engine: Engine,
    runtime_engine: Engine,
    tenant_id: UUID,
    owner_id: UUID,
    content_id: ContentId | UUID,
    version_id: ContentVersionId | UUID,
    assignment_id: str,
    reviewer_client: TestClient,
    provider: Any,
    clock: Any,
    contending: threading.Event,
    waiter_pid: list[int | None],
) -> None:
    """Governed revoke holds slot; HTTP assigned-read contends then returns hidden 404."""
    cid = coerce_content_id(content_id)
    vid = coerce_version_id(version_id)
    aid = ReviewAssignmentId(UUID(assignment_id))
    slot_held = threading.Event()
    release = threading.Event()
    holder_pid: list[int | None] = [None]
    hold_factory = SlotHoldingContentUowFactory(
        runtime_engine,
        slot_held=slot_held,
        release=release,
        holder_pid=holder_pid,
    )
    revoke = revoke_service_with_factory(
        runtime_engine,
        tenant_id,
        uow_factory=hold_factory,
        clock=clock,
        provider=provider,
    )
    waiter_status: list[int] = []
    worker_errors: list[BaseException] = []

    def holder() -> None:
        revoke.revoke(
            tenant_id,
            owner_id,
            content_id=cid,
            version_id=vid,
            assignment_id=aid,
            idempotency_key=f"g3-contend-revoke-{uuid.uuid7()}",
            event_context=_event_context(owner_id),
            audit_provenance=api_mutation_audit_provenance(owner_id),
        )

    def waiter() -> None:
        try:
            hdr = reviewer_client._g3_hdr  # type: ignore[attr-defined]
            response = reviewer_client.get(
                f"/api/v1/teacher-os/assigned-reviews/{cid}/versions/{vid}",
                headers=hdr({}),
            )
            waiter_status.append(response.status_code)
        except BaseException as exc:  # noqa: BLE001
            worker_errors.append(exc)
            raise

    run_two_party_contention(
        observer_engine=bootstrap_engine,
        holder_worker=holder,
        waiter_worker=waiter,
        slot_held=slot_held,
        contending=contending,
        holder_pid=holder_pid,
        waiter_pid=waiter_pid,
        release=release,
    )
    if worker_errors:
        raise worker_errors[0]
    assert waiter_status == [404]


def run_read_wins_http_then_http_revoke(
    *,
    bootstrap_engine: Engine,
    read_client: TestClient,
    owner_client: TestClient,
    content_id: ContentId | UUID,
    version_id: ContentVersionId | UUID,
    assignment_id: str,
    contending: threading.Event,
    waiter_pid: list[int | None],
    head_held: threading.Event,
    release: threading.Event,
    holder_pid: list[int | None],
) -> dict[str, Any]:
    """HTTP assigned-read holds head; HTTP revoke waits; returns materialized GET payload metadata."""
    cid = coerce_content_id(content_id)
    vid = coerce_version_id(version_id)
    holder_payload: dict[str, Any] = {}
    revoke_status: list[int] = []

    def holder() -> None:
        hdr = read_client._g3_hdr  # type: ignore[attr-defined]
        response = read_client.get(
            f"/api/v1/teacher-os/assigned-reviews/{cid}/versions/{vid}",
            headers=hdr({}),
        )
        holder_payload["status"] = response.status_code
        if response.status_code == 200:
            body = response.json()
            holder_payload["assignment_id"] = body.get("assignment_id")

    def waiter() -> None:
        hdr = owner_client._g3_hdr  # type: ignore[attr-defined]
        response = owner_client.post(
            f"/api/v1/teacher-os/review-queue/{cid}/versions/{vid}/actions/revoke-assigned-review",
            json={"assignment_id": assignment_id},
            headers=hdr({}),
        )
        revoke_status.append(response.status_code)

    run_two_party_contention(
        observer_engine=bootstrap_engine,
        holder_worker=holder,
        waiter_worker=waiter,
        slot_held=head_held,
        contending=contending,
        holder_pid=holder_pid,
        waiter_pid=waiter_pid,
        release=release,
        locks_held=head_held,
    )
    assert holder_payload.get("status") == 200
    assert holder_payload.get("assignment_id") == assignment_id
    assert revoke_status == [200]
    hdr = read_client._g3_hdr  # type: ignore[attr-defined]
    after = read_client.get(
        f"/api/v1/teacher-os/assigned-reviews/{cid}/versions/{vid}",
        headers=hdr({}),
    )
    assert after.status_code == 404
    return holder_payload