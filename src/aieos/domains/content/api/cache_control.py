"""HTTP cache policy for assigned-review reads and mutations (ADR-AIEOS-064 O64-07)."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

_ASSIGNED_REVIEW_PATH_MARKERS = (
    "/teacher-os/assigned-reviews/",
    "/actions/issue-assigned-review",
    "/actions/revoke-assigned-review",
)
_NO_STORE = "no-store"


class AssignedReviewCacheControlMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        path = request.url.path
        if any(marker in path for marker in _ASSIGNED_REVIEW_PATH_MARKERS):
            response.headers["Cache-Control"] = _NO_STORE
        return response