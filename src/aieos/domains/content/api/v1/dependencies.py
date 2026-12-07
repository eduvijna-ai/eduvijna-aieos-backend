"""HTTP dependencies. Tenant header is resolver input, not tenant authority."""

from __future__ import annotations

from typing import Annotated

from fastapi import Header, Request

from aieos.domains.content.application.create import CreateContentService
from aieos.domains.content.application.assigned_review_read import GetAssignedReviewService
from aieos.domains.content.application.http_append import (
    GetContentVersionService,
    HttpAppendContentVersionService,
)
from aieos.domains.content.application.assigned_review_commands import (
    HttpIssueAssignedReviewService,
    HttpRevokeAssignedReviewService,
)
from aieos.domains.content.application.worksheet_hint_append import (
    AppendWorksheetLearnerHintsContentVersionService,
)
from aieos.domains.content.application.worksheet_hint_attestation_record import (
    RecordWorksheetLearnerHintAttestationService,
)
from aieos.domains.content.application.queries import GetContentService, ListContentsService
from aieos.domains.content.application.review_queue import (
    GetTeacherReviewQueueItemService,
    ListTeacherReviewQueueService,
)
from aieos.domains.content.application.library import (
    GetTeacherLibraryItemService,
    GetTeacherLibraryVersionService,
    ListTeacherLibraryService,
)
from aieos.platform.api.context import TENANT_ID_HEADER, parse_requested_tenant_id
from aieos.platform.api.pagination import CursorCodec
from aieos.platform.security.authenticator import RequestIdentityAuthenticator
from aieos.platform.security.context import (
    AuthenticationUnavailableError,
    SecurityContextResolver,
    TrustedSecurityContext,
    UnauthenticatedError,
)


def resolve_trusted_context(
    request: Request,
    x_aieos_tenant_id: Annotated[str | None, Header(alias=TENANT_ID_HEADER)] = None,
) -> TrustedSecurityContext:
    """Authenticate then resolve current-tenant TrustedSecurityContext.

    Order: (1) parse requested tenant header, (2) authenticate via the explicit
    authenticator, (3) resolve with trusted identity + requested tenant.
    Client tenant/principal/role headers are not authority.
    """
    requested = parse_requested_tenant_id(x_aieos_tenant_id)
    authenticator: RequestIdentityAuthenticator = (
        request.app.state.request_identity_authenticator
    )
    resolver: SecurityContextResolver = request.app.state.security_resolver
    try:
        identity = authenticator.authenticate(request)
    except UnauthenticatedError:
        raise
    except AuthenticationUnavailableError:
        raise
    except Exception as exc:
        raise AuthenticationUnavailableError("authentication unavailable") from exc
    return resolver.resolve(identity=identity, requested_tenant_id=requested)


def create_content_service(request: Request) -> CreateContentService:
    return request.app.state.create_content_service


def get_content_service(request: Request) -> GetContentService:
    return request.app.state.get_content_service


def list_contents_service(request: Request) -> ListContentsService:
    return request.app.state.list_contents_service


def cursor_codec(request: Request) -> CursorCodec:
    return request.app.state.cursor_codec


def http_append_service(request: Request) -> HttpAppendContentVersionService:
    return request.app.state.http_append_service


def _require_worksheet_hint_append_services(request: Request) -> None:
    if request.app.state.school_context_class_authority is None:
        from aieos.domains.teaching.application.errors import SchoolContextUnavailable

        raise SchoolContextUnavailable(
            "School Context is not composed in this runtime"
        )


def append_worksheet_learner_hints_service(
    request: Request,
) -> AppendWorksheetLearnerHintsContentVersionService:
    _require_worksheet_hint_append_services(request)
    service = request.app.state.append_worksheet_learner_hints_service
    if service is None:
        from aieos.domains.teaching.application.errors import SchoolContextUnavailable

        raise SchoolContextUnavailable(
            "Worksheet learner-hint append is not composed in this runtime"
        )
    return service


def record_worksheet_learner_hint_attestation_service(
    request: Request,
) -> RecordWorksheetLearnerHintAttestationService:
    service = request.app.state.record_worksheet_learner_hint_attestation_service
    if service is None:
        from aieos.domains.content.application.errors import PersistenceOperationFailed

        raise PersistenceOperationFailed(
            "Worksheet hint attestation is not composed in this runtime"
        )
    return service


def get_content_version_service(request: Request) -> GetContentVersionService:
    return request.app.state.get_content_version_service


def review_command_service(request: Request):
    return request.app.state.review_command_service


def publish_content_service(request: Request):
    return request.app.state.publish_content_service


def list_teacher_review_queue_service(request: Request) -> ListTeacherReviewQueueService:
    return request.app.state.list_teacher_review_queue_service


def get_teacher_review_queue_item_service(
    request: Request,
) -> GetTeacherReviewQueueItemService:
    return request.app.state.get_teacher_review_queue_item_service


def list_teacher_library_service(request: Request) -> ListTeacherLibraryService:
    return request.app.state.list_teacher_library_service


def get_teacher_library_item_service(request: Request) -> GetTeacherLibraryItemService:
    return request.app.state.get_teacher_library_item_service


def get_teacher_library_version_service(
    request: Request,
) -> GetTeacherLibraryVersionService:
    return request.app.state.get_teacher_library_version_service


def _require_assignment_bound_services(request: Request) -> None:
    if request.app.state.assignment_bound is None:
        from aieos.domains.teaching.application.errors import SchoolContextUnavailable

        raise SchoolContextUnavailable(
            "Assigned review is not composed in this runtime"
        )


def get_assigned_review_service(request: Request) -> GetAssignedReviewService:
    _require_assignment_bound_services(request)
    return request.app.state.get_assigned_review_service


def http_issue_assigned_review_service(
    request: Request,
) -> HttpIssueAssignedReviewService:
    _require_assignment_bound_services(request)
    service = request.app.state.http_issue_assigned_review_service
    if service is None:
        from aieos.domains.teaching.application.errors import SchoolContextUnavailable

        raise SchoolContextUnavailable(
            "Assigned review issue is not composed in this runtime"
        )
    return service


def http_revoke_assigned_review_service(
    request: Request,
) -> HttpRevokeAssignedReviewService:
    _require_assignment_bound_services(request)
    service = request.app.state.http_revoke_assigned_review_service
    if service is None:
        from aieos.domains.teaching.application.errors import SchoolContextUnavailable

        raise SchoolContextUnavailable(
            "Assigned review revoke is not composed in this runtime"
        )
    return service
