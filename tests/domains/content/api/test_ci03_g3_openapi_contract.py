"""CI03-G3 assigned-review OpenAPI contract and semantic diff vs pre-G3 base."""

from __future__ import annotations

import json
import subprocess
from datetime import timedelta
from uuid import uuid4

from aieos.domains.content.application.catalog import StaticContentTypeCatalog
from aieos.domains.content.domain.schema import ContentSchemaRegistry
from aieos.platform.api.openapi import build_openapi, canonical_openapi_json
from aieos.platform.api.app import create_app
from tests.dbutil import REPO_ROOT
from tests.fakes import (
    AllowAssetCurrentGovernance,
    AllowAssetReferenceValidation,
    AllowClassroomAssessmentAuthorization,
    AllowPublicationAuthorization,
    AllowPublicationGovernance,
    AllowReviewAuthorization,
    AllowReviewCommentPolicy,
    FixedPrincipalAuthenticator,
    StubSecurityContextResolver,
)
from tools.release.common import EXPECTED_OPENAPI_SHA256, sha256_file

SNAPSHOT = REPO_ROOT / "contracts" / "openapi" / "aieos-v1.json"
PRE_G3_BASE_SHA = "fbd6e48f359c9eef76e052ab9b0ef09236a5f7aa"

_ASSIGNED_REVIEW_OPERATION_IDS = {
    "teacher_os_assigned_review_get",
    "teacher_os_assigned_review_issue",
    "teacher_os_assigned_review_revoke",
}

_ASSIGNED_REVIEW_PATHS = {
    "/api/v1/teacher-os/assigned-reviews/{content_id}/versions/{version_id}": {
        "get": "teacher_os_assigned_review_get",
    },
    "/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/issue-assigned-review": {
        "post": "teacher_os_assigned_review_issue",
    },
    "/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/revoke-assigned-review": {
        "post": "teacher_os_assigned_review_revoke",
    },
}


class _UnusedUowFactory:
    def __call__(self, execution_tenant_id):
        raise AssertionError("OpenAPI export must not touch persistence")


def _export_schema() -> dict:
    app = create_app(
        uow_factory=_UnusedUowFactory(),
        teaching_uow_factory=_UnusedUowFactory(),
        assessment_uow_factory=_UnusedUowFactory(),
        assessment_authorization=AllowClassroomAssessmentAuthorization(),
        request_identity_authenticator=FixedPrincipalAuthenticator(uuid4()),
        security_resolver=StubSecurityContextResolver(uuid4(), uuid4()),
        content_types=StaticContentTypeCatalog({"test.generic"}),
        cursor_signing_key=b"ci03-g3-openapi-export-key",
        schema_registry=ContentSchemaRegistry(),
        idempotency_retention=timedelta(hours=24),
        review_authorization=AllowReviewAuthorization(),
        review_comment_policy=AllowReviewCommentPolicy(),
        publication_authorization=AllowPublicationAuthorization(),
        publication_governance=AllowPublicationGovernance(),
        asset_reference_validation=AllowAssetReferenceValidation(),
        asset_current_governance=AllowAssetCurrentGovernance(),
    )
    return build_openapi(app)


def _header_names(operation: dict) -> set[str]:
    return {
        p["name"]
        for p in operation.get("parameters", [])
        if isinstance(p, dict) and p.get("in") == "header"
    }


def _response_has_cache_control(operation: dict, status: str) -> bool:
    response = operation.get("responses", {}).get(status, {})
    headers = response.get("headers", {}) if isinstance(response, dict) else {}
    return "Cache-Control" in headers


def test_ci03_g3_assigned_review_openapi_headers_and_snapshot() -> None:
    schema = _export_schema()
    paths = schema["paths"]
    for path, methods in _ASSIGNED_REVIEW_PATHS.items():
        assert path in paths
        for method, operation_id in methods.items():
            operation = paths[path][method]
            assert operation["operationId"] == operation_id
            headers = _header_names(operation)
            if method == "get":
                assert "If-Match" not in headers
                assert "Idempotency-Key" not in headers
                success = operation["responses"]["200"]
                assert "ETag" in success.get("headers", {})
            else:
                idempotency = next(
                    p
                    for p in operation.get("parameters", [])
                    if isinstance(p, dict)
                    and p.get("name") == "Idempotency-Key"
                )
                assert idempotency["required"] is True
                assert "If-Match" not in headers
                statuses = set(operation["responses"])
                assert "412" not in statuses
                assert "428" not in statuses
            for status in operation["responses"]:
                assert _response_has_cache_control(operation, str(status))

    dumped = canonical_openapi_json(schema)
    assert SNAPSHOT.read_text(encoding="utf-8") == dumped
    assert sha256_file(SNAPSHOT) == EXPECTED_OPENAPI_SHA256


def test_ci03_g3_openapi_semantic_diff_only_adds_assigned_review_ops() -> None:
    base_raw = subprocess.check_output(
        ["git", "show", f"{PRE_G3_BASE_SHA}:contracts/openapi/aieos-v1.json"],
        cwd=REPO_ROOT,
        text=True,
    )
    base = json.loads(base_raw)
    current = _export_schema()

    base_ops = {
        operation["operationId"]
        for path_item in base.get("paths", {}).values()
        if isinstance(path_item, dict)
        for operation in path_item.values()
        if isinstance(operation, dict) and "operationId" in operation
    }
    current_ops = {
        operation["operationId"]
        for path_item in current.get("paths", {}).values()
        if isinstance(path_item, dict)
        for operation in path_item.values()
        if isinstance(operation, dict) and "operationId" in operation
    }
    added_ops = current_ops - base_ops
    removed_ops = base_ops - current_ops
    assert removed_ops == set()
    assert added_ops == _ASSIGNED_REVIEW_OPERATION_IDS

    base_paths = set(base.get("paths", {}))
    current_paths = set(current.get("paths", {}))
    assert current_paths - base_paths == set(_ASSIGNED_REVIEW_PATHS)