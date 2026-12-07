"""CI03-G3 PG18 HTTP harness: real JWT + kernel + assignment-bound composition."""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from aieos.development.coherent_school_context import (
    CLASS_REF_5A,
    DevelopmentCoherentSchoolContextProvider,
    development_coherent_school_context_provider,
)
from aieos.domains.assessment.infrastructure.persistence.uow import (
    SqlAlchemyAssessmentUnitOfWorkFactory,
)
from aieos.domains.content.application.catalog import StaticContentTypeCatalog
from aieos.domains.content.application.ports import (
    CONTENT_PUBLISH,
    CONTENT_REVIEW_ASSIGN,
    CONTENT_REVIEW_DECIDE,
    CONTENT_REVIEW_SUBMIT,
    CONTENT_VERSION_CREATE,
)
from aieos.domains.content.infrastructure.persistence.uow import (
    SqlAlchemyContentUnitOfWorkFactory,
)
from aieos.domains.education.schema import (
    WORKSHEET_CONTENT_TYPE,
    build_preparation_content_schema_registry,
)
from aieos.domains.teaching.application.school_context import SchoolContextClassAuthorityService
from aieos.domains.teaching.infrastructure.persistence.uow import (
    SqlAlchemyTeachingUnitOfWorkFactory,
)
from aieos.platform.api.app import create_app
from aieos.platform.runtime.activation import (
    MutationActivationDecision,
    MutationActivationStatus,
    install_mutation_activation_interlock,
)
from aieos.platform.security.authorization import (
    AIEOS_CONTENT_CAPABILITIES,
    AuthorizationKernel,
    CurrentPrincipalClassificationAuthority,
    KernelAIGenerationAuthorization,
    KernelCurrentTenantAccessAuthority,
    KernelPublicationAuthorization,
    KernelReviewAuthorization,
)
from aieos.platform.security.authorization.decisions import PrincipalKind
from tests.domains.assessment.helpers_dev08_i02 import MutableSchoolContextClassReader
from tests.domains.content.api.helpers_ci03_g1_i01 import (
    AUDIENCE,
    CURSOR_KEY,
    ISSUER,
    JWKS_URI,
    KID,
    _EnabledMutationGate,
    _StaticJwkClient,
    auth_headers,
    mint_token,
    rsa_material,
)
from tests.domains.content.application.helpers_ci03_g2_i01 import assignment_bound_deps
from tests.fakes import (
    AllowAssetCurrentGovernance,
    AllowAssetReferenceValidation,
    AllowClassroomAssessmentAuthorization,
    AllowPublicationGovernance,
    AllowReviewCommentPolicy,
    IDEMPOTENCY_RETENTION,
)
from tests.platform.security.authorization.helpers import seed_active_authority
from aieos.platform.security.auth_config import AuthRuntimeConfig
from aieos.platform.security.authority import CurrentAuthoritySecurityContextResolver
from aieos.platform.security.jwt_bearer import JwtBearerRequestIdentityAuthenticator


def seed_g3_principals(
    bootstrap_engine: Engine,
    *,
    tenant_id: UUID,
    owner_id: UUID,
    reviewer_id: UUID,
    publisher_id: UUID | None = None,
) -> None:
    seed_active_authority(
        bootstrap_engine,
        tenant_id=tenant_id,
        principal_id=owner_id,
        principal_kind=PrincipalKind.HUMAN,
        capabilities=(
            CONTENT_VERSION_CREATE,
            CONTENT_REVIEW_SUBMIT,
            CONTENT_REVIEW_ASSIGN,
        ),
    )
    seed_active_authority(
        bootstrap_engine,
        tenant_id=tenant_id,
        principal_id=reviewer_id,
        principal_kind=PrincipalKind.HUMAN,
        capabilities=(CONTENT_REVIEW_DECIDE,),
    )
    if publisher_id is not None:
        seed_active_authority(
            bootstrap_engine,
            tenant_id=tenant_id,
            principal_id=publisher_id,
            principal_kind=PrincipalKind.HUMAN,
            capabilities=(CONTENT_PUBLISH,),
        )


def build_ci03_g3_http_app(
    runtime_engine: Engine,
    *,
    tenant_id: UUID,
    owner_id: UUID,
    public_jwk: dict[str, Any],
    school_context_provider: DevelopmentCoherentSchoolContextProvider | None = None,
    school_context_class_reader: MutableSchoolContextClassReader | None = None,
    clock=None,
    compose_assignment_bound: bool = True,
    assignment_bound: Any | None = None,
    uow_factory: SqlAlchemyContentUnitOfWorkFactory | None = None,
) -> FastAPI:
    kernel = AuthorizationKernel(runtime_engine, known_capabilities=AIEOS_CONTENT_CAPABILITIES)
    authority = KernelCurrentTenantAccessAuthority(kernel)
    authenticator = JwtBearerRequestIdentityAuthenticator(
        AuthRuntimeConfig(issuer=ISSUER, audience=AUDIENCE, jwks_uri=JWKS_URI),
        jwk_client=_StaticJwkClient(public_jwk),
    )
    if school_context_provider is None:
        provider = development_coherent_school_context_provider(tenant_id=tenant_id)
        provider.set_teacher_class_authority(owner_id, (CLASS_REF_5A,))
        teacher_class_refs = (CLASS_REF_5A,)
    else:
        provider = school_context_provider
        teacher_class_refs = tuple(
            item.class_ref
            for item in provider.list_assignable_classes(tenant_id, owner_id)
        )
    class_authority = SchoolContextClassAuthorityService(provider)
    reader = school_context_class_reader or MutableSchoolContextClassReader(
        tenant_id=tenant_id,
        teacher_principal_id=owner_id,
        class_refs=teacher_class_refs,
    )
    if compose_assignment_bound:
        bound = assignment_bound or assignment_bound_deps(
            runtime_engine,
            tenant_id,
            clock=clock,
            school_context_provider=provider,
            issuer_class_authority=class_authority,
        )
    else:
        bound = None
    content_uow_factory = uow_factory or SqlAlchemyContentUnitOfWorkFactory(
        runtime_engine
    )
    app = create_app(
        uow_factory=content_uow_factory,
        teaching_uow_factory=SqlAlchemyTeachingUnitOfWorkFactory(runtime_engine),
        assessment_uow_factory=SqlAlchemyAssessmentUnitOfWorkFactory(runtime_engine),
        assessment_authorization=AllowClassroomAssessmentAuthorization(),
        request_identity_authenticator=authenticator,
        security_resolver=CurrentAuthoritySecurityContextResolver(authority),
        content_types=StaticContentTypeCatalog({WORKSHEET_CONTENT_TYPE}),
        cursor_signing_key=CURSOR_KEY,
        schema_registry=build_preparation_content_schema_registry(),
        idempotency_retention=IDEMPOTENCY_RETENTION,
        review_authorization=KernelReviewAuthorization(kernel),
        review_comment_policy=AllowReviewCommentPolicy(),
        publication_authorization=KernelPublicationAuthorization(kernel),
        publication_governance=AllowPublicationGovernance(),
        asset_reference_validation=AllowAssetReferenceValidation(),
        asset_current_governance=AllowAssetCurrentGovernance(),
        school_context_class_reader=reader,
        principal_classification_authority=CurrentPrincipalClassificationAuthority(
            runtime_engine
        ),
        ai_generation_authorization=KernelAIGenerationAuthorization(kernel),
        assignment_bound=bound,
    )
    install_mutation_activation_interlock(app, _EnabledMutationGate())
    return app


def client_for_principal(
    app: FastAPI,
    private_key: Any,
    *,
    tenant_id: UUID,
    principal_id: UUID,
) -> TestClient:
    token = mint_token(private_key, principal_id=principal_id)
    client = TestClient(app, raise_server_exceptions=False)

    def hdr(extra: dict[str, str] | None = None) -> dict[str, str]:
        base = extra or {}
        if "Idempotency-Key" not in base:
            base["Idempotency-Key"] = f"g3-{uuid.uuid7()}"
        return auth_headers(tenant_id, token, **base)

    client._g3_hdr = hdr  # type: ignore[attr-defined]
    return client


def g3_client_for(bundle: dict, principal_id: UUID) -> TestClient:
    return client_for_principal(
        bundle["app"],
        bundle["private_key"],
        tenant_id=bundle["tenant_id"],
        principal_id=principal_id,
    )


def issue_assigned_review_http(
    owner: TestClient,
    content_id: UUID,
    version_id: UUID,
    reviewer_id: UUID,
) -> str:
    hdr = owner._g3_hdr  # type: ignore[attr-defined]
    response = owner.post(
        f"/api/v1/teacher-os/review-queue/{content_id}/versions/{version_id}/actions/issue-assigned-review",
        json={"reviewer_principal_id": str(reviewer_id)},
        headers=hdr({}),
    )
    assert response.status_code == 200, response.text
    assert response.headers.get("Cache-Control") == "no-store"
    return response.json()["assignment_id"]