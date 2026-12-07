"""FastAPI application factory. No module-level production singleton."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from fastapi import FastAPI
from sqlalchemy.engine import Engine

from aieos.domains.content.api.v1.routes import router as content_v1_router
from aieos.domains.content.application.ai_for_review import (
    CreateAIGeneratedContentForReviewService,
)
from aieos.domains.content.application.ai_preparation_for_review import (
    CreateAIPreparationArtifactsForReviewService,
)
from aieos.domains.content.application.asset_governance import (
    ValidateVersionAssetGovernanceService,
)
from aieos.domains.content.application.create import CreateContentService
from aieos.domains.content.application.assigned_review_commands import (
    HttpIssueAssignedReviewService,
    HttpRevokeAssignedReviewService,
)
from aieos.domains.content.application.assigned_review_read import GetAssignedReviewService
from aieos.domains.content.application.http_append import (
    GetContentVersionService,
    HttpAppendContentVersionService,
)
from aieos.domains.content.application.review_assignment_issue import (
    IssueReviewAssignmentService,
)
from aieos.domains.content.application.review_assignment_revoke import (
    RevokeReviewAssignmentService,
)
from aieos.domains.content.application.ports import (
    AIGenerationAuthorizationPort,
    AssetCurrentGovernancePort,
    AssetReferenceValidationPort,
    ContentTypeCatalog,
    ContentUnitOfWorkFactory,
    PublicationAuthorizationPort,
    PublicationGovernancePort,
    ReviewAuthorizationPort,
    ReviewCommentPolicy,
)
from aieos.domains.content.application.publish import PublishContentService
from aieos.domains.content.application.queries import GetContentService, ListContentsService
from aieos.domains.content.application.review import ReviewCommandService
from aieos.domains.content.application.review_assignment_bound_mutations import (
    AssignmentBoundMutationDependencies,
)
from aieos.domains.content.application.library import (
    GetTeacherLibraryItemService,
    GetTeacherLibraryVersionService,
    ListTeacherLibraryService,
)
from aieos.domains.content.application.review_queue import (
    GetTeacherReviewQueueItemService,
    ListTeacherReviewQueueService,
)
from aieos.domains.content.application.worksheet_hint_append import (
    AppendWorksheetLearnerHintsContentVersionService,
)
from aieos.domains.content.application.worksheet_hint_attestation_record import (
    RecordWorksheetLearnerHintAttestationService,
)
from aieos.domains.content.domain.schema import ContentSchemaRegistry
from aieos.domains.education.application.generate_preparation_kit import (
    GeneratePreparationKitCapability,
)
from aieos.domains.education.application.generate_worksheet import GenerateWorksheetCapability
from aieos.domains.teaching.api.v1.routes import router as teaching_v1_router
from aieos.domains.learning.api.v1.routes import router as learning_v1_router
from aieos.domains.assessment.api.v1.routes import router as assessment_v1_router
from aieos.domains.parent_intelligence.api.v1.routes import (
    router as parent_intelligence_v1_router,
)
from aieos.domains.parent_intelligence.application.errors import (
    ParentIntelligenceCapabilityForbidden,
    ParentIntelligenceReadUnavailable,
    ParentLearnerAccessUnavailable,
)
from aieos.domains.parent_intelligence.application.intelligence import (
    GetParentIntelligenceService,
)
from aieos.domains.parent_intelligence.application.learner_access import (
    CurrentParentLearnerAccessService,
    SchoolContextParentLearnerAccessReader,
    UnconfiguredSchoolContextParentLearnerAccessReader,
)
from aieos.domains.parent_intelligence.application.ports import (
    LearnerPrincipalIntegrityAuthority,
    ParentIntelligenceAuthorization,
    ParentIntelligenceFactsReader,
)
from aieos.domains.school_intelligence.api.v1.routes import (
    router as school_intelligence_v1_router,
)
from aieos.domains.school_intelligence.application.errors import (
    SchoolIntelligenceCapabilityForbidden,
    SchoolIntelligenceReadUnavailable,
)
from aieos.domains.school_intelligence.application.intelligence import (
    GetPrincipalSchoolIntelligenceService,
)
from aieos.domains.school_intelligence.application.ports import (
    SchoolIntelligenceAuthorization,
    SchoolIntelligenceFactsReader,
)
from aieos.domains.school_intelligence.application.school_scope import (
    CurrentPrincipalSchoolScopeService,
    SchoolContextPrincipalScopeReader,
    UnconfiguredSchoolContextPrincipalScopeReader,
)
from aieos.domains.assessment.application.mutations import (
    CorrectClassroomAssessmentService,
    VoidClassroomAssessmentService,
)
from aieos.domains.assessment.application.ports import (
    AssessmentUnitOfWorkFactory,
    ClassroomAssessmentAuthorization,
)
from aieos.domains.assessment.application.queries import (
    GetClassroomAssessmentService,
    ListClassroomAssessmentsService,
)
from aieos.domains.assessment.application.evaluation_ensure import (
    EnsureLearnerAssessmentEvaluationService,
)
from aieos.domains.assessment.application.intelligence import (
    GetAssignmentAssessmentIntelligenceService,
)
from aieos.domains.assessment.application.record import RecordClassroomAssessmentService
from aieos.domains.teaching.application.artifacts import ListTeachingWorkArtifactsService
from aieos.domains.teaching.application.assignment_create import (
    CreateTeachingAssignmentService,
)
from aieos.domains.teaching.application.assignment_mutations import (
    CancelTeachingAssignmentService,
    CloseTeachingAssignmentService,
    UpdateTeachingAssignmentDueService,
)
from aieos.domains.teaching.application.assignment_queries import (
    GetTeachingAssignmentService,
    ListTeachingAssignmentsService,
)
from aieos.domains.teaching.application.create import CreateTeachingWorkService
from aieos.domains.teaching.application.execution_mutations import (
    CancelTeachingExecutionService,
    CompleteTeachingExecutionService,
)
from aieos.domains.teaching.application.execution_observations import (
    CorrectTeachingExecutionObservationService,
    CreateTeachingExecutionObservationService,
)
from aieos.domains.teaching.application.execution_queries import (
    GetTeachingExecutionService,
    ListTeachingExecutionsService,
)
from aieos.domains.teaching.application.execution_start import (
    StartTeachingExecutionService,
)
from aieos.domains.teaching.application.generate import GenerateTeachingWorkService
from aieos.domains.teaching.application.memory_create import CreateTeacherMemoryService
from aieos.domains.teaching.application.memory_queries import GetTeacherMemoryService
from aieos.domains.teaching.application.memory_update import UpdateTeacherMemoryService
from aieos.domains.teaching.application.assistant import TeacherOsAssistantService
from aieos.domains.teaching.application.assistant_context import (
    ComposeTeacherOsAssistantContextService,
)
from aieos.domains.teaching.application.mission import GetTeacherOsTodayMissionService
from aieos.domains.teaching.application.owner_resolution import (
    HumanPrincipalClassificationGate,
)
from aieos.domains.teaching.application.ports import (
    TeachingUnitOfWorkFactory,
    TeachingWorkAuthorization,
)
from aieos.domains.teaching.application.prepare import PrepareTeachingWorkService
from aieos.domains.teaching.application.queries import (
    GetTeachingWorkService,
    ListTeachingWorksService,
)
from aieos.domains.teaching.application.refine import RefineTeachingWorkService
from aieos.domains.teaching.application.remediation_create import (
    CreateRemediationTeachingWorkService,
)
from aieos.domains.teaching.application.review_queue_port import (
    ReviewQueuePendingCountAdapter,
)
from aieos.domains.teaching.application.school_context import (
    ListAssignableSchoolClassesService,
    SchoolContextClassAuthorityService,
    SchoolContextClassReader,
)
from aieos.domains.learning.application.current_assignments import (
    GetCurrentAssignmentService,
    GetStudentHomeService,
    ListCurrentAssignmentsService,
)
from aieos.domains.learning.application.get_attempt import GetAttemptService
from aieos.domains.learning.application.get_learner_hints import GetLearnerHintsService
from aieos.domains.content.api.cache_control import AssignedReviewCacheControlMiddleware
from aieos.domains.learning.api.cache_control import LearnerHintsCacheControlMiddleware
from aieos.domains.learning.application.learner_membership import (
    SchoolContextLearnerMembershipAuthorityService,
    SchoolContextLearnerMembershipReader,
    UnconfiguredSchoolContextLearnerMembershipReader,
)
from aieos.domains.learning.application.ports import (
    StudentLearningCommandUnitOfWorkFactory,
)
from aieos.domains.learning.application.save_responses import SaveResponsesService
from aieos.domains.learning.application.start_attempt import StartAttemptService
from aieos.domains.learning.application.submit_attempt import SubmitAttemptService
from aieos.domains.teaching.application.teach_composition import (
    GetTeacherOsTeachContextService,
)
from aieos.platform.ai.api.v1.routes import router as platform_ai_v1_router
from aieos.platform.ai.application.ports import AIUnitOfWorkFactory
from aieos.platform.ai.clock import UtcNow
from aieos.platform.ai.composition import (
    ProviderRuntimeProjection,
    build_provider_runtime_projection,
)
from aieos.platform.ai.config import DEFAULT_AI_MODEL, DEFAULT_AI_PROVIDER
from aieos.platform.ai.gateway import StructuredModelGateway
from aieos.platform.api.context import RequestContextMiddleware
from aieos.platform.api.openapi import build_openapi
from aieos.platform.api.pagination import CursorCodec
from aieos.platform.api.problems import install_exception_handlers
from aieos.platform.security.authenticator import RequestIdentityAuthenticator
from aieos.platform.security.authorization import (
    CurrentPrincipalClassificationAuthority,
)
from aieos.platform.security.context import (
    AuthorizationUnavailableError,
    SecurityContextResolver,
)


class _MissingSchoolIntelligenceAuthorization:
    """Fail-closed capability adapter when School Intelligence auth is omitted."""

    def authorize(self, *, tenant_id, principal_id, capability) -> None:
        del tenant_id, principal_id, capability
        raise SchoolIntelligenceCapabilityForbidden(
            "school intelligence capability denied"
        )


class _UnavailableSchoolIntelligenceFactsReader:
    """Fail-closed facts adapter when no read adapter is composed."""

    def read_authorized_class_facts(self, **kwargs):
        del kwargs
        raise SchoolIntelligenceReadUnavailable(
            "School Intelligence source is temporarily unavailable"
        )


class _MissingParentIntelligenceAuthorization:
    """Fail-closed capability adapter when Parent Intelligence auth is omitted."""

    def authorize(self, *, tenant_id, principal_id, capability) -> None:
        del tenant_id, principal_id, capability
        raise ParentIntelligenceCapabilityForbidden(
            "parent intelligence capability denied"
        )


class _UnavailableParentLearnerIntegrity:
    """Fail-closed learner-subject integrity when no SoR adapter is composed."""

    def validate_learner_subject(self, *, tenant_id, learner_principal_id) -> None:
        del tenant_id, learner_principal_id
        raise ParentLearnerAccessUnavailable(
            "Parent Learner Access is temporarily unavailable"
        )


class _UnavailableParentIntelligenceFactsReader:
    """Fail-closed facts adapter when no Parent read adapter is composed."""

    def read_authorized_learner_facts(self, **kwargs):
        del kwargs
        raise ParentIntelligenceReadUnavailable(
            "Parent Intelligence source is temporarily unavailable"
        )


class _UnavailablePrincipalClassificationAuthority:
    """Fail-closed gate when no SoR engine is composed (OpenAPI/test shells)."""

    def require_current_human_principal(self, principal_id: UUID) -> object:
        del principal_id
        raise AuthorizationUnavailableError("authorization unavailable")

    def require_current_workload_principal(self, principal_id: UUID) -> object:
        del principal_id
        raise AuthorizationUnavailableError("authorization unavailable")

    def resolve_current_principal_kind(self, principal_id: UUID) -> object:
        del principal_id
        raise AuthorizationUnavailableError("authorization unavailable")

_APP_DESCRIPTION = (
    "AIEOS HTTP foundation (GCI-I12, TOS-DEV02, TOS-DEV03, TOS-DEV04, TOS-DEV06-I01). "
    "Content create, version append, review, publish, Teacher OS Review Queue "
    "reads, Teaching Work preparation, Today's Mission projection, School Context "
    "ClassRef reads, AI worksheet generation, and preparation-kit prepare are "
    "development/test foundations only and MUST NOT be authorized for production "
    "until required security-audit intent persistence is integrated alongside the "
    "transactional outbox."
)


def create_app(
    *,
    uow_factory: ContentUnitOfWorkFactory,
    teaching_uow_factory: TeachingUnitOfWorkFactory,
    assessment_uow_factory: AssessmentUnitOfWorkFactory,
    assessment_authorization: ClassroomAssessmentAuthorization,
    request_identity_authenticator: RequestIdentityAuthenticator,
    security_resolver: SecurityContextResolver,
    content_types: ContentTypeCatalog,
    cursor_signing_key: bytes,
    schema_registry: ContentSchemaRegistry,
    idempotency_retention: timedelta,
    review_authorization: ReviewAuthorizationPort,
    review_comment_policy: ReviewCommentPolicy,
    publication_authorization: PublicationAuthorizationPort,
    publication_governance: PublicationGovernancePort,
    asset_reference_validation: AssetReferenceValidationPort,
    asset_current_governance: AssetCurrentGovernancePort,
    ai_uow_factory: AIUnitOfWorkFactory | None = None,
    model_gateway: StructuredModelGateway | None = None,
    ai_generation_authorization: AIGenerationAuthorizationPort | None = None,
    ai_provider_id: str = DEFAULT_AI_PROVIDER,
    ai_model_id: str = DEFAULT_AI_MODEL,
    provider_runtime: ProviderRuntimeProjection | None = None,
    generation_lease_seconds: int = 120,
    generation_clock: UtcNow | None = None,
    school_context_class_reader: SchoolContextClassReader | None = None,
    teaching_authorization: TeachingWorkAuthorization | None = None,
    principal_classification_authority: (
        HumanPrincipalClassificationGate | None
    ) = None,
    learner_membership_reader: SchoolContextLearnerMembershipReader | None = None,
    student_learning_uow_factory: StudentLearningCommandUnitOfWorkFactory | None = None,
    school_intelligence_authorization: (
        SchoolIntelligenceAuthorization | None
    ) = None,
    school_context_principal_scope_reader: (
        SchoolContextPrincipalScopeReader | None
    ) = None,
    school_intelligence_facts_reader: SchoolIntelligenceFactsReader | None = None,
    parent_learner_access_service: CurrentParentLearnerAccessService | None = None,
    parent_intelligence_authorization: (
        ParentIntelligenceAuthorization | None
    ) = None,
    school_context_parent_learner_access_reader: (
        SchoolContextParentLearnerAccessReader | None
    ) = None,
    parent_learner_integrity_authority: (
        LearnerPrincipalIntegrityAuthority | None
    ) = None,
    parent_intelligence_facts_reader: ParentIntelligenceFactsReader | None = None,
    assignment_bound: AssignmentBoundMutationDependencies | None = None,
) -> FastAPI:
    codec = CursorCodec(cursor_signing_key)
    app = FastAPI(
        title="AIEOS HTTP API",
        version="0.1.0",
        description=_APP_DESCRIPTION,
        docs_url="/docs",
        redoc_url=None,
    )
    install_exception_handlers(app)
    app.add_middleware(LearnerHintsCacheControlMiddleware)
    app.add_middleware(AssignedReviewCacheControlMiddleware)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(content_v1_router)
    app.include_router(teaching_v1_router)
    app.include_router(learning_v1_router)
    app.include_router(assessment_v1_router)
    app.include_router(school_intelligence_v1_router)
    app.include_router(parent_intelligence_v1_router)
    app.include_router(platform_ai_v1_router)
    app.state.request_identity_authenticator = request_identity_authenticator
    app.state.security_resolver = security_resolver
    app.state.provider_runtime = provider_runtime or build_provider_runtime_projection(
        provider_id=ai_provider_id,
        model_id=ai_model_id,
        gateway_composed=model_gateway is not None,
    )
    app.state.cursor_codec = codec
    classification = principal_classification_authority
    if classification is None:
        engine = getattr(teaching_uow_factory, "_engine", None)
        if isinstance(engine, Engine):
            classification = CurrentPrincipalClassificationAuthority(engine)
        else:
            # Composition shells without a SoR engine (OpenAPI export / non-DB
            # HTTP harnesses) still construct Memory services; any Memory call
            # fails closed until a real authority is wired.
            classification = _UnavailablePrincipalClassificationAuthority()
    app.state.create_content_service = CreateContentService(
        uow_factory, content_types, idempotency_retention=idempotency_retention
    )
    app.state.get_content_service = GetContentService(uow_factory)
    app.state.list_contents_service = ListContentsService(uow_factory)
    app.state.http_append_service = HttpAppendContentVersionService(
        uow_factory,
        schema_registry,
        asset_reference_validation,
        idempotency_retention=idempotency_retention,
    )
    app.state.get_content_version_service = GetContentVersionService(
        uow_factory,
        principal_classification=classification,
    )
    app.state.review_command_service = ReviewCommandService(
        uow_factory,
        review_authorization,
        review_comment_policy,
        idempotency_retention=idempotency_retention,
        principal_classification=classification,
        assignment_bound=assignment_bound,
    )
    app.state.publish_content_service = PublishContentService(
        uow_factory,
        publication_authorization,
        publication_governance,
        asset_current_governance,
        schema_registry,
        idempotency_retention=idempotency_retention,
        principal_classification=classification,
    )
    app.state.validate_version_asset_governance_service = (
        ValidateVersionAssetGovernanceService(uow_factory, asset_current_governance)
    )
    list_teacher_review_queue_service = ListTeacherReviewQueueService(uow_factory)
    app.state.list_teacher_review_queue_service = list_teacher_review_queue_service
    app.state.get_teacher_review_queue_item_service = GetTeacherReviewQueueItemService(
        uow_factory
    )
    app.state.list_teacher_library_service = ListTeacherLibraryService(uow_factory)
    app.state.get_teacher_library_item_service = GetTeacherLibraryItemService(
        uow_factory
    )
    app.state.get_teacher_library_version_service = GetTeacherLibraryVersionService(
        uow_factory
    )
    app.state.create_teaching_work_service = CreateTeachingWorkService(
        teaching_uow_factory, idempotency_retention=idempotency_retention
    )
    app.state.refine_teaching_work_service = RefineTeachingWorkService(
        teaching_uow_factory, idempotency_retention=idempotency_retention
    )
    app.state.get_teaching_work_service = GetTeachingWorkService(teaching_uow_factory)
    app.state.list_teaching_works_service = ListTeachingWorksService(
        teaching_uow_factory
    )
    app.state.create_teacher_memory_service = CreateTeacherMemoryService(
        teaching_uow_factory,
        idempotency_retention=idempotency_retention,
        principal_classification=classification,
    )
    app.state.update_teacher_memory_service = UpdateTeacherMemoryService(
        teaching_uow_factory,
        idempotency_retention=idempotency_retention,
        principal_classification=classification,
    )
    app.state.get_teacher_memory_service = GetTeacherMemoryService(
        teaching_uow_factory,
        principal_classification=classification,
    )
    app.state.teacher_os_today_mission_service = GetTeacherOsTodayMissionService(
        teaching_uow_factory,
        ReviewQueuePendingCountAdapter(list_teacher_review_queue_service),
    )
    if school_context_class_reader is not None:
        class_authority = SchoolContextClassAuthorityService(
            school_context_class_reader
        )
        app.state.list_assignable_school_classes_service = (
            ListAssignableSchoolClassesService(school_context_class_reader)
        )
        app.state.school_context_class_authority = class_authority
        app.state.create_remediation_teaching_work_service = (
            None
            if teaching_authorization is None or assessment_authorization is None
            else CreateRemediationTeachingWorkService(
                teaching_uow_factory,
                class_authority,
                teaching_authorization,
                assessment_authorization,
                idempotency_retention=idempotency_retention,
            )
        )
        app.state.create_teaching_assignment_service = CreateTeachingAssignmentService(
            teaching_uow_factory,
            class_authority,
            idempotency_retention=idempotency_retention,
        )
        app.state.update_teaching_assignment_due_service = (
            UpdateTeachingAssignmentDueService(
                teaching_uow_factory,
                idempotency_retention=idempotency_retention,
            )
        )
        app.state.close_teaching_assignment_service = CloseTeachingAssignmentService(
            teaching_uow_factory,
            idempotency_retention=idempotency_retention,
        )
        app.state.cancel_teaching_assignment_service = (
            CancelTeachingAssignmentService(
                teaching_uow_factory,
                idempotency_retention=idempotency_retention,
            )
        )
    else:
        app.state.list_assignable_school_classes_service = None
        app.state.school_context_class_authority = None
        app.state.create_remediation_teaching_work_service = None
        app.state.create_teaching_assignment_service = None
        app.state.update_teaching_assignment_due_service = None
        app.state.close_teaching_assignment_service = None
        app.state.cancel_teaching_assignment_service = None
    class_authority_for_hints = app.state.school_context_class_authority
    if (
        class_authority_for_hints is not None
        and ai_generation_authorization is not None
    ):
        app.state.append_worksheet_learner_hints_service = (
            AppendWorksheetLearnerHintsContentVersionService(
                uow_factory,
                schema_registry,
                asset_reference_validation,
                ai_generation_authorization,
                classification,
                class_authority_for_hints,
                idempotency_retention=idempotency_retention,
            )
        )
    else:
        app.state.append_worksheet_learner_hints_service = None
    app.state.record_worksheet_learner_hint_attestation_service = (
        RecordWorksheetLearnerHintAttestationService(
            uow_factory,
            review_authorization,
            classification,
            idempotency_retention=idempotency_retention,
            assignment_bound=assignment_bound,
        )
    )
    app.state.assignment_bound = assignment_bound
    app.state.get_assigned_review_service = GetAssignedReviewService(
        uow_factory,
        assignment_bound=assignment_bound,
    )
    if assignment_bound is not None:
        issue_core = IssueReviewAssignmentService(
            uow_factory,
            assignment_bound.assign_authorization,
            assignment_bound.review_authorization,
            assignment_bound.principal_classification,
            assignment_bound.issuer_class_authority,
            assignment_bound.reviewer_eligibility,
            assignment_bound.denial_audit,
            idempotency_retention=idempotency_retention,
            clock=assignment_bound.clock,
        )
        revoke_core = RevokeReviewAssignmentService(
            uow_factory,
            assignment_bound.assign_authorization,
            assignment_bound.review_authorization,
            assignment_bound.principal_classification,
            assignment_bound.issuer_class_authority,
            assignment_bound.denial_audit,
            idempotency_retention=idempotency_retention,
            clock=assignment_bound.clock,
        )
        app.state.http_issue_assigned_review_service = HttpIssueAssignedReviewService(
            issue_core,
            uow_factory,
        )
        app.state.http_revoke_assigned_review_service = HttpRevokeAssignedReviewService(
            revoke_core
        )
    else:
        app.state.http_issue_assigned_review_service = None
        app.state.http_revoke_assigned_review_service = None
    app.state.get_teaching_assignment_service = GetTeachingAssignmentService(
        teaching_uow_factory
    )
    app.state.list_teaching_assignment_service = ListTeachingAssignmentsService(
        teaching_uow_factory
    )

    if (
        ai_uow_factory is not None
        and model_gateway is not None
        and ai_generation_authorization is not None
    ):
        create_ai_for_review = CreateAIGeneratedContentForReviewService(
            uow_factory,
            content_types,
            schema_registry,
            asset_reference_validation,
            ai_generation_authorization,
        )
        create_preparation_for_review = CreateAIPreparationArtifactsForReviewService(
            uow_factory,
            content_types,
            schema_registry,
            asset_reference_validation,
            ai_generation_authorization,
        )
        app.state.create_ai_generated_content_for_review_service = create_ai_for_review
        app.state.generate_teaching_work_service = GenerateTeachingWorkService(
            teaching_uow_factory,
            ai_uow_factory,
            uow_factory,
            GenerateWorksheetCapability(model_gateway),
            create_ai_for_review,
            provider_id=ai_provider_id,
            model_id=ai_model_id,
            lease_seconds=generation_lease_seconds,
            clock=generation_clock,
        )
        app.state.prepare_teaching_work_service = PrepareTeachingWorkService(
            teaching_uow_factory,
            ai_uow_factory,
            uow_factory,
            GeneratePreparationKitCapability(model_gateway),
            create_preparation_for_review,
            provider_id=ai_provider_id,
            model_id=ai_model_id,
            lease_seconds=generation_lease_seconds,
            clock=generation_clock,
        )
        app.state.list_teaching_work_artifacts_service = ListTeachingWorkArtifactsService(
            teaching_uow_factory,
            ai_uow_factory,
            uow_factory,
        )
    else:
        app.state.create_ai_generated_content_for_review_service = None
        app.state.generate_teaching_work_service = None
        app.state.prepare_teaching_work_service = None
        app.state.list_teaching_work_artifacts_service = None

    app.state.get_teaching_execution_service = GetTeachingExecutionService(
        teaching_uow_factory
    )
    app.state.list_teaching_executions_service = ListTeachingExecutionsService(
        teaching_uow_factory
    )
    list_artifacts = app.state.list_teaching_work_artifacts_service
    if school_context_class_reader is not None:
        class_authority = app.state.school_context_class_authority
        app.state.start_teaching_execution_service = StartTeachingExecutionService(
            teaching_uow_factory,
            class_authority,
            list_artifacts,
            idempotency_retention=idempotency_retention,
        )
        app.state.complete_teaching_execution_service = (
            CompleteTeachingExecutionService(
                teaching_uow_factory,
                class_authority,
                idempotency_retention=idempotency_retention,
            )
        )
        app.state.cancel_teaching_execution_service = CancelTeachingExecutionService(
            teaching_uow_factory,
            class_authority,
            idempotency_retention=idempotency_retention,
        )
        app.state.create_teaching_execution_observation_service = (
            CreateTeachingExecutionObservationService(
                teaching_uow_factory,
                class_authority,
                idempotency_retention=idempotency_retention,
            )
        )
        app.state.correct_teaching_execution_observation_service = (
            CorrectTeachingExecutionObservationService(
                teaching_uow_factory,
                class_authority,
                idempotency_retention=idempotency_retention,
            )
        )
        if list_artifacts is not None:
            app.state.teacher_os_teach_context_service = (
                GetTeacherOsTeachContextService(
                    teaching_uow_factory,
                    class_authority,
                    list_artifacts,
                )
            )
        else:
            app.state.teacher_os_teach_context_service = None
    else:
        app.state.start_teaching_execution_service = None
        app.state.complete_teaching_execution_service = None
        app.state.cancel_teaching_execution_service = None
        app.state.create_teaching_execution_observation_service = None
        app.state.correct_teaching_execution_observation_service = None
        app.state.teacher_os_teach_context_service = None

    app.state.get_classroom_assessment_service = GetClassroomAssessmentService(
        assessment_uow_factory,
        assessment_authorization,
    )
    app.state.list_classroom_assessments_service = ListClassroomAssessmentsService(
        assessment_uow_factory,
        assessment_authorization,
    )
    if school_context_class_reader is not None:
        class_authority = app.state.school_context_class_authority
        app.state.record_classroom_assessment_service = RecordClassroomAssessmentService(
            assessment_uow_factory,
            class_authority,
            assessment_authorization,
            idempotency_retention=idempotency_retention,
        )
        app.state.correct_classroom_assessment_service = (
            CorrectClassroomAssessmentService(
                assessment_uow_factory,
                class_authority,
                assessment_authorization,
                idempotency_retention=idempotency_retention,
            )
        )
        app.state.void_classroom_assessment_service = VoidClassroomAssessmentService(
            assessment_uow_factory,
            class_authority,
            assessment_authorization,
            idempotency_retention=idempotency_retention,
        )
        app.state.ensure_learner_assessment_evaluation_service = (
            EnsureLearnerAssessmentEvaluationService(
                assessment_uow_factory,
                class_authority,
                assessment_authorization,
                idempotency_retention=idempotency_retention,
            )
        )
        app.state.get_assignment_assessment_intelligence_service = (
            GetAssignmentAssessmentIntelligenceService(
                assessment_uow_factory,
                class_authority,
                assessment_authorization,
                classification,
            )
        )
    else:
        app.state.record_classroom_assessment_service = None
        app.state.correct_classroom_assessment_service = None
        app.state.void_classroom_assessment_service = None
        app.state.ensure_learner_assessment_evaluation_service = None
        app.state.get_assignment_assessment_intelligence_service = None

    app.state.compose_teacher_os_assistant_context_service = (
        ComposeTeacherOsAssistantContextService(
            teaching_uow_factory=teaching_uow_factory,
            principal_classification=classification,
            mission_service=app.state.teacher_os_today_mission_service,
            get_work_service=app.state.get_teaching_work_service,
            get_memory_service=app.state.get_teacher_memory_service,
            list_artifacts_service=app.state.list_teaching_work_artifacts_service,
            list_assessments_service=app.state.list_classroom_assessments_service,
        )
    )
    app.state.teacher_os_assistant_service = TeacherOsAssistantService(
        context_composer=app.state.compose_teacher_os_assistant_context_service,
        model_gateway=model_gateway,
    )

    membership_reader = (
        learner_membership_reader
        if learner_membership_reader is not None
        else UnconfiguredSchoolContextLearnerMembershipReader()
    )
    membership_authority = SchoolContextLearnerMembershipAuthorityService(
        membership_reader
    )
    student_uow_factory = student_learning_uow_factory
    if student_uow_factory is not None:
        app.state.list_current_assignments_service = ListCurrentAssignmentsService(
            student_uow_factory,
            membership_reader,
            classification,
        )
        app.state.get_current_assignment_service = GetCurrentAssignmentService(
            student_uow_factory,
            membership_reader,
            classification,
        )
        app.state.get_student_home_service = GetStudentHomeService(
            app.state.list_current_assignments_service
        )
        app.state.start_attempt_service = StartAttemptService(
            student_uow_factory,
            membership_authority,
            classification,
            idempotency_retention=idempotency_retention,
        )
        app.state.save_responses_service = SaveResponsesService(
            student_uow_factory,
            membership_authority,
            classification,
            idempotency_retention=idempotency_retention,
        )
        app.state.submit_attempt_service = SubmitAttemptService(
            student_uow_factory,
            membership_authority,
            classification,
            idempotency_retention=idempotency_retention,
        )
        app.state.get_attempt_service = GetAttemptService(
            student_uow_factory,
            membership_authority,
            classification,
        )
        app.state.get_learner_hints_service = GetLearnerHintsService(
            student_uow_factory,
            membership_authority,
            classification,
        )
    else:
        app.state.list_current_assignments_service = None
        app.state.get_current_assignment_service = None
        app.state.get_student_home_service = None
        app.state.start_attempt_service = None
        app.state.save_responses_service = None
        app.state.submit_attempt_service = None
        app.state.get_attempt_service = None
        app.state.get_learner_hints_service = None

    app.state.get_principal_school_intelligence_service = (
        GetPrincipalSchoolIntelligenceService(
            school_scope=CurrentPrincipalSchoolScopeService(
                classification=classification,
                authorization=(
                    school_intelligence_authorization
                    or _MissingSchoolIntelligenceAuthorization()
                ),
                reader=(
                    school_context_principal_scope_reader
                    or UnconfiguredSchoolContextPrincipalScopeReader()
                ),
            ),
            facts_reader=(
                school_intelligence_facts_reader
                or _UnavailableSchoolIntelligenceFactsReader()
            ),
        )
    )
    app.state.get_parent_intelligence_service = GetParentIntelligenceService(
        learner_access=(
            parent_learner_access_service
            or CurrentParentLearnerAccessService(
                classification=classification,
                authorization=(
                    parent_intelligence_authorization
                    or _MissingParentIntelligenceAuthorization()
                ),
                reader=(
                    school_context_parent_learner_access_reader
                    or UnconfiguredSchoolContextParentLearnerAccessReader()
                ),
                integrity=(
                    parent_learner_integrity_authority
                    or _UnavailableParentLearnerIntegrity()
                ),
            )
        ),
        facts_reader=(
            parent_intelligence_facts_reader
            or _UnavailableParentIntelligenceFactsReader()
        ),
    )

    def _openapi() -> dict:
        if app.openapi_schema is None:
            app.openapi_schema = build_openapi(app)
        return app.openapi_schema

    app.openapi = _openapi  # type: ignore[method-assign]
    return app
