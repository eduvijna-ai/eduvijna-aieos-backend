"""Shared PG18 fixtures for CI03-G3 HTTP tests."""

from __future__ import annotations

import uuid
from uuid import UUID

import pytest
from sqlalchemy.engine import Engine

from aieos.development.coherent_school_context import (
    CLASS_REF_5A,
    development_coherent_school_context_provider,
)
from tests.domains.content.api.helpers_ci03_g3 import (
    build_ci03_g3_http_app,
    rsa_material,
    seed_g3_principals,
)
from tests.domains.content.application.helpers_ci03_g2_i01 import (
    seed_worksheet_in_review_governed,
)
from aieos.domains.content.domain.identities import ContentId, ContentVersionId
from tests.domains.education.test_aieos_v1_hint_t1_persistence import FIXED_NOW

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
) -> tuple[ContentId, ContentVersionId]:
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
    g3_worksheet_in_review: tuple[ContentId, ContentVersionId],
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