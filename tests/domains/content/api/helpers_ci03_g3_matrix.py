"""CI03-G3 PG18 security matrix helpers (contention + identity coercion)."""

from __future__ import annotations

import threading
import uuid
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

from aieos.domains.content.application.assigned_review_read import GetAssignedReviewService
from aieos.domains.content.application.audit import api_mutation_audit_provenance
from aieos.domains.content.domain.identities import (
    ContentId,
    ContentVersionId,
    ReviewAssignmentId,
)
from aieos.domains.content.infrastructure.persistence.uow import (
    SqlAlchemyContentUnitOfWork,
    SqlAlchemyContentUnitOfWorkFactory,
)
from aieos.platform.events.models import MutationEventContext
from tests.domains.content.application.helpers_ci03_g2_i02_contention import (
    ContendingContentUowFactory,
    revoke_service_with_factory,
    run_two_party_contention,
    SlotHoldingContentUowFactory,
)
from tests.domains.learning.helpers_aieos_v1_hint_b_r2 import assert_genuine_lock_contention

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
    ("reviewer_membership_revoked", "test_g3_security_matrix[reviewer_membership_revoked_read]"),
    ("issue_unauthorized_reviewer", "test_g3_security_matrix[reviewer_cannot_issue]"),
    ("revoke_unauthorized_reviewer", "test_g3_security_matrix[reviewer_cannot_revoke]"),
    ("stale_revoke_assignment_id", "test_g3_security_matrix[stale_revoke_wrong_assignment]"),
    ("assigned_anonymous_401", "test_g3_security_matrix[assigned_read_anonymous]"),
    ("issue_missing_idempotency_422", "test_g3_security_matrix[issue_missing_idempotency_key]"),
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
    cid = coerce_content_id(content_id)
    with SqlAlchemyContentUnitOfWorkFactory(runtime_engine)(tenant_id) as uow:
        head = uow.contents.get_head(cid)
        assert head is not None
        return int(head.aggregate_revision)


def active_assignment_count(
    bootstrap_engine: Engine,
    *,
    tenant_id: UUID,
    content_id: ContentId | UUID,
    version_id: ContentVersionId | UUID,
) -> int:
    cid = coerce_content_id(content_id).value
    vid = coerce_version_id(version_id).value
    with bootstrap_engine.connect() as conn:
        return int(
            conn.execute(
                text(
                    """
                    SELECT count(*)
                    FROM content.review_assignments
                    WHERE tenant_id = :tid
                      AND content_id = :cid
                      AND version_id = :vid
                      AND revoked_at IS NULL
                    """
                ),
                {"tid": tenant_id, "cid": cid, "vid": vid},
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


class _HeadHoldingContentUowFactory:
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
    )


def run_revoke_wins_http_read_denied(
    *,
    bootstrap_engine: Engine,
    runtime_engine: Engine,
    tenant_id: UUID,
    owner_id: UUID,
    reviewer_id: UUID,
    content_id: ContentId | UUID,
    version_id: ContentVersionId | UUID,
    assignment_id: str,
    reviewer_client: TestClient,
    provider: Any,
    clock: Any,
) -> None:
    """Governed revoke holds slot; HTTP assigned-read contends then returns hidden 404."""
    cid = coerce_content_id(content_id)
    vid = coerce_version_id(version_id)
    aid = ReviewAssignmentId(UUID(assignment_id))
    slot_held = threading.Event()
    contending = threading.Event()
    release = threading.Event()
    holder_pid: list[int | None] = [None]
    waiter_pid: list[int | None] = [None]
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
        hdr = reviewer_client._g3_hdr  # type: ignore[attr-defined]
        response = reviewer_client.get(
            f"/api/v1/teacher-os/assigned-reviews/{cid}/versions/{vid}",
            headers=hdr({}),
        )
        waiter_status.append(response.status_code)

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
    assert waiter_status == [404]


def run_read_wins_then_http_revoke(
    *,
    bootstrap_engine: Engine,
    runtime_engine: Engine,
    tenant_id: UUID,
    owner_id: UUID,
    reviewer_id: UUID,
    content_id: ContentId | UUID,
    version_id: ContentVersionId | UUID,
    assignment_id: str,
    assignment_bound: Any,
    reviewer_client: TestClient,
    provider: Any,
    clock: Any,
) -> None:
    """Assigned read holds head; HTTP revoke waits; post-revoke assigned GET denies."""
    cid = coerce_content_id(content_id)
    vid = coerce_version_id(version_id)
    head_held = threading.Event()
    contending = threading.Event()
    release = threading.Event()
    holder_pid: list[int | None] = [None]
    waiter_pid: list[int | None] = [None]
    head_factory = _HeadHoldingContentUowFactory(
        runtime_engine,
        head_held=head_held,
        release=release,
        holder_pid=holder_pid,
    )
    read_service = GetAssignedReviewService(
        head_factory,
        assignment_bound=assignment_bound,
    )
    contending_factory = ContendingContentUowFactory(
        runtime_engine,
        contending=contending,
        waiter_pid=waiter_pid,
    )
    revoke = revoke_service_with_factory(
        runtime_engine,
        tenant_id,
        uow_factory=contending_factory,
        clock=clock,
        provider=provider,
    )
    holder_errors: list[BaseException] = []
    revoke_errors: list[BaseException] = []

    def holder() -> None:
        try:
            read_service.get(
                tenant_id,
                reviewer_id,
                effective_actor_id=reviewer_id,
                content_id=cid,
                version_id=vid,
            )
        except BaseException as exc:  # noqa: BLE001
            holder_errors.append(exc)
            raise

    def waiter() -> None:
        try:
            revoke.revoke(
                tenant_id,
                owner_id,
                content_id=cid,
                version_id=vid,
                assignment_id=ReviewAssignmentId(UUID(assignment_id)),
                idempotency_key=f"g3-contend-revoke2-{uuid.uuid7()}",
                event_context=_event_context(owner_id),
                audit_provenance=api_mutation_audit_provenance(owner_id),
            )
        except BaseException as exc:  # noqa: BLE001
            revoke_errors.append(exc)
            raise

    holder_thread = threading.Thread(target=holder, name="g3-read-holder")
    waiter_thread: threading.Thread | None = None
    try:
        holder_thread.start()
        assert head_held.wait(timeout=30.0)
        waiter_thread = threading.Thread(target=waiter, name="g3-revoke-waiter")
        waiter_thread.start()
        assert contending.wait(timeout=30.0)
        assert_genuine_lock_contention(
            bootstrap_engine,
            waiter_thread=waiter_thread,
            waiter_pid=waiter_pid[0],
            holder_pid=holder_pid[0],
            locks_held=head_held,
            release=release,
        )
    finally:
        release.set()
        holder_thread.join(timeout=30.0)
        if waiter_thread is not None:
            waiter_thread.join(timeout=30.0)
        assert not holder_thread.is_alive()
        if waiter_thread is not None:
            assert not waiter_thread.is_alive()

    if holder_errors:
        raise holder_errors[0]
    if revoke_errors:
        raise revoke_errors[0]

    hdr = reviewer_client._g3_hdr  # type: ignore[attr-defined]
    after = reviewer_client.get(
        f"/api/v1/teacher-os/assigned-reviews/{cid}/versions/{vid}",
        headers=hdr({}),
    )
    assert after.status_code == 404