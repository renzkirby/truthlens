from django.contrib.auth.tokens import default_token_generator
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.utils.encoding import force_bytes, force_str
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core import signing
from django.core.paginator import Paginator, EmptyPage
from django.http import JsonResponse
from django.core.mail import send_mail
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.cache import never_cache
from django.contrib.auth.models import User
from django.contrib.auth import authenticate
from django.utils import timezone
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, F, Max, Prefetch
from rest_framework.decorators import (
    action,
    api_view,
    parser_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework import status, viewsets
from rest_framework.permissions import (
    IsAuthenticated,
    BasePermission,
    SAFE_METHODS,
    AllowAny,
)
from rest_framework.response import Response
from rest_framework.exceptions import (
    NotFound,
    PermissionDenied,
    ValidationError,
)
from rest_framework.pagination import CursorPagination
from rest_framework.parsers import (
    FormParser,
    MultiPartParser,
)
from rest_framework.views import APIView
from datetime import timedelta
from urllib.parse import urlparse
from django.shortcuts import get_object_or_404
from PIL import Image
import json
import logging
import secrets
import base64
import uuid
import io
import PyPDF2
import docx
import os
from .services import (
    detect_ai_image,
    generate_deepfake_explanation,
    process_image,
    upload_image_to_database,
    validate_public_url,
    check_url_threat_reputation,
    inspect_direct_text_claim_fidelity,
)
from .profile_avatar_service import (
    ProfileAvatarStorageError,
    upload_profile_avatar,
)
from .claim_matching import compute_fingerprint, find_matching_claim, get_match_result
from .knowledge_reuse_service import get_published_fact_check_resolution_for_claim
from .verification.runs import (
    InvalidVerificationRunTransition,
    create_verification_run,
    has_current_completed_verification_run,
    request_verification_cancellation,
)
from .tasks import (
    snippet_fact_check_process,
    url_fact_check_process,
    text_fact_check_process,
    dispatch_evidence_url_preview,
)
from .models import (
    Notification,
    Claim,
    ClaimInvestigationClassification,
    ClaimCheckHistory,
    Thread,
    UserProfile,
    EvidenceSubmission,
    ThreadComment,
    ThreadCommentLike,
    CommunityReport,
    CommunityReportOutcome,
    Vote,
    ModerationCase,
    Organization,
    OrganizationInvitation,
    OrganizationMembership,
    AdjudicationDecision,
    OfficialFactCheck,
    FactualCorrectionRequest,
    VerificationAssignment,
    VerificationRun,
)
from .moderation_service import (
    ACTIVE_CASE_STATUSES,
    DuplicateActiveModerationCase,
    ModerationCaseError,
    create_moderation_case,
    ensure_safety_case,
    get_active_safety_case,
)
from .safety_review_service import (
    SafetyCaseConflict,
    SafetyReviewAuthorizationError,
    claim_safety_case,
    get_safety_case_queue,
    get_safety_case_queryset,
    perform_safety_case_action,
    release_safety_case,
    schedule_safety_resolution_notifications,
    schedule_safety_resolution_trust_updates,
)
from .platform_identity_service import (
    can_participate_in_community,
    can_review_platform_safety,
    exclude_platform_staff_identities,
    is_platform_staff_identity,
    platform_staff_identity_q,
)
from .organization_service import (
    CURRENT_WORKSPACE_GUIDE_VERSION,
    PartnerCapability,
    get_workspace_access_context,
    has_capability,
)
from .notification_service import (
    dispatch_after_commit,
    notify_thread_commented,
    notify_user_followed,
)
from .notification_realtime import publish_notification_inbox_changed
from .community_policy import community_policy_payload
from .community_access_permissions import (
    CanContributeToCommunity,
    community_contribution_restriction_payload,
)
from .community_account_enforcement_service import get_community_standing
from .community_moderation_outcome_service import (
    CommunityModerationOutcomeNotFound,
    get_community_moderation_outcome,
)
from .community_safety_reconsideration_service import (
    CommunitySafetyReconsiderationAuthorizationError,
    CommunitySafetyReconsiderationConflict,
    CommunitySafetyReconsiderationNotFound,
    resolve_reconsideration,
    schedule_reconsideration_notifications,
    schedule_reconsideration_trust_updates,
    submit_reconsideration,
)
from .verification_metrics_query_service import (
    VerificationMetricsAuthorizationError,
    VerificationMetricsCompositionError,
    get_organization_verification_metrics,
)
from .verification_metrics_service import VerificationMetricsIntegrityError
from .verification_activity_metrics_service import (
    VerificationActivityMetricsIntegrityError,
)
from .verification_activity_trends_service import VerificationActivityTrendInputError
from .verification_resolution_metrics_service import (
    VerificationResolutionMetricsIntegrityError,
)
from .verification_reviewer_participation_metrics_service import (
    VerificationReviewerParticipationMetricsIntegrityError,
)
from .verification_public_reach_metrics_service import (
    VerificationPublicReachMetricsIntegrityError,
)
from .verification_knowledge_reuse_metrics_service import (
    VerificationKnowledgeReuseMetricsIntegrityError,
)
from .public_reach_serializers import PublicReachRequestSerializer
from .public_reach_service import (
    InvalidPublicReach,
    PublicReachConflict,
    PublicReachTargetNotFound,
    record_public_reach_event,
)
from .public_read_cache import (
    get_public_fact_check_collection_payload,
    get_public_fact_check_detail_payload,
    get_public_partner_directory_payload,
    set_public_fact_check_collection_payload,
    set_public_fact_check_detail_payload,
    set_public_partner_directory_payload,
)
from .organization_public_presence_service import (
    get_public_partner_by_slug,
    get_public_partner_directory,
    get_publication_organization_by_slug,
)
from .organization_follow_service import (
    PublicPartnerFollowRestricted,
    PublicPartnerFollowUnavailable,
    toggle_public_partner_follow,
)
from .organization_public_affiliation_service import (
    prefetch_public_partner_affiliations,
    public_partner_affiliation_prefetch,
)
from .organization_member_identity_service import get_partner_professional_identity
from .public_publication_query_service import (
    PublicPublicationNotFound,
    get_public_partner_fact_check_detail,
    list_public_partner_fact_checks,
)
from .public_publication_serializers import (
    PublicFactCheckDetailSerializer,
    PublicFactCheckPageSerializer,
    PublicFactCheckQuerySerializer,
)
from .organization_public_profile_service import (
    InvalidOrganizationPublicProfileChanges,
    OrganizationPublicProfileAuthorizationError,
    ensure_can_manage_organization_public_profile,
    update_organization_public_profile,
)
from .organization_logo_service import (
    OrganizationLogoStorageError,
    OrganizationLogoValidationError,
    remove_organization_logo,
    upload_organization_logo,
)
from .evidence_review_service import (
    EvidenceReviewAuthorizationError,
    EvidenceReviewConflict,
    EvidenceReviewError,
    accept_prior_evidence_review,
    ensure_can_review_evidence,
    ensure_evidence_case,
    get_evidence_case_queue,
    get_evidence_case_queryset,
    review_evidence_submission,
    review_correction_evidence,
    schedule_evidence_review_trust_updates,
)
from .adjudication_service import (
    AdjudicationAuthorizationError,
    AdjudicationConflict,
    AdjudicationError,
    AdjudicationNotFound,
    get_adjudication_case_detail,
    get_adjudication_case_queue,
    issue_adjudication_decision,
    schedule_adjudication_trust_updates,
)
from .adjudication_provenance import (
    annotate_claim_authoritative_verdict,
    prefetch_claim_adjudication_provenance,
)
from .trust_service import (
    build_vote_reputation_snapshot,
    calculate_trust_components,
    get_reputation_progression,
    recompute_user_trust_score,
)
from .publishing_service import (
    InvalidPublicationTransition,
    PublishingError,
    PublishingAuthorizationError,
    PublishingConflict,
    abandon_fact_check_draft,
    abandon_editorial_revision_draft,
    create_editorial_revision_draft,
    create_fact_check_draft,
    publish_editorial_revision,
    return_editorial_revision_for_rework,
    return_fact_check_for_rework,
    update_fact_check_draft,
    submit_fact_check_for_review,
    publish_fact_check,
    publish_factual_correction,
)
from .factual_correction_service import (
    FactualCorrectionAuthorizationError,
    FactualCorrectionConflict,
    FactualCorrectionError,
    cancel_factual_correction,
    request_factual_correction,
)
from .factual_correction_proposal_service import (
    FactualCorrectionProposalAuthorizationError,
    FactualCorrectionProposalConflict,
    FactualCorrectionProposalError,
    prepare_factual_correction_proposal,
    save_factual_correction_proposal,
)
from .factual_correction_query_service import (
    FactualCorrectionQueryAuthorizationError,
    FactualCorrectionQueryNotFound,
    get_factual_correction_detail,
    list_factual_corrections,
)
from .publication_workflow_query_service import (
    RESOURCE_FACT_CHECK,
    PublicationWorkflowAuthorizationError,
    PublicationWorkflowNotFound,
    get_publication_work_item_detail,
    list_publication_work_items,
)
from .organization_publication_query_service import (
    OrganizationPublicationAuthorizationError,
    OrganizationPublicationNotFound,
    get_organization_publication_detail,
    list_organization_publications,
)
from .accountability_query_service import (
    AccountabilityQueryAuthorizationError,
    AccountabilityQueryInputError,
    list_organization_accountability_events,
    list_platform_accountability_events,
)
from .verification_assignment_service import (
    VerificationAssignmentAuthorizationError,
    VerificationAssignmentConflict,
    VerificationAssignmentError,
    VerificationAssignmentReleaseBlocked,
    claim_verification_assignment,
    ensure_verification_assignment,
    get_available_verification_assignments,
    get_claim_verification_organization,
    get_organization_verification_workload,
    release_verification_assignment,
)
from .verification_intelligence_service import (
    VerificationIntelligenceAuthorizationError,
    VerificationIntelligenceNotFound,
    get_verification_intelligence_context,
)
from .investigation_workspace_service import (
    InvestigationWorkspaceAuthorizationError,
    InvestigationWorkspaceNotFound,
    get_investigation_workspace_context,
)
from .organization_invitation_service import (
    OrganizationInvitationAuthorizationError,
    OrganizationInvitationConflict,
    OrganizationInvitationDeliveryError,
    OrganizationInvitationError,
    OrganizationInvitationNotFound,
    accept_organization_invitation,
    cancel_organization_invitation,
    create_and_send_organization_invitation,
    get_organization_invitation_by_token,
    get_organization_invitations,
    resend_organization_invitation,
)
from .organization_membership_service import (
    InvalidOrganizationMembershipRole,
    OrganizationMembershipAuthorizationError,
    OrganizationMembershipConflict,
    OrganizationMembershipManagementError,
    OrganizationMembershipNotFound,
    change_organization_membership_role,
    remove_organization_membership,
    restore_organization_membership,
    suspend_organization_membership,
)
from .throttles import (
    ClaimPollingRateThrottle,
    FactCheckRateThrottle,
    PasswordResetRateThrottle,
    EmailVerificationRateThrottle,
    PublicPartnerRateThrottle,
    PublicReachRateThrottle,
    TruthLensUserRateThrottle,
    CommunityReportBurstRateThrottle,
    CommunityReportHourlyRateThrottle,
)
from .serializers import (
    RegisterSerializer,
    UserSerializer,
    PublicUserSearchSerializer,
    PublicIdentityProfileSerializer,
    CommunityUserIdentitySerializer,
    CurrentUserSerializer,
    ProfileUpdateSerializer,
    UserProfileSerializer,
    ClaimSerializer,
    CommunityFeedThreadSerializer,
    ThreadSerializer,
    ThreadCommentSerializer,
    EvidenceSubmissionSerializer,
    PublicUserThreadSerializer,
    PublicUserEvidenceSerializer,
    PublicUserCommentSerializer,
    ThreadDetailSerializer,
    VoteSerializer,
    CommunityReportSerializer,
    PlatformStaffThreadSafetyFlagSerializer,
    AdjudicationActionSerializer,
    AdjudicationCaseDetailQuerySerializer,
    AdjudicationCaseDetailSerializer,
    AdjudicationCaseQueueFilterSerializer,
    AdjudicationCaseQueueOrganizationSerializer,
    AdjudicationCaseQueueSerializer,
    AdjudicationOrganizationQuerySerializer,
    ClaimMatchSerializer,
    UserWithTrustBreakdownSerializer,
    ClaimDeepAnalysisSerializer,
    AdjudicationDecisionSerializer,
    FactCheckDraftCreateSerializer,
    FactCheckDraftUpdateSerializer,
    EditorialRevisionDraftCreateSerializer,
    EditorialRevisionPublishSerializer,
    FactCheckRecoverySerializer,
    FactCheckTransitionSerializer,
    PublicationWorkflowDetailQuerySerializer,
    PublicationWorkflowDetailSerializer,
    PublicationWorkflowPageSerializer,
    PublicationWorkflowQueueQuerySerializer,
    OrganizationPublicationDetailQuerySerializer,
    OrganizationPublicationDetailSerializer,
    OrganizationPublicationLibraryQuerySerializer,
    OrganizationPublicationPageSerializer,
    FactualCorrectionCancelSerializer,
    FactualCorrectionCollectionQuerySerializer,
    FactualCorrectionConcurrencyMutationSerializer,
    FactualCorrectionDetailQuerySerializer,
    FactualCorrectionDetailSerializer,
    FactualCorrectionEvidenceReviewSerializer,
    FactualCorrectionPageSerializer,
    FactualCorrectionProposalSaveSerializer,
    FactualCorrectionRequestMutationSerializer,
    VerificationAssignmentClaimSerializer,
    VerificationIntakeAssignmentSerializer,
    VerificationAssignmentSerializer,
    VerificationWorkloadAssignmentSerializer,
    OrganizationMembershipAdminSerializer,
    OrganizationInvitationAdminSerializer,
    OrganizationInvitationCreateSerializer,
    OrganizationInvitationPublicSerializer,
    OrganizationMembershipRoleUpdateSerializer,
    OrganizationLogoUploadSerializer,
    PublicPartnerDetailSerializer,
    PublicPartnerDirectoryQuerySerializer,
    PublicPartnerSummarySerializer,
    OrganizationPublicProfileAdminSerializer,
    OrganizationPublicProfileUpdateSerializer,
    CommunitySafetyReconsiderationRequestSerializer,
    SafetyCaseActionSerializer,
    SafetyCaseDetailSerializer,
    SafetyCaseQueueFilterSerializer,
    SafetyCaseSummarySerializer,
    SafetyReconsiderationResolveSerializer,
    EvidenceCaseActionSerializer,
    EvidenceCaseDetailSerializer,
    EvidenceCaseOrganizationQuerySerializer,
    EvidenceCaseQueueFilterSerializer,
    EvidenceCaseSummarySerializer,
    EvidenceReviewOrganizationSerializer,
    AccountabilityPageSerializer,
    OrganizationAccountabilityQuerySerializer,
    OrganizationVerificationMetricsQuerySerializer,
    PlatformAccountabilityQuerySerializer,
)
from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
from allauth.socialaccount.providers.oauth2.client import OAuth2Client
from dj_rest_auth.registration.views import SocialLoginView
from .email_verification import send_email_verification
from .auth_tokens import issue_refresh_token

logger = logging.getLogger(__name__)


# GoogleLogin
class GoogleLogin(SocialLoginView):
    adapter_class = GoogleOAuth2Adapter
    client_class = OAuth2Client
    callback_url = settings.FRONTEND_URL  # TODO: update to production URL in env vars


# ── Pagination Configuration ──
class NotificationCursorPagination(CursorPagination):
    page_size = 20
    ordering = ("-created_at", "-id")
    template = None


class NotificationListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .serializers import NotificationSerializer
        inbox_filter = request.query_params.get("filter", "all")
        if inbox_filter not in ("all", "unread"):
            raise ValidationError({"filter": "Use all or unread."})
        page_size = request.query_params.get("page_size")
        if page_size is not None:
            try:
                page_size = int(page_size)
            except (TypeError, ValueError):
                raise ValidationError({"page_size": "Use an integer from 1 to 20."})
            if not 1 <= page_size <= 20:
                raise ValidationError({"page_size": "Use an integer from 1 to 20."})
        rows = Notification.objects.filter(recipient=request.user).select_related(
            "actor", "actor__profile", "organization"
        )
        if inbox_filter == "unread":
            rows = rows.filter(read_at__isnull=True)
        paginator = NotificationCursorPagination()
        if page_size is not None:
            paginator.page_size = page_size
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response(NotificationSerializer(page, many=True).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def notification_unread_count(request):
    return Response({"unread_count": Notification.objects.filter(recipient=request.user, read_at__isnull=True).count()})


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def notification_mark_read(request, notification_id):
    from .serializers import NotificationSerializer
    rows = Notification.objects.filter(recipient=request.user, pk=notification_id)
    notification = get_object_or_404(rows)
    updated_count = rows.filter(read_at__isnull=True).update(read_at=timezone.now())
    if updated_count:
        transaction.on_commit(
            lambda recipient_id=request.user.pk: publish_notification_inbox_changed(
                recipient_id
            )
        )
    notification.refresh_from_db()
    return Response(NotificationSerializer(notification).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def notification_mark_all_read(request):
    count = Notification.objects.filter(recipient=request.user, read_at__isnull=True).update(read_at=timezone.now())
    if count:
        transaction.on_commit(
            lambda recipient_id=request.user.pk: publish_notification_inbox_changed(
                recipient_id
            )
        )
    return Response({"updated_count": count})


class StandardCursorPagination(CursorPagination):
    """
    Cursor-based pagination for efficient infinite scrolling.
    More efficient than offset pagination for large datasets.
    """

    page_size = 20
    ordering = "-created_at"
    cursor_query_param = "cursor"
    template = None  # Disable HTML template

    def get_ordering(self, request, queryset, view):
        sort_order = request.query_params.get("sort", "newest")
        if sort_order == "oldest":
            return ("created_at",)
        return ("-created_at",)


class CanParticipateInCommunity(BasePermission):
    message = (
        "Platform staff identities do not participate in Community posting, "
        "reputation, or social activity."
    )

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return can_participate_in_community(request.user)


class IsThreadOwnerOrReadOnly(BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return obj.author == request.user


class IsEvidenceContributorOrReadOnly(BasePermission):
    def has_permission(self, request, view):
        # Allow authenticated users to create evidence (POST)
        if request.method == "POST":
            return request.user.is_authenticated
        # Allow everyone to read
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return obj.contributor == request.user


class IsCommenterOrReadOnly(BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return obj.commenter == request.user


class IsVoterOrReadOnly(BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return obj.voter == request.user


class CanReviewSafety(BasePermission):
    def has_permission(self, request, view):
        return can_review_platform_safety(request.user)


def _authenticated_user_or_none(request):
    user = getattr(request, "user", None)
    if user and user.is_authenticated:
        return user
    return None


STANDALONE_TEXT_URL_MESSAGE = (
    "URL detected. Please use URL Verification to analyze this webpage."
)


def _is_standalone_http_url(value):
    """Return True only when the complete submitted text is one HTTP(S) URL."""
    if not isinstance(value, str):
        return False

    candidate = value.strip()
    if not candidate or any(character.isspace() for character in candidate):
        return False

    try:
        parsed = urlparse(candidate)
        host = parsed.hostname
    except (TypeError, ValueError):
        return False

    return (parsed.scheme or "").lower() in {"http", "https"} and bool(host)


def _record_authenticated_claim_check(user, claim):
    if not user:
        return

    ClaimCheckHistory.objects.create(user=user, claim=claim)

    profile = getattr(user, "profile", None)
    if profile:
        profile.fact_check_points += 1
        profile.save(update_fields=["fact_check_points"])


def _should_retry_unresolved_cached_claim(matched_claim):
    """Return whether a matched claim needs a fresh automated verification.

    Human/institutional conclusions remain reusable across AI pipeline versions.
    Pending/running work remains a single in-flight verification. Automated
    decisive verdicts are reusable only when the latest completed run was
    produced by the current verification pipeline version.
    """
    # Institutional conclusions are authoritative independently of automated
    # pipeline versioning and may legitimately exist without a VerificationRun.
    result = get_match_result(matched_claim)
    if result.get("resolution_source") in {
        "OFFICIAL_FACT_CHECK", "ADJUDICATION",
    } and result.get("verdict"):
        return False

    latest_run = matched_claim.verification_runs.only(
        "status",
        "pipeline_version",
    ).first()

    # A claim with no lifecycle record is not proof of healthy in-flight work.
    if latest_run is None:
        return True

    if latest_run.status in {
        VerificationRun.Status.PENDING,
        VerificationRun.Status.RUNNING,
    }:
        return False

    if matched_claim.ai_verdict in {"FACT", "FAKE", "MISLEADING", "SATIRE"}:
        return not has_current_completed_verification_run(matched_claim)

    return True


_VERIFICATION_CANCEL_TOKEN_SALT = "truthlens.verification.cancel.v1"
_VERIFICATION_CANCEL_TOKEN_MAX_AGE_SECONDS = 30 * 60
_VERIFICATION_PROGRESS_TOTAL_STEPS = 4
_VERIFICATION_PROGRESS_PRESENTATION = {
    VerificationRun.ProgressStage.QUEUED: {
        "phase": "UNDERSTAND",
        "label": "Starting verification",
        "step": 1,
    },
    VerificationRun.ProgressStage.UNDERSTANDING_CLAIM: {
        "phase": "UNDERSTAND",
        "label": "Understanding the claim",
        "step": 1,
    },
    VerificationRun.ProgressStage.CHECKING_FACT_CHECKS: {
        "phase": "SEARCH",
        "label": "Checking published fact-checks",
        "step": 2,
    },
    VerificationRun.ProgressStage.SEARCHING_SOURCES: {
        "phase": "SEARCH",
        "label": "Searching for reliable sources",
        "step": 2,
    },
    VerificationRun.ProgressStage.REVIEWING_EVIDENCE: {
        "phase": "REVIEW",
        "label": "Reviewing the evidence we found",
        "step": 3,
    },
    VerificationRun.ProgressStage.FINALIZING_RESULT: {
        "phase": "FINALIZE",
        "label": "Preparing the verification result",
        "step": 4,
    },
}


def _verification_progress_payload(run=None):
    if run is not None and run.cancel_requested_at is not None:
        return {
            "phase": "CANCELLING",
            "label": "Stopping verification",
            "step": None,
            "total_steps": _VERIFICATION_PROGRESS_TOTAL_STEPS,
        }

    progress_stage = (
        run.progress_stage
        if run is not None
        else VerificationRun.ProgressStage.QUEUED
    )
    presentation = _VERIFICATION_PROGRESS_PRESENTATION.get(
        progress_stage,
        _VERIFICATION_PROGRESS_PRESENTATION[VerificationRun.ProgressStage.QUEUED],
    )
    return {
        **presentation,
        "total_steps": _VERIFICATION_PROGRESS_TOTAL_STEPS,
    }


def _verification_cancel_token(claim, run):
    return signing.dumps(
        {
            "claim_id": str(claim.pk),
            "run_id": str(run.pk),
        },
        salt=_VERIFICATION_CANCEL_TOKEN_SALT,
        compress=True,
    )


def _prepare_verification_run(claim, triggered_by):
    run = create_verification_run(claim, triggered_by=triggered_by)
    return run, _verification_cancel_token(claim, run)


# Create your views here.
@csrf_exempt
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([FactCheckRateThrottle])
def receive_snippet(request):
    parsed_data = json.loads(request.body)
    base64_string = parsed_data.get("image_data")
    check_deepfake = parsed_data.get("check_deepfake", False)

    if not base64_string:
        return JsonResponse({"error": "No image data provided"}, status=400)

    if "," in base64_string:
        base64_string = base64_string.split(",")[1]

    # Decode the base64 string and save it as an image
    image_hash, _ = process_image(base64_string)

    # ── Claim Deduplication Pre-Check ──
    fingerprint = compute_fingerprint("IMAGE", image_hash)
    authenticated_user = _authenticated_user_or_none(request)

    if fingerprint:
        matched_claim = find_matching_claim(
            fingerprint,
            "IMAGE",
            allowed_claimability_statuses=(
                Claim.ClaimabilityStatus.PENDING,
                Claim.ClaimabilityStatus.CLAIMABLE,
            ),
        )
        if matched_claim and not _should_retry_unresolved_cached_claim(matched_claim):
            _record_authenticated_claim_check(authenticated_user, matched_claim)
            # Reuse a result or an in-progress verification; never replay a
            # failed/no-verdict terminal run as if it were a cache hit.
            match_result = get_match_result(
                matched_claim,
                triggered_by=(authenticated_user),
                record_reuse=True,
            )
            return JsonResponse(
                {
                    "claim_id": str(matched_claim.id),
                    "cached": True,
                    "match": match_result,
                },
                status=200,
            )

    media_url = upload_image_to_database(base64_string)

    claim = Claim.objects.create(
        claim_type=Claim.ClaimType.IMAGE,
        media_hash=image_hash,
        media_url=media_url,
        claim_fingerprint=fingerprint,
        claimability_status=Claim.ClaimabilityStatus.PENDING,
        verified_via=Claim.VerificationSource.PENDING,
    )
    _record_authenticated_claim_check(authenticated_user, claim)
    claim_id = claim.id  # Get the ID of the saved claim
    verification_run, cancel_token = _prepare_verification_run(
        claim,
        authenticated_user,
    )

    snippet_fact_check_process.delay(
        image_hash, str(claim_id), check_deepfake, base64_string,
        triggered_by_id=authenticated_user.pk if authenticated_user else None,
        verification_run_id=str(verification_run.pk),
    )

    return JsonResponse(
        {
            "claim_id": str(claim_id),
            "cached": False,
            "cancel_token": cancel_token,
        },
        status=200,
    )


@csrf_exempt
@api_view(["GET"])
@throttle_classes([ClaimPollingRateThrottle])
def claim_polling_endpoint(request, claim_id):
    if not claim_id:
        return JsonResponse({"error": "Claim ID is required"}, status=400)

    try:
        claim = Claim.objects.get(id=claim_id)
    except Claim.DoesNotExist:
        return JsonResponse(
            {"detail": "Claim not found."},
            status=404,
        )

    ai_verdict = claim.ai_verdict
    if ai_verdict is None:
        published_resolution = get_published_fact_check_resolution_for_claim(claim)
        if published_resolution is None:
            latest_run = claim.verification_runs.only(
                "status",
                "progress_stage",
                "cancel_requested_at",
                "failure_code",
                "abstention_reason",
            ).first()
            if latest_run is not None and latest_run.status == VerificationRun.Status.CANCELLED:
                return JsonResponse(
                    {
                        "id": str(claim_id),
                        "verdict": "PENDING",
                        "ai_verdict": None,
                        "final_verdict": None,
                        "run_status": VerificationRun.Status.CANCELLED,
                        "claimability_status": claim.claimability_status,
                        "detail": "This analysis was cancelled.",
                    },
                    status=200,
                )

            if (
                latest_run is not None
                and latest_run.status in {
                    VerificationRun.Status.PENDING,
                    VerificationRun.Status.RUNNING,
                }
                and latest_run.cancel_requested_at is not None
            ):
                return JsonResponse(
                    {
                        "id": str(claim_id),
                        "verdict": "PENDING",
                        "run_status": latest_run.status,
                        "cancel_requested": True,
                        "progress": _verification_progress_payload(latest_run),
                    },
                    status=200,
                )

            if latest_run is None:
                return JsonResponse(
                    {
                        "id": str(claim_id),
                        "verdict": "PENDING",
                        "run_status": "PENDING",
                        "cancel_requested": False,
                        "progress": _verification_progress_payload(),
                    },
                    status=200,
                )
            if latest_run.status in {
                VerificationRun.Status.PENDING,
                VerificationRun.Status.RUNNING,
            }:
                return JsonResponse(
                    {
                        "id": str(claim_id),
                        "verdict": "PENDING",
                        "run_status": latest_run.status,
                        "cancel_requested": (
                            latest_run.cancel_requested_at is not None
                        ),
                        "progress": _verification_progress_payload(latest_run),
                    },
                    status=200,
                )

            terminal_payload = {
                "id": str(claim_id),
                "verdict": "PENDING",
                "ai_verdict": None,
                "final_verdict": None,
                "run_status": latest_run.status,
                "claimability_status": claim.claimability_status,
            }
            if latest_run.status == VerificationRun.Status.FAILED:
                if latest_run.failure_code == "URL_KNOWN_THREAT":
                    failure_detail = (
                        "This URL was flagged for a known security threat and "
                        "cannot be analyzed."
                    )
                elif latest_run.failure_code == "URL_POLICY_BLOCKED":
                    failure_detail = (
                        "This URL does not meet TruthLens URL safety requirements "
                        "and cannot be analyzed."
                    )
                elif latest_run.failure_code in {
                    "URL_EXTRACTION_EMPTY",
                    "URL_EXTRACTION_FAILED",
                }:
                    failure_detail = (
                        "TruthLens couldn't extract enough article content from this "
                        "URL to verify it."
                    )
                else:
                    failure_detail = (
                        "TruthLens couldn't complete this analysis. Please try again."
                    )
                terminal_payload.update({
                    "failure_code": latest_run.failure_code,
                    "detail": failure_detail,
                })
            elif latest_run.status == VerificationRun.Status.CANCELLED:
                terminal_payload["detail"] = "This analysis was cancelled."
            elif latest_run.status == VerificationRun.Status.ABSTAINED:
                terminal_payload["abstention_reason"] = (
                    latest_run.abstention_reason
                )
                if (
                    latest_run.abstention_reason
                    == VerificationRun.AbstentionReason.OUT_OF_SCOPE
                ):
                    terminal_payload.update({
                        "verdict": "OUT_OF_SCOPE",
                        "summary": (
                            "This input does not contain a sufficiently verifiable "
                            "public factual claim for automated fact-checking."
                        ),
                    })
                elif (
                    latest_run.abstention_reason
                    == VerificationRun.AbstentionReason.INSUFFICIENT_CONTEXT
                ):
                    terminal_payload["detail"] = (
                        "TruthLens needs more context before it can reliably "
                        "identify the factual claim to verify."
                    )
                else:
                    terminal_payload["detail"] = (
                        "Analysis finished without a supported automated conclusion."
                    )
            else:
                terminal_payload["detail"] = (
                    "Analysis finished, but no automated verdict is available."
                )
            return JsonResponse(terminal_payload, status=200)

    if ai_verdict is not None:
        latest_run = claim.verification_runs.only(
            "status",
            "progress_stage",
            "cancel_requested_at",
        ).first()
        if latest_run is not None and latest_run.status == VerificationRun.Status.CANCELLED:
            return JsonResponse(
                {
                    "id": str(claim_id),
                    "verdict": "PENDING",
                    "ai_verdict": None,
                    "final_verdict": None,
                    "run_status": VerificationRun.Status.CANCELLED,
                    "claimability_status": claim.claimability_status,
                    "detail": "This analysis was cancelled.",
                },
                status=200,
            )
        if (
            latest_run is not None
            and latest_run.status in {
                VerificationRun.Status.PENDING,
                VerificationRun.Status.RUNNING,
            }
            and latest_run.cancel_requested_at is not None
        ):
            return JsonResponse(
                {
                    "id": str(claim_id),
                    "verdict": "PENDING",
                    "run_status": latest_run.status,
                    "cancel_requested": True,
                    "progress": _verification_progress_payload(latest_run),
                },
                status=200,
            )

    match_result = get_match_result(claim)
    return JsonResponse(
        {
            "id": str(claim_id),
            "verdict": (match_result["verdict"]),
            "ai_verdict": (match_result["ai_verdict"]),
            "final_verdict": (match_result["final_verdict"]),
            "claimability_status": claim.claimability_status,
            "summary": (match_result["summary"]),
            "confidence_score": (match_result["confidence_score"]),
            "source_type": (match_result["source_type"]),
            "source_url": (match_result["source_url"]),
            "sources": (match_result["sources"]),
            "is_ai_generated": (match_result["is_ai_generated"]),
            "thread_id": (match_result["thread_id"]),
            # Temporary compatibility name.
            "has_community_verdict": (
                match_result["resolution_source"]
                in {
                    "OFFICIAL_FACT_CHECK",
                    "ADJUDICATION",
                }
            ),
            "score_context": (match_result["score_context"]),
            "resolution_source": (match_result["resolution_source"]),
            "adjudication_review": match_result["adjudication_review"],
            "official_fact_check": (match_result["official_fact_check"]),
            "related_fact_checks": match_result["related_fact_checks"],
        },
        status=200,
    )


@csrf_exempt
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([ClaimPollingRateThrottle])
def cancel_claim_verification(request, claim_id):
    cancel_token = request.data.get("cancel_token")
    if not isinstance(cancel_token, str) or not cancel_token.strip():
        return Response(
            {"detail": "A cancellation token is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        payload = signing.loads(
            cancel_token.strip(),
            salt=_VERIFICATION_CANCEL_TOKEN_SALT,
            max_age=_VERIFICATION_CANCEL_TOKEN_MAX_AGE_SECONDS,
        )
    except signing.SignatureExpired:
        return Response(
            {"detail": "This cancellation request has expired."},
            status=status.HTTP_403_FORBIDDEN,
        )
    except signing.BadSignature:
        return Response(
            {"detail": "This cancellation request is not valid."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if (
        not isinstance(payload, dict)
        or payload.get("claim_id") != str(claim_id)
        or not payload.get("run_id")
    ):
        return Response(
            {"detail": "This cancellation request is not valid for this claim."},
            status=status.HTTP_403_FORBIDDEN,
        )

    try:
        run_id = uuid.UUID(str(payload["run_id"]))
    except (TypeError, ValueError, AttributeError):
        return Response(
            {"detail": "This cancellation request is not valid."},
            status=status.HTTP_403_FORBIDDEN,
        )

    run = VerificationRun.objects.filter(
        pk=run_id,
        claim_id=claim_id,
    ).first()
    if run is None:
        return Response(
            {"detail": "Verification run not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    try:
        run = request_verification_cancellation(run)
    except InvalidVerificationRunTransition:
        return Response(
            {
                "detail": "This verification has already finished.",
                "run_status": run.status,
            },
            status=status.HTTP_409_CONFLICT,
        )

    return Response(
        {
            "run_status": run.status,
            "cancel_requested": run.cancel_requested_at is not None,
            "progress": _verification_progress_payload(run),
            "detail": (
                "Verification cancelled."
                if run.status == VerificationRun.Status.CANCELLED
                else "Cancellation requested."
            ),
        },
        status=status.HTTP_200_OK,
    )


@csrf_exempt
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([FactCheckRateThrottle])
def verify_url(request):
    # gets the data from fronted ('yung URL)
    url = request.data.get("url")
    safe_url, url_error = validate_public_url(url)
    if url_error:
        return Response({"detail": url_error}, status=400)

    url_safety = check_url_threat_reputation(safe_url)
    if url_safety.get("status") == "UNSAFE":
        return Response(
            {
                "detail": "This URL was flagged for a known security threat and cannot be analyzed.",
                "url_safety": url_safety,
            },
            status=400,
        )

    # ── Claim Deduplication Pre-Check ──
    fingerprint = compute_fingerprint("URL", safe_url)
    authenticated_user = _authenticated_user_or_none(request)

    if fingerprint:
        matched_claim = find_matching_claim(
            fingerprint,
            "URL",
            allowed_claimability_statuses=(
                Claim.ClaimabilityStatus.PENDING,
                Claim.ClaimabilityStatus.CLAIMABLE,
            ),
        )
        if matched_claim and not _should_retry_unresolved_cached_claim(matched_claim):
            _record_authenticated_claim_check(authenticated_user, matched_claim)
            match_result = get_match_result(
                matched_claim,
                triggered_by=(authenticated_user),
                record_reuse=True,
                query_text=safe_url,
            )
            return JsonResponse(
                {
                    "claim_id": str(matched_claim.id),
                    "url_safety": url_safety,
                    "cached": True,
                    "match": match_result,
                },
                status=200,
            )

    claim = Claim.objects.create(
        claim_type=Claim.ClaimType.URL,
        url_link=safe_url,
        claim_fingerprint=fingerprint,
        claimability_status=Claim.ClaimabilityStatus.PENDING,
        verified_via=Claim.VerificationSource.PENDING,
    )
    _record_authenticated_claim_check(authenticated_user, claim)
    claim_id = claim.id
    verification_run, cancel_token = _prepare_verification_run(
        claim,
        authenticated_user,
    )

    url_fact_check_process.delay(
        safe_url, claim_id,
        triggered_by_id=authenticated_user.pk if authenticated_user else None,
        verification_run_id=str(verification_run.pk),
    )

    return JsonResponse(
        {
            "claim_id": str(claim_id),
            "url_safety": url_safety,
            "cached": False,
            "cancel_token": cancel_token,
        },
        status=200,
    )


def get_tokens_for_user(user):
    refresh = issue_refresh_token(user)

    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }


# User registration
@csrf_exempt
@api_view(["POST"])
@permission_classes([AllowAny])
def register_user(request):
    serializer = RegisterSerializer(data=request.data)

    if not serializer.is_valid():
        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = serializer.save()

    verification_email_sent = False

    try:
        send_email_verification(user)
        verification_email_sent = True
    except Exception as error:
        logger.exception("Failed to send registration verification email.")

    tokens = get_tokens_for_user(user)

    return Response(
        {
            **tokens,
            "verification_email_sent": verification_email_sent,
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_current_user(request):
    serializer = CurrentUserSerializer(request.user)
    return Response(serializer.data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def complete_workspace_guide(request):
    workspace_context = get_workspace_access_context(request.user)
    if not workspace_context["memberships"]:
        return Response(
            {"detail": "An active Partner Organization membership is required."},
            status=status.HTTP_403_FORBIDDEN,
        )

    profile = request.user.profile
    if profile.workspace_guide_version_seen < CURRENT_WORKSPACE_GUIDE_VERSION:
        profile.workspace_guide_version_seen = CURRENT_WORKSPACE_GUIDE_VERSION
        profile.save(update_fields=["workspace_guide_version_seen"])

    return Response(
        {
            "guide_current_version": CURRENT_WORKSPACE_GUIDE_VERSION,
            "guide_version_seen": profile.workspace_guide_version_seen,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_claims(request):
    claims = (
        Claim.objects.filter(check_history__user=request.user)
        .annotate(last_checked_at=Max("check_history__checked_at"))
        .order_by("-last_checked_at", "-last_updated")
    )
    claims = prefetch_claim_adjudication_provenance(
        claims,
        include_legacy_threads=True,
    )
    serializer = ClaimSerializer(claims, many=True)
    return Response(serializer.data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def sync_guest_scan(request):
    """Persist one extension guest scan to the authenticated user's private history."""
    scan = request.data.get("scan")
    if not isinstance(scan, dict):
        return Response({"detail": "scan payload is required."}, status=400)

    raw_claim_id = scan.get("claim_id")
    if not raw_claim_id:
        return Response({"detail": "claim_id is required."}, status=400)

    try:
        claim_uuid = uuid.UUID(str(raw_claim_id))
    except (ValueError, TypeError, AttributeError):
        return Response({"detail": "claim_id must be a valid UUID."}, status=400)

    try:
        claim = Claim.objects.get(id=claim_uuid)
    except Claim.DoesNotExist:
        return Response({"detail": "Claim not found."}, status=404)

    _record_authenticated_claim_check(request.user, claim)
    return Response({"id": str(claim.id), "mode": "linked"}, status=200)


@api_view(["POST"])
def login_user(request):
    username = request.data.get("username")
    password = request.data.get("password")
    remember_me = request.data.get("remember_me") is True

    user = authenticate(request, username=username, password=password)

    if user is None:
        return Response(
            {"detail": "No active account found with the given credentials"},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    refresh = issue_refresh_token(user, remember_me=remember_me)

    return Response(
        {
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        }
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([EmailVerificationRateThrottle])
def send_verification_email(request):
    profile = request.user.profile

    if profile.is_email_verified:
        return Response(
            {"detail": "Your email is already verified."},
            status=status.HTTP_200_OK,
        )

    if not request.user.email:
        return Response(
            {"detail": "No email address is associated " "with this account."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        send_email_verification(request.user)
    except Exception as error:
        logger.exception("Failed to resend verification email.")

        return Response(
            {"detail": "Unable to send the verification " "email right now."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    return Response(
        {"detail": "Verification email sent."},
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def verify_email(request):
    token = request.query_params.get("token")

    if not token:
        return Response(
            {
                "status": "invalid",
                "detail": "Verification token is required.",
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        profile = UserProfile.objects.get(email_verification_token=token)
    except UserProfile.DoesNotExist:
        return Response(
            {
                "status": "invalid",
                "detail": "This verification link is invalid "
                "or has already been used.",
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    if profile.is_email_verified:
        profile.email_verification_token = None
        profile.email_verification_sent_at = None

        profile.save(
            update_fields=[
                "email_verification_token",
                "email_verification_sent_at",
            ]
        )

        return Response(
            {
                "status": "verified",
                "detail": "Your email is already verified.",
            },
            status=status.HTTP_200_OK,
        )

    sent_at = profile.email_verification_sent_at

    if not sent_at:
        return Response(
            {
                "status": "expired",
                "detail": "This verification link has expired.",
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    expires_at = sent_at + timedelta(
        hours=settings.EMAIL_VERIFICATION_TOKEN_LIFETIME_HOURS
    )

    if timezone.now() > expires_at:
        profile.email_verification_token = None
        profile.email_verification_sent_at = None

        profile.save(
            update_fields=[
                "email_verification_token",
                "email_verification_sent_at",
            ]
        )

        return Response(
            {
                "status": "expired",
                "detail": "This verification link has expired.",
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    profile.is_email_verified = True
    profile.email_verification_token = None
    profile.email_verification_sent_at = None

    profile.save(
        update_fields=[
            "is_email_verified",
            "email_verification_token",
            "email_verification_sent_at",
        ]
    )

    return Response(
        {
            "status": "verified",
            "detail": "Email verified successfully.",
        },
        status=status.HTTP_200_OK,
    )


def _get_safety_case_or_404(case_id, *, include_events=False):
    return get_object_or_404(
        get_safety_case_queryset(include_events=include_events),
        pk=case_id,
    )


def _safety_case_conflict_response(error):
    return Response(
        {"detail": str(error)},
        status=status.HTTP_409_CONFLICT,
    )


def _safety_case_detail_response(case_id):
    case = _get_safety_case_or_404(
        case_id,
        include_events=True,
    )
    return Response(
        SafetyCaseDetailSerializer(case).data,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated, CanReviewSafety])
def safety_case_queue(request):
    filters = SafetyCaseQueueFilterSerializer(data=request.query_params)
    filters.is_valid(raise_exception=True)

    try:
        queryset = get_safety_case_queue(
            actor=request.user,
            filters=filters.validated_data,
        )
    except SafetyReviewAuthorizationError as error:
        raise PermissionDenied(str(error)) from error

    data = SafetyCaseSummarySerializer(queryset, many=True).data
    return Response(
        {
            "count": len(data),
            "results": data,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated, CanReviewSafety])
def safety_case_detail(request, case_id):
    return _safety_case_detail_response(case_id)


@api_view(["GET"])
@permission_classes([AllowAny])
def community_guidelines(request):
    version = request.query_params.get("version")
    payload = community_policy_payload(version=version)
    if payload is None:
        raise NotFound("This Community Guidelines version is not available.")
    return Response(
        payload,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def community_moderation_outcome(request, decision_id):
    try:
        payload = get_community_moderation_outcome(
            actor=request.user,
            decision_id=decision_id,
        )
    except CommunityModerationOutcomeNotFound as error:
        raise NotFound(
            "This moderation outcome is not available to this account."
        ) from error

    return Response(payload, status=status.HTTP_200_OK)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def community_moderation_reconsideration(request, decision_id):
    payload = CommunitySafetyReconsiderationRequestSerializer(data=request.data)
    payload.is_valid(raise_exception=True)

    try:
        submit_reconsideration(
            decision_id=decision_id,
            actor=request.user,
            **payload.validated_data,
        )
        result = get_community_moderation_outcome(
            actor=request.user,
            decision_id=decision_id,
        )
    except CommunitySafetyReconsiderationNotFound as error:
        raise NotFound(
            "This moderation outcome is not available to this account."
        ) from error
    except CommunitySafetyReconsiderationConflict as error:
        return Response(
            {"detail": str(error)},
            status=status.HTTP_409_CONFLICT,
        )

    return Response(result, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated, CanReviewSafety])
def safety_case_claim(request, case_id):
    case = _get_safety_case_or_404(case_id)

    try:
        claim_safety_case(
            case=case,
            actor=request.user,
        )
    except SafetyReviewAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    except (SafetyCaseConflict, ModerationCaseError) as error:
        return _safety_case_conflict_response(error)

    return _safety_case_detail_response(case_id)


@api_view(["POST"])
@permission_classes([IsAuthenticated, CanReviewSafety])
def safety_case_release(request, case_id):
    case = _get_safety_case_or_404(case_id)

    try:
        release_safety_case(
            case=case,
            actor=request.user,
        )
    except SafetyReviewAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    except (SafetyCaseConflict, ModerationCaseError) as error:
        return _safety_case_conflict_response(error)

    return _safety_case_detail_response(case_id)


@api_view(["POST"])
@permission_classes([IsAuthenticated, CanReviewSafety])
def safety_case_action(request, case_id):
    payload = SafetyCaseActionSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    case = _get_safety_case_or_404(case_id)

    try:
        result = perform_safety_case_action(
            case=case,
            actor=request.user,
            **payload.validated_data,
        )
    except SafetyReviewAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    except (SafetyCaseConflict, ModerationCaseError) as error:
        return _safety_case_conflict_response(error)

    schedule_safety_resolution_notifications(result)
    schedule_safety_resolution_trust_updates(result)

    return _safety_case_detail_response(case_id)


@api_view(["POST"])
@permission_classes([IsAuthenticated, CanReviewSafety])
def safety_case_reconsideration_resolve(request, case_id):
    payload = SafetyReconsiderationResolveSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    case = _get_safety_case_or_404(case_id)

    try:
        result = resolve_reconsideration(
            case=case,
            actor=request.user,
            **payload.validated_data,
        )
    except CommunitySafetyReconsiderationAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    except (
        CommunitySafetyReconsiderationConflict,
        ModerationCaseError,
    ) as error:
        return _safety_case_conflict_response(error)

    schedule_reconsideration_notifications(result)
    schedule_reconsideration_trust_updates(result)
    return _safety_case_detail_response(case_id)


def _get_evidence_review_organization(organization_id):
    return get_object_or_404(
        Organization,
        id=organization_id,
    )


def _ensure_evidence_review_access(request, organization):
    try:
        ensure_can_review_evidence(request.user, organization)
    except EvidenceReviewAuthorizationError as error:
        raise PermissionDenied(str(error)) from error


def _get_evidence_case_or_404(
    case_id,
    *,
    organization,
    include_events=False,
):
    return get_object_or_404(
        get_evidence_case_queryset(include_events=include_events),
        pk=case_id,
        organization=organization,
        evidence_submission__isnull=False,
    )


def _evidence_case_detail_response(case_id, *, organization, request):
    case = _get_evidence_case_or_404(
        case_id,
        organization=organization,
        include_events=True,
    )
    return Response(
        EvidenceCaseDetailSerializer(
            case,
            context={
                "request": request,
                "organization": organization,
            },
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def evidence_case_queue(request):
    filters = EvidenceCaseQueueFilterSerializer(data=request.query_params)
    filters.is_valid(raise_exception=True)
    data = filters.validated_data

    organization = _get_evidence_review_organization(data["organization_id"])

    try:
        queryset = get_evidence_case_queue(
            actor=request.user,
            organization=organization,
            evidence_status=data["evidence_status"],
        )
    except EvidenceReviewAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    total_count = queryset.count()
    cases = queryset[data["offset"] : data["offset"] + data["limit"]]

    return Response(
        {
            "count": total_count,
            "limit": data["limit"],
            "offset": data["offset"],
            "organization": EvidenceReviewOrganizationSerializer(organization).data,
            "results": EvidenceCaseSummarySerializer(
                cases,
                many=True,
                context={
                    "request": request,
                    "organization": organization,
                },
            ).data,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def evidence_case_detail(request, case_id):
    query = EvidenceCaseOrganizationQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    organization = _get_evidence_review_organization(
        query.validated_data["organization_id"]
    )
    _ensure_evidence_review_access(request, organization)
    return _evidence_case_detail_response(
        case_id,
        organization=organization,
        request=request,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def evidence_case_action(request, case_id):
    query = EvidenceCaseOrganizationQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    organization = _get_evidence_review_organization(
        query.validated_data["organization_id"]
    )
    _ensure_evidence_review_access(request, organization)

    payload = EvidenceCaseActionSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    case = _get_evidence_case_or_404(
        case_id,
        organization=organization,
    )

    try:
        if payload.validated_data["action"] == "ACCEPT_PRIOR_REVIEW":
            result = accept_prior_evidence_review(
                evidence=case.evidence_submission,
                actor=request.user,
                source_review_id=payload.validated_data["source_review_id"],
                expected_status=payload.validated_data["expected_status"],
                expected_case_id=case.id,
                expected_organization_id=organization.id,
            )
        else:
            result = review_evidence_submission(
                evidence=case.evidence_submission,
                actor=request.user,
                evidence_status=payload.validated_data["decision"],
                expected_status=payload.validated_data["expected_status"],
                moderator_notes=payload.validated_data["moderator_notes"],
                rejection_reason=payload.validated_data.get("rejection_reason"),
                expected_case_id=case.id,
                expected_organization_id=organization.id,
                allow_reopen=False,
            )
    except EvidenceReviewAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    except (EvidenceReviewConflict, ModerationCaseError) as error:
        return Response(
            {"detail": str(error)},
            status=status.HTTP_409_CONFLICT,
        )
    except EvidenceReviewError as error:
        return Response(
            {"detail": str(error)},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if payload.validated_data["action"] == "REVIEW":
        schedule_evidence_review_trust_updates(result)
    return _evidence_case_detail_response(
        case_id,
        organization=organization,
        request=request,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def adjudication_case_queue(request):
    filters = AdjudicationCaseQueueFilterSerializer(data=request.query_params)
    filters.is_valid(raise_exception=True)
    data = filters.validated_data

    organization = get_object_or_404(
        Organization,
        id=data["organization_id"],
    )

    try:
        queryset = get_adjudication_case_queue(
            actor=request.user,
            organization=organization,
            case_status=data["status"],
            priority=data["priority"],
        )
    except AdjudicationAuthorizationError as error:
        raise PermissionDenied(str(error)) from error

    total_count = queryset.count()
    cases = queryset[data["offset"] : data["offset"] + data["limit"]]

    return Response(
        {
            "count": total_count,
            "limit": data["limit"],
            "offset": data["offset"],
            "organization": AdjudicationCaseQueueOrganizationSerializer(
                organization
            ).data,
            "results": AdjudicationCaseQueueSerializer(
                cases,
                many=True,
                context={"organization": organization},
            ).data,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def adjudication_case_detail(request, case_id):
    query = AdjudicationCaseDetailQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    organization = get_object_or_404(
        Organization,
        id=query.validated_data["organization_id"],
    )

    try:
        case = get_adjudication_case_detail(
            actor=request.user,
            organization=organization,
            case_id=case_id,
        )
    except AdjudicationAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    except AdjudicationNotFound as error:
        return Response(
            {"detail": str(error)},
            status=status.HTTP_404_NOT_FOUND,
        )

    return Response(
        AdjudicationCaseDetailSerializer(
            case,
            context={"request": request},
        ).data,
        status=status.HTTP_200_OK,
    )


def _publishing_error_response(
    error,
):
    if isinstance(
        error,
        PublishingAuthorizationError,
    ):
        response_status = status.HTTP_403_FORBIDDEN

    elif isinstance(
        error,
        (PublishingConflict, InvalidPublicationTransition),
    ):
        response_status = status.HTTP_409_CONFLICT

    else:
        response_status = status.HTTP_400_BAD_REQUEST

    default_code = {
        status.HTTP_403_FORBIDDEN: "FORBIDDEN",
        status.HTTP_404_NOT_FOUND: "NOT_FOUND",
        status.HTTP_409_CONFLICT: "CONFLICT",
    }.get(response_status, "INVALID_INPUT")
    payload = {
        "code": getattr(error, "code", None) or default_code,
        "detail": str(error),
        "blockers": getattr(error, "blockers", []),
    }
    current = getattr(error, "current", None)
    if current is not None:
        payload["current"] = current
    return Response(payload, status=response_status)


def _publication_invalid_response(serializer):
    return Response(
        {
            "code": "INVALID_INPUT",
            "detail": "Invalid publication request.",
            "errors": serializer.errors,
            "blockers": [],
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


def _publication_detail_response(
    *, actor, organization, fact_check, workflow_kind="INITIAL"
):
    payload = get_publication_work_item_detail(
        actor=actor,
        organization=organization,
        resource_type=RESOURCE_FACT_CHECK,
        resource_id=fact_check.id,
        workflow_kind=workflow_kind,
    )
    return Response(
        PublicationWorkflowDetailSerializer(payload).data,
        status=status.HTTP_200_OK,
    )


def _organization_publication_error_response(error):
    if isinstance(error, OrganizationPublicationAuthorizationError):
        response_status = status.HTTP_403_FORBIDDEN
    elif isinstance(error, OrganizationPublicationNotFound):
        response_status = status.HTTP_404_NOT_FOUND
    else:
        response_status = status.HTTP_400_BAD_REQUEST
    return Response(
        {"detail": str(error)},
        status=response_status,
    )


def _organization_invitation_error_response(
    error,
):
    if isinstance(
        error,
        OrganizationInvitationNotFound,
    ):
        response_status = status.HTTP_404_NOT_FOUND

    elif isinstance(
        error,
        OrganizationInvitationAuthorizationError,
    ):
        response_status = status.HTTP_403_FORBIDDEN

    elif isinstance(
        error,
        OrganizationInvitationConflict,
    ):
        response_status = status.HTTP_409_CONFLICT

    elif isinstance(
        error,
        OrganizationInvitationDeliveryError,
    ):
        response_status = status.HTTP_503_SERVICE_UNAVAILABLE

    else:
        response_status = status.HTTP_400_BAD_REQUEST

    return Response(
        {
            "detail": str(error),
        },
        status=response_status,
    )


def _adjudication_organization_id(request):
    serializer = AdjudicationOrganizationQuerySerializer(
        data=request.query_params,
    )
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data["organization_id"]


def _adjudication_error_response(error):
    if isinstance(error, AdjudicationNotFound):
        response_status = status.HTTP_404_NOT_FOUND
    elif isinstance(error, AdjudicationAuthorizationError):
        response_status = status.HTTP_403_FORBIDDEN
    elif isinstance(error, (AdjudicationConflict, ModerationCaseError)):
        response_status = status.HTTP_409_CONFLICT
    else:
        response_status = status.HTTP_400_BAD_REQUEST

    return Response(
        {"detail": str(error)},
        status=response_status,
    )


def _execute_claim_adjudication(
    *,
    actor,
    case_id,
    organization_id,
    validated_data,
):
    result = issue_adjudication_decision(
        case_id=case_id,
        organization_id=organization_id,
        actor=actor,
        verdict=validated_data["moderator_verdict"],
        canonical_claim=validated_data["canonical_claim"],
        rationale=validated_data["moderator_notes"],
        expected_revision=validated_data["expected_revision"],
        verification_run_id=validated_data.get("verification_run_id"),
    )
    schedule_adjudication_trust_updates(result)
    return result["decision"]


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def adjudication_case_action(request, case_id):
    organization_id = _adjudication_organization_id(request)
    serializer = AdjudicationActionSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    try:
        decision = _execute_claim_adjudication(
            actor=request.user,
            case_id=case_id,
            organization_id=organization_id,
            validated_data=serializer.validated_data,
        )
    except (AdjudicationError, ModerationCaseError) as error:
        return _adjudication_error_response(error)

    return Response(
        AdjudicationDecisionSerializer(
            decision,
            context={"request": request},
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes(
    [
        IsAuthenticated,
    ]
)
def fact_check_draft_create(
    request,
    claim_id,
):
    serializer = FactCheckDraftCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(
        Organization,
        id=data["organization_id"],
    )
    decision = get_object_or_404(
        AdjudicationDecision.objects.select_related("organization"),
        claim_id=claim_id,
        organization=organization,
        is_current=True,
    )

    try:
        draft = create_fact_check_draft(
            decision=decision,
            actor=request.user,
            organization_id=organization.id,
            expected_decision_revision=data["expected_decision_revision"],
            headline=data["headline"],
            summary=data["summary"],
            article_body=data.get("article_body"),
            article_body_rich=data.get("article_body_rich"),
            source_urls=data.get("source_urls", []),
        )

    except PublishingError as error:
        return _publishing_error_response(error)

    response = _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=draft,
    )
    response.status_code = status.HTTP_201_CREATED
    return response


@api_view(["PATCH"])
@permission_classes(
    [
        IsAuthenticated,
    ]
)
def fact_check_draft_update(
    request,
    fact_check_id,
):
    serializer = FactCheckDraftUpdateSerializer(
        data=request.data,
        partial=True,
    )
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(
        Organization,
        id=data["organization_id"],
    )
    fact_check = get_object_or_404(
        OfficialFactCheck.initial_workflow_queryset(),
        id=fact_check_id,
        organization=organization,
    )

    try:
        updated = update_fact_check_draft(
            fact_check=fact_check,
            actor=request.user,
            organization_id=organization.id,
            expected_edit_generation=data["expected_edit_generation"],
            expected_decision_revision=data["expected_decision_revision"],
            headline=data.get("headline"),
            summary=data.get("summary"),
            article_body=data.get("article_body"),
            article_body_rich=(
                data["article_body_rich"] if "article_body_rich" in data else None
            ),
            source_urls=(data["source_urls"] if "source_urls" in data else None),
        )

    except PublishingError as error:
        return _publishing_error_response(error)

    return _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=updated,
    )


@api_view(["POST"])
@permission_classes(
    [
        IsAuthenticated,
    ]
)
def fact_check_submit(
    request,
    fact_check_id,
):
    serializer = FactCheckTransitionSerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(
        Organization,
        id=data["organization_id"],
    )
    fact_check = get_object_or_404(
        OfficialFactCheck.initial_workflow_queryset(),
        id=fact_check_id,
        organization=organization,
    )

    try:
        submitted = submit_fact_check_for_review(
            fact_check=fact_check,
            actor=request.user,
            organization_id=organization.id,
            expected_edit_generation=data["expected_edit_generation"],
            expected_decision_revision=data["expected_decision_revision"],
        )

    except PublishingError as error:
        return _publishing_error_response(error)

    return _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=submitted,
    )


@api_view(["POST"])
@permission_classes(
    [
        IsAuthenticated,
    ]
)
def fact_check_publish(
    request,
    fact_check_id,
):
    serializer = FactCheckTransitionSerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(
        Organization,
        id=data["organization_id"],
    )
    fact_check = get_object_or_404(
        OfficialFactCheck.initial_workflow_queryset(),
        id=fact_check_id,
        organization=organization,
    )

    try:
        result = publish_fact_check(
            fact_check=fact_check,
            actor=request.user,
            organization_id=organization.id,
            expected_edit_generation=data["expected_edit_generation"],
            expected_decision_revision=data["expected_decision_revision"],
        )

    except PublishingError as error:
        return _publishing_error_response(error)

    published = result["fact_check"]

    return _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=published,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def fact_check_return_for_rework(request, fact_check_id):
    serializer = FactCheckRecoverySerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    fact_check = get_object_or_404(
        OfficialFactCheck.initial_workflow_queryset(),
        id=fact_check_id,
        organization=organization,
    )
    try:
        returned = return_fact_check_for_rework(
            fact_check=fact_check,
            actor=request.user,
            organization_id=organization.id,
            expected_edit_generation=data["expected_edit_generation"],
            reason=data["reason"],
        )
    except PublishingError as error:
        return _publishing_error_response(error)
    return _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=returned,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def fact_check_abandon(request, fact_check_id):
    serializer = FactCheckRecoverySerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    fact_check = get_object_or_404(
        OfficialFactCheck.initial_workflow_queryset(),
        id=fact_check_id,
        organization=organization,
    )
    try:
        abandoned = abandon_fact_check_draft(
            fact_check=fact_check,
            actor=request.user,
            organization_id=organization.id,
            expected_edit_generation=data["expected_edit_generation"],
            reason=data["reason"],
        )
    except PublishingError as error:
        return _publishing_error_response(error)
    return _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=abandoned,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def publication_work_item_queue(request):
    serializer = PublicationWorkflowQueueQuerySerializer(data=request.query_params)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    try:
        payload = list_publication_work_items(
            actor=request.user,
            organization=organization,
            queue=data["queue"],
            limit=data["limit"],
            offset=data["offset"],
            workflow_kind=data["workflow_kind"],
            view=data["view"],
        )
    except PublicationWorkflowAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    return Response(
        PublicationWorkflowPageSerializer(payload).data,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def publication_work_item_detail(request, resource_type, resource_id):
    serializer = PublicationWorkflowDetailQuerySerializer(data=request.query_params)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    organization = get_object_or_404(
        Organization,
        id=serializer.validated_data["organization_id"],
    )
    try:
        payload = get_publication_work_item_detail(
            actor=request.user,
            organization=organization,
            resource_type=resource_type,
            resource_id=resource_id,
            workflow_kind=serializer.validated_data["workflow_kind"],
        )
    except PublicationWorkflowAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    except PublicationWorkflowNotFound as error:
        raise NotFound(str(error)) from error
    return Response(
        PublicationWorkflowDetailSerializer(payload).data,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def organization_publication_library(request):
    serializer = OrganizationPublicationLibraryQuerySerializer(
        data=request.query_params
    )
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    try:
        payload = list_organization_publications(
            actor=request.user,
            organization=organization,
            search=data["search"],
            limit=data["limit"],
            offset=data["offset"],
        )
    except OrganizationPublicationAuthorizationError as error:
        return _organization_publication_error_response(error)
    return Response(
        OrganizationPublicationPageSerializer(payload).data,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def organization_publication_detail(request, fact_check_id):
    serializer = OrganizationPublicationDetailQuerySerializer(data=request.query_params)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    organization = get_object_or_404(
        Organization,
        id=serializer.validated_data["organization_id"],
    )
    try:
        payload = get_organization_publication_detail(
            actor=request.user,
            organization=organization,
            fact_check_id=fact_check_id,
        )
    except (
        OrganizationPublicationAuthorizationError,
        OrganizationPublicationNotFound,
    ) as error:
        return _organization_publication_error_response(error)
    return Response(
        OrganizationPublicationDetailSerializer(payload).data,
        status=status.HTTP_200_OK,
    )


def _accountability_query_response(*, serializer, query_function, extra_args=None):
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    query_args = {
        "domain": data.get("domain", ""),
        "action_type": data.get("action_type", ""),
        "resource_type": data.get("resource_type", ""),
        "resource_id": data.get("resource_id", ""),
        "actor_search": data.get("actor", ""),
        "created_after": data.get("created_after"),
        "created_before": data.get("created_before"),
        "limit": data["limit"],
        "offset": data["offset"],
        **(extra_args or {}),
    }
    try:
        payload = query_function(**query_args)
    except AccountabilityQueryAuthorizationError as error:
        raise PermissionDenied(str(error)) from error
    except AccountabilityQueryInputError as error:
        raise ValidationError({"detail": str(error)}) from error
    return Response(
        AccountabilityPageSerializer(payload).data,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def organization_accountability(request):
    serializer = OrganizationAccountabilityQuerySerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    organization = get_object_or_404(
        Organization,
        id=serializer.validated_data["organization_id"],
    )
    return _accountability_query_response(
        serializer=serializer,
        query_function=list_organization_accountability_events,
        extra_args={"actor": request.user, "organization": organization},
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def platform_safety_accountability(request):
    return _accountability_query_response(
        serializer=PlatformAccountabilityQuerySerializer(data=request.query_params),
        query_function=list_platform_accountability_events,
        extra_args={"actor": request.user},
    )


def _factual_correction_invalid_response(serializer):
    return Response(
        {
            "code": "INVALID_INPUT",
            "detail": "Invalid factual correction request.",
            "errors": serializer.errors,
            "blockers": [],
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


def _factual_correction_error_response(error):
    if isinstance(
        error,
        (FactualCorrectionQueryNotFound,),
    ):
        response_status = status.HTTP_404_NOT_FOUND
    elif isinstance(
        error,
        (
            FactualCorrectionQueryAuthorizationError,
            FactualCorrectionAuthorizationError,
            FactualCorrectionProposalAuthorizationError,
            EvidenceReviewAuthorizationError,
            PublishingAuthorizationError,
        ),
    ):
        response_status = status.HTTP_403_FORBIDDEN
    elif isinstance(
        error,
        (
            FactualCorrectionConflict,
            FactualCorrectionProposalConflict,
            EvidenceReviewConflict,
            PublishingConflict,
        ),
    ):
        response_status = status.HTTP_409_CONFLICT
    else:
        response_status = status.HTTP_400_BAD_REQUEST
    default_code = {
        status.HTTP_403_FORBIDDEN: "FORBIDDEN",
        status.HTTP_404_NOT_FOUND: "NOT_FOUND",
        status.HTTP_409_CONFLICT: "CONFLICT",
    }.get(response_status, "INVALID_INPUT")
    payload = {
        "code": getattr(error, "code", None) or default_code,
        "detail": str(error),
        "blockers": getattr(error, "blockers", []),
    }
    current = getattr(error, "current", None)
    if current is not None:
        payload["current"] = current
    return Response(payload, status=response_status)


def _factual_correction_detail_data(*, actor, organization, request_id):
    return FactualCorrectionDetailSerializer(
        get_factual_correction_detail(
            actor=actor,
            organization=organization,
            correction_request_id=request_id,
        )
    ).data


def _ensure_factual_correction_scope(*, request_id, organization, evidence_id=None):
    correction = (
        FactualCorrectionRequest.objects.filter(
            pk=request_id,
            organization=organization,
        )
        .only("id", "claim_id")
        .first()
    )
    if correction is None:
        raise NotFound("Factual correction request not found.")
    if (
        evidence_id is not None
        and not EvidenceSubmission.objects.filter(
            pk=evidence_id,
            thread__claim_id=correction.claim_id,
        ).exists()
    ):
        raise NotFound("Correction evidence not found.")
    return correction


def _ensure_factual_correction_capability(*, actor, organization, capability):
    if not has_capability(actor, capability, organization=organization):
        raise FactualCorrectionAuthorizationError(
            "You do not have permission to perform this factual correction action."
        )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def factual_correction_collection(request):
    serializer = FactualCorrectionCollectionQuerySerializer(data=request.query_params)
    if not serializer.is_valid():
        return _factual_correction_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    try:
        payload = list_factual_corrections(
            actor=request.user,
            organization=organization,
            request_status=data["status"],
            limit=data["limit"],
            offset=data["offset"],
        )
    except FactualCorrectionQueryAuthorizationError as error:
        return _factual_correction_error_response(error)
    return Response(
        FactualCorrectionPageSerializer(payload).data,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def factual_correction_detail(request, request_id):
    serializer = FactualCorrectionDetailQuerySerializer(data=request.query_params)
    if not serializer.is_valid():
        return _factual_correction_invalid_response(serializer)
    organization = get_object_or_404(
        Organization,
        id=serializer.validated_data["organization_id"],
    )
    try:
        payload = _factual_correction_detail_data(
            actor=request.user,
            organization=organization,
            request_id=request_id,
        )
    except (
        FactualCorrectionQueryAuthorizationError,
        FactualCorrectionQueryNotFound,
    ) as error:
        return _factual_correction_error_response(error)
    return Response(payload, status=status.HTTP_200_OK)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def factual_correction_request_create(request, predecessor_id):
    serializer = FactualCorrectionRequestMutationSerializer(data=request.data)
    if not serializer.is_valid():
        return _factual_correction_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    try:
        _ensure_factual_correction_capability(
            actor=request.user,
            organization=organization,
            capability=PartnerCapability.ADJUDICATE,
        )
        if not OfficialFactCheck.objects.filter(
            pk=predecessor_id,
            organization=organization,
        ).exists():
            raise NotFound("Publication not found.")
        result = request_factual_correction(
            predecessor_id=predecessor_id,
            actor=request.user,
            organization_id=organization.id,
            expected_predecessor_version=data["expected_predecessor_version"],
            expected_decision_revision=data["expected_decision_revision"],
            correction_reason=data["correction_reason"],
        )
        payload = _factual_correction_detail_data(
            actor=request.user,
            organization=organization,
            request_id=result["request"].id,
        )
    except (FactualCorrectionError, FactualCorrectionQueryAuthorizationError) as error:
        return _factual_correction_error_response(error)
    return Response(payload, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def factual_correction_evidence_review(request, request_id, evidence_id):
    serializer = FactualCorrectionEvidenceReviewSerializer(data=request.data)
    if not serializer.is_valid():
        return _factual_correction_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    try:
        _ensure_factual_correction_capability(
            actor=request.user,
            organization=organization,
            capability=PartnerCapability.REVIEW_EVIDENCE,
        )
        _ensure_factual_correction_scope(
            request_id=request_id,
            organization=organization,
            evidence_id=evidence_id,
        )
        review_correction_evidence(
            correction_request_id=request_id,
            evidence_id=evidence_id,
            actor=request.user,
            evidence_status=data["evidence_status"],
            expected_evidence_status=data["expected_evidence_status"],
            expected_case_id=data.get("expected_case_id"),
            moderator_notes=data["moderator_notes"],
            rejection_reason=data.get("rejection_reason"),
            expected_predecessor_version=data["expected_predecessor_version"],
            expected_decision_revision=data["expected_decision_revision"],
        )
        payload = _factual_correction_detail_data(
            actor=request.user,
            organization=organization,
            request_id=request_id,
        )
    except (
        EvidenceReviewError,
        FactualCorrectionAuthorizationError,
        FactualCorrectionQueryAuthorizationError,
    ) as error:
        return _factual_correction_error_response(error)
    return Response(payload, status=status.HTTP_200_OK)


@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def factual_correction_proposal_save(request, request_id):
    serializer = FactualCorrectionProposalSaveSerializer(data=request.data)
    if not serializer.is_valid():
        return _factual_correction_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    try:
        _ensure_factual_correction_capability(
            actor=request.user,
            organization=organization,
            capability=PartnerCapability.CREATE_FACT_CHECK_DRAFT,
        )
        _ensure_factual_correction_scope(
            request_id=request_id,
            organization=organization,
        )
        save_factual_correction_proposal(
            correction_request_id=request_id,
            actor=request.user,
            organization_id=organization.id,
            expected_proposal_version=data["expected_proposal_version"],
            expected_predecessor_version=data["expected_predecessor_version"],
            expected_decision_revision=data["expected_decision_revision"],
            verdict=data["proposed_verdict"],
            canonical_claim=data["proposed_canonical_claim"],
            rationale=data["proposed_rationale"],
            headline=data["headline"],
            summary=data["summary"],
            article_body=data.get("article_body"),
            article_body_rich=data.get("article_body_rich"),
            source_urls=data["source_urls"],
            verification_run_id=data.get("verification_run_id"),
        )
        payload = _factual_correction_detail_data(
            actor=request.user,
            organization=organization,
            request_id=request_id,
        )
    except (
        FactualCorrectionAuthorizationError,
        FactualCorrectionProposalError,
        FactualCorrectionQueryAuthorizationError,
    ) as error:
        return _factual_correction_error_response(error)
    return Response(payload, status=status.HTTP_200_OK)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def factual_correction_proposal_prepare(request, request_id):
    serializer = FactualCorrectionConcurrencyMutationSerializer(data=request.data)
    if not serializer.is_valid():
        return _factual_correction_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    try:
        _ensure_factual_correction_capability(
            actor=request.user,
            organization=organization,
            capability=PartnerCapability.ADJUDICATE,
        )
        _ensure_factual_correction_scope(
            request_id=request_id,
            organization=organization,
        )
        prepare_factual_correction_proposal(
            correction_request_id=request_id,
            actor=request.user,
            organization_id=organization.id,
            expected_proposal_version=data["expected_proposal_version"],
            expected_predecessor_version=data["expected_predecessor_version"],
            expected_decision_revision=data["expected_decision_revision"],
        )
        payload = _factual_correction_detail_data(
            actor=request.user,
            organization=organization,
            request_id=request_id,
        )
    except (
        FactualCorrectionAuthorizationError,
        FactualCorrectionProposalError,
        FactualCorrectionQueryAuthorizationError,
    ) as error:
        return _factual_correction_error_response(error)
    return Response(payload, status=status.HTTP_200_OK)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def factual_correction_publish(request, request_id):
    serializer = FactualCorrectionConcurrencyMutationSerializer(data=request.data)
    if not serializer.is_valid():
        return _factual_correction_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    try:
        _ensure_factual_correction_capability(
            actor=request.user,
            organization=organization,
            capability=PartnerCapability.PUBLISH_FACT_CHECK,
        )
        _ensure_factual_correction_scope(
            request_id=request_id,
            organization=organization,
        )
        result = publish_factual_correction(
            correction_request_id=request_id,
            actor=request.user,
            organization_id=organization.id,
            expected_proposal_version=data["expected_proposal_version"],
            expected_predecessor_version=data["expected_predecessor_version"],
            expected_decision_revision=data["expected_decision_revision"],
        )
        correction_payload = _factual_correction_detail_data(
            actor=request.user,
            organization=organization,
            request_id=request_id,
        )
        publication_payload = get_organization_publication_detail(
            actor=request.user,
            organization=organization,
            fact_check_id=result["fact_check"].id,
        )
    except (
        FactualCorrectionAuthorizationError,
        PublishingError,
        FactualCorrectionQueryAuthorizationError,
        OrganizationPublicationAuthorizationError,
        OrganizationPublicationNotFound,
    ) as error:
        return _factual_correction_error_response(error)
    return Response(
        {
            "correction": correction_payload,
            "publication": OrganizationPublicationDetailSerializer(
                publication_payload
            ).data,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def factual_correction_cancel(request, request_id):
    serializer = FactualCorrectionCancelSerializer(data=request.data)
    if not serializer.is_valid():
        return _factual_correction_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    try:
        _ensure_factual_correction_capability(
            actor=request.user,
            organization=organization,
            capability=PartnerCapability.ADJUDICATE,
        )
        _ensure_factual_correction_scope(
            request_id=request_id,
            organization=organization,
        )
        cancel_factual_correction(
            correction_request_id=request_id,
            actor=request.user,
            organization_id=organization.id,
            expected_proposal_version=data["expected_proposal_version"],
            expected_predecessor_version=data["expected_predecessor_version"],
            expected_decision_revision=data["expected_decision_revision"],
            cancellation_reason=data["cancellation_reason"],
        )
        payload = _factual_correction_detail_data(
            actor=request.user,
            organization=organization,
            request_id=request_id,
        )
    except (FactualCorrectionError, FactualCorrectionQueryAuthorizationError) as error:
        return _factual_correction_error_response(error)
    return Response(payload, status=status.HTTP_200_OK)


def _editorial_revision_queryset(organization):
    return OfficialFactCheck.objects.filter(
        organization=organization,
        revision_kind=OfficialFactCheck.RevisionKind.EDITORIAL_REVISION,
        supersedes__isnull=False,
    ).select_related("supersedes")


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def editorial_revision_draft_create(request, predecessor_id):
    serializer = EditorialRevisionDraftCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    predecessor = get_object_or_404(
        OfficialFactCheck.objects.filter(organization=organization),
        id=predecessor_id,
    )
    try:
        revision = create_editorial_revision_draft(
            predecessor_id=predecessor.id,
            actor=request.user,
            organization_id=organization.id,
            expected_predecessor_version=data["expected_predecessor_version"],
            expected_decision_revision=data["expected_decision_revision"],
            revision_reason=data["revision_reason"],
            headline=data.get("headline"),
            summary=data.get("summary"),
            article_body=data.get("article_body"),
            article_body_rich=(
                data["article_body_rich"] if "article_body_rich" in data else None
            ),
            source_urls=data.get("source_urls") if "source_urls" in data else None,
        )
    except PublishingError as error:
        return _publishing_error_response(error)
    response = _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=revision,
        workflow_kind="EDITORIAL_REVISION",
    )
    response.status_code = status.HTTP_201_CREATED
    return response


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def editorial_revision_draft_update(request, revision_id):
    serializer = FactCheckDraftUpdateSerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    revision = get_object_or_404(
        _editorial_revision_queryset(organization), id=revision_id
    )
    try:
        revision = update_fact_check_draft(
            fact_check=revision,
            actor=request.user,
            organization_id=organization.id,
            expected_edit_generation=data["expected_edit_generation"],
            expected_decision_revision=data["expected_decision_revision"],
            headline=data.get("headline"),
            summary=data.get("summary"),
            article_body=data.get("article_body"),
            article_body_rich=(
                data["article_body_rich"] if "article_body_rich" in data else None
            ),
            source_urls=data["source_urls"] if "source_urls" in data else None,
        )
    except PublishingError as error:
        return _publishing_error_response(error)
    return _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=revision,
        workflow_kind="EDITORIAL_REVISION",
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def editorial_revision_submit(request, revision_id):
    serializer = FactCheckTransitionSerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    revision = get_object_or_404(
        _editorial_revision_queryset(organization), id=revision_id
    )
    try:
        revision = submit_fact_check_for_review(
            fact_check=revision,
            actor=request.user,
            organization_id=organization.id,
            expected_edit_generation=data["expected_edit_generation"],
            expected_decision_revision=data["expected_decision_revision"],
        )
    except PublishingError as error:
        return _publishing_error_response(error)
    return _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=revision,
        workflow_kind="EDITORIAL_REVISION",
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def editorial_revision_return_for_rework(request, revision_id):
    serializer = FactCheckRecoverySerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    revision = get_object_or_404(
        _editorial_revision_queryset(organization), id=revision_id
    )
    try:
        revision = return_editorial_revision_for_rework(
            revision=revision,
            actor=request.user,
            organization_id=organization.id,
            expected_edit_generation=data["expected_edit_generation"],
            reason=data["reason"],
        )
    except PublishingError as error:
        return _publishing_error_response(error)
    return _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=revision,
        workflow_kind="EDITORIAL_REVISION",
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def editorial_revision_abandon(request, revision_id):
    serializer = FactCheckRecoverySerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    revision = get_object_or_404(
        _editorial_revision_queryset(organization), id=revision_id
    )
    try:
        revision = abandon_editorial_revision_draft(
            revision=revision,
            actor=request.user,
            organization_id=organization.id,
            expected_edit_generation=data["expected_edit_generation"],
            reason=data["reason"],
        )
    except PublishingError as error:
        return _publishing_error_response(error)
    return _publication_detail_response(
        actor=request.user,
        organization=organization,
        fact_check=revision,
        workflow_kind="EDITORIAL_REVISION",
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def editorial_revision_publish(request, revision_id):
    serializer = EditorialRevisionPublishSerializer(data=request.data)
    if not serializer.is_valid():
        return _publication_invalid_response(serializer)
    data = serializer.validated_data
    organization = get_object_or_404(Organization, id=data["organization_id"])
    revision = get_object_or_404(
        _editorial_revision_queryset(organization), id=revision_id
    )
    try:
        result = publish_editorial_revision(
            revision_id=revision.id,
            predecessor_id=revision.supersedes_id,
            actor=request.user,
            organization_id=organization.id,
            expected_predecessor_version=data["expected_predecessor_version"],
            expected_revision_version=data["expected_revision_version"],
            expected_edit_generation=data["expected_edit_generation"],
            expected_decision_revision=data["expected_decision_revision"],
        )
    except PublishingError as error:
        return _publishing_error_response(error)
    payload = get_organization_publication_detail(
        actor=request.user,
        organization=organization,
        fact_check_id=result["fact_check"].id,
    )
    return Response(
        OrganizationPublicationDetailSerializer(payload).data,
        status=status.HTTP_200_OK,
    )


VERIFICATION_WORKLOAD_CAPABILITIES = {
    PartnerCapability.CLAIM_VERIFICATION_WORK,
    PartnerCapability.REVIEW_EVIDENCE,
    PartnerCapability.ADJUDICATE,
    PartnerCapability.CREATE_FACT_CHECK_DRAFT,
    PartnerCapability.PUBLISH_FACT_CHECK,
}


def _parse_verification_pagination(request):
    try:
        limit = int(
            request.query_params.get(
                "limit",
                20,
            )
        )

        offset = int(
            request.query_params.get(
                "offset",
                0,
            )
        )

    except (
        TypeError,
        ValueError,
    ):
        raise ValidationError({"detail": "limit and offset must be integers."})

    if limit < 1 or limit > 100 or offset < 0:
        raise ValidationError(
            {
                "detail": "limit must be between 1 and 100, "
                "and offset must be zero or greater."
            }
        )

    return limit, offset


def _get_verification_organization(
    request,
    *,
    from_body=False,
):
    if from_body:
        serializer = VerificationAssignmentClaimSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        organization_id = serializer.validated_data["organization_id"]

    else:
        organization_id = request.query_params.get("organization_id")

        if not organization_id:
            raise ValidationError({"detail": "organization_id is required."})

    return get_object_or_404(
        Organization,
        id=organization_id,
    )


def _can_view_verification_workload(
    user,
    organization,
):
    return any(
        has_capability(
            user,
            capability,
            organization=organization,
        )
        for capability in VERIFICATION_WORKLOAD_CAPABILITIES
    )


def _verification_assignment_error_response(
    error,
):
    if isinstance(
        error,
        VerificationAssignmentAuthorizationError,
    ):
        response_status = status.HTTP_403_FORBIDDEN

    elif isinstance(
        error,
        (
            VerificationAssignmentConflict,
            VerificationAssignmentReleaseBlocked,
        ),
    ):
        response_status = status.HTTP_409_CONFLICT

    else:
        response_status = status.HTTP_400_BAD_REQUEST

    return Response(
        {
            "detail": str(error),
        },
        status=response_status,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def organization_verification_metrics(request, organization_id):
    organization = get_object_or_404(Organization, id=organization_id)
    query = OrganizationVerificationMetricsQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    try:
        metrics = get_organization_verification_metrics(
            actor=request.user,
            organization=organization,
            created_after=query.validated_data.get("created_after"),
            created_before=query.validated_data.get("created_before"),
        )
    except VerificationMetricsAuthorizationError as error:
        return Response({"detail": str(error)}, status=status.HTTP_403_FORBIDDEN)
    except VerificationActivityTrendInputError:
        return Response(
            {"detail": "Invalid verification analytics time window."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except (
        VerificationMetricsIntegrityError,
        VerificationActivityMetricsIntegrityError,
        VerificationResolutionMetricsIntegrityError,
        VerificationReviewerParticipationMetricsIntegrityError,
        VerificationPublicReachMetricsIntegrityError,
        VerificationKnowledgeReuseMetricsIntegrityError,
        VerificationMetricsCompositionError,
    ):
        logger.exception("Organization verification metrics projection failed.")
        return Response(
            {"detail": "Verification metrics are temporarily unavailable."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return Response(metrics)


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def organization_verification_scope(request, organization_id):
    """Read specializations as a manager; only an Organization Admin can modify them."""
    from .organization_scope_service import (
        OrganizationScopeForbidden,
        OrganizationScopeInvalid,
        can_view_specializations,
        update_organization_specializations,
        serialize_organization_scope,
    )
    from .organization_scope_serializers import OrganizationScopeMutationSerializer

    organization = get_object_or_404(Organization, pk=organization_id)
    if not can_view_specializations(organization=organization, actor=request.user):
        return Response(
            {"detail": "An active Organization Admin membership is required."},
            status=status.HTTP_403_FORBIDDEN,
        )
    try:
        if request.method == "PATCH":
            serializer = OrganizationScopeMutationSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            organization = update_organization_specializations(
                organization=organization, actor=request.user,
                **serializer.validated_data,
            )
    except OrganizationScopeForbidden as error:
        return Response({"detail": str(error)}, status=status.HTTP_403_FORBIDDEN)
    except OrganizationScopeInvalid as error:
        return Response({"detail": str(error)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(serialize_organization_scope(organization, actor=request.user))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def verification_intake(request):
    """
    Shared pool of AVAILABLE professional
    verification investigations.

    An organization_id is required so access is
    evaluated in the context of a specific verified
    partner organization.
    """

    organization = _get_verification_organization(
        request,
    )

    if not has_capability(
        request.user,
        PartnerCapability.CLAIM_VERIFICATION_WORK,
        organization=organization,
    ):
        return Response(
            {
                "detail": "You do not have permission to "
                "access verification intake for "
                "this organization."
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    limit, offset = _parse_verification_pagination(request)

    classification_filter = (
        request.query_params.get("classification", "")
        .strip()
        .upper()
    )
    from .verification_domain_policy import (
        DOMAIN_CODES,
        organization_claim_eligibility_reason,
        subject_eligibility_enforced,
    )
    if (
        classification_filter
        and classification_filter not in {"UNCLASSIFIED", "CAMPUS_AFFAIRS"}
        and classification_filter not in DOMAIN_CODES
    ):
        return Response(
            {
                "detail": {
                    "classification": [
                        "Select a supported investigation classification."
                    ]
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    queryset = get_available_verification_assignments()

    # Routing enforcement is retained only for reviewed institutional-scope
    # rules (currently Student Publications). Descriptive verification
    # specializations never remove ordinary Partner Organizations from intake.
    if subject_eligibility_enforced():
        eligible = []
        for assignment in queryset:
            classification = getattr(
                assignment.claim,
                "investigation_classification",
                None,
            )
            if organization_claim_eligibility_reason(
                classification=classification,
                organization=organization,
            ) is None:
                eligible.append(assignment)
    else:
        eligible = list(queryset)

    # This is a verifier browsing filter, not an authorization rule. Apply it
    # after routing eligibility but before pagination so counts and pages stay
    # correct without changing who may claim an investigation.
    if classification_filter:
        filtered = []
        for assignment in eligible:
            classification = getattr(
                assignment.claim,
                "investigation_classification",
                None,
            )
            domains = (
                list(getattr(classification, "domains", None) or [])
                if classification is not None
                else []
            )
            if classification_filter == "UNCLASSIFIED":
                if classification is None or not domains:
                    filtered.append(assignment)
            elif classification_filter == "CAMPUS_AFFAIRS":
                if (
                    classification is not None
                    and classification.campus_context_state
                    == ClaimInvestigationClassification.CampusContextState.CONFIRMED
                ):
                    filtered.append(assignment)
            elif classification_filter in domains:
                filtered.append(assignment)
        eligible = filtered

    total_count = len(eligible)
    assignments = eligible[offset : offset + limit]

    serializer = VerificationIntakeAssignmentSerializer(
        assignments,
        many=True,
        context={
            "request": request,
        },
    )

    return Response(
        {
            "count": total_count,
            "limit": limit,
            "offset": offset,
            "results": serializer.data,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def verification_assignment_claim(
    request,
    assignment_id,
):
    assignment = get_object_or_404(
        VerificationAssignment,
        id=assignment_id,
    )

    organization = _get_verification_organization(
        request,
        from_body=True,
    )

    try:
        claimed = claim_verification_assignment(
            assignment=assignment,
            organization=organization,
            actor=request.user,
        )

    except VerificationAssignmentError as error:
        return _verification_assignment_error_response(error)

    return Response(
        VerificationAssignmentSerializer(
            claimed,
            context={
                "request": request,
            },
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def verification_assignment_release(
    request,
    assignment_id,
):
    assignment = get_object_or_404(
        VerificationAssignment,
        id=assignment_id,
    )

    try:
        result = release_verification_assignment(
            assignment=assignment,
            actor=request.user,
        )

    except VerificationAssignmentError as error:
        return _verification_assignment_error_response(error)

    return Response(
        {
            "released_assignment": VerificationAssignmentSerializer(
                result["released_assignment"],
                context={
                    "request": request,
                },
            ).data,
            "available_assignment": VerificationAssignmentSerializer(
                result["available_assignment"],
                context={
                    "request": request,
                },
            ).data,
        },
        status=status.HTTP_200_OK,
    )


@never_cache
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def verification_intelligence(request, claim_id):
    # Reuse the established required UUID query-scope validation and lookup.
    query = AdjudicationOrganizationQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    organization = get_object_or_404(
        Organization,
        id=query.validated_data["organization_id"],
    )
    try:
        projection = get_verification_intelligence_context(
            actor=request.user,
            organization=organization,
            claim_id=claim_id,
        )
    except VerificationIntelligenceAuthorizationError as error:
        return Response({"detail": str(error)}, status=status.HTTP_403_FORBIDDEN)
    except VerificationIntelligenceNotFound as error:
        return Response({"detail": str(error)}, status=status.HTTP_404_NOT_FOUND)
    except Exception:
        logger.exception("Verification intelligence projection failed.")
        return Response(
            {"detail": "Verification intelligence is temporarily unavailable."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return Response(projection, status=status.HTTP_200_OK)


@never_cache
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def verification_investigation_detail(request, assignment_id):
    query = AdjudicationOrganizationQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    organization = get_object_or_404(
        Organization,
        id=query.validated_data["organization_id"],
    )

    try:
        projection = get_investigation_workspace_context(
            actor=request.user,
            organization=organization,
            assignment_id=assignment_id,
        )
    except InvestigationWorkspaceAuthorizationError as error:
        return Response({"detail": str(error)}, status=status.HTTP_403_FORBIDDEN)
    except InvestigationWorkspaceNotFound as error:
        return Response({"detail": str(error)}, status=status.HTTP_404_NOT_FOUND)
    except Exception:
        logger.exception("Investigation workspace projection failed.")
        return Response(
            {"detail": "Investigation workspace is temporarily unavailable."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    return Response(projection, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def verification_workload(request):
    """
    Return ACTIVE professional verification work
    belonging to one organization.
    """

    organization = _get_verification_organization(
        request,
    )

    if not _can_view_verification_workload(
        request.user,
        organization,
    ):
        return Response(
            {
                "detail": "You do not have permission to "
                "view verification work for this "
                "organization."
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    limit, offset = _parse_verification_pagination(request)

    search = (request.query_params.get("search") or "").strip()[:120]
    claim_type = request.query_params.get("claim_type")
    if claim_type and claim_type not in Claim.ClaimType.values:
        raise ValidationError(
            {
                "claim_type": (
                    "Select a valid claim type: "
                    f"{', '.join(Claim.ClaimType.values)}."
                )
            }
        )

    ownership = request.query_params.get("ownership", "all")
    if ownership not in {"all", "mine"}:
        raise ValidationError(
            {"ownership": "Select a valid ownership: all or mine."}
        )

    sort_order = request.query_params.get("sort", "newest")
    if sort_order not in {"newest", "oldest"}:
        raise ValidationError(
            {"sort": "Select a valid sort: newest or oldest."}
        )

    queryset = get_organization_verification_workload(
        organization,
        search=search,
        claim_type=claim_type or None,
        claimed_by=request.user if ownership == "mine" else None,
        sort=sort_order,
    )

    total_count = queryset.count()

    assignments = queryset[offset : offset + limit]

    serializer = VerificationWorkloadAssignmentSerializer(
        assignments,
        many=True,
        context={
            "request": request,
        },
    )

    return Response(
        {
            "count": total_count,
            "limit": limit,
            "offset": offset,
            "organization": {
                "id": str(organization.id),
                "name": organization.name,
                "slug": organization.slug,
            },
            "results": serializer.data,
        },
        status=status.HTTP_200_OK,
    )


# Viewsets
def _ensure_no_active_safety_review(
    *,
    target_type,
    thread,
    comment=None,
    evidence_submission=None,
    action_label="modify",
):
    if get_active_safety_case(
        thread,
        target_type=target_type,
        comment=comment,
        evidence_submission=evidence_submission,
    ):
        raise ValidationError(
            {
                "detail": (
                    f"This content cannot be {action_label} while "
                    "Platform Safety is reviewing it."
                )
            }
        )


def _ensure_thread_context_not_under_safety_review(thread, *, action_label):
    if ModerationCase.objects.filter(
        case_type=ModerationCase.CaseType.SAFETY,
        thread=thread,
        status__in=ACTIVE_CASE_STATUSES,
    ).exists():
        raise ValidationError(
            {
                "detail": (
                    f"This discussion cannot be {action_label} while "
                    "Platform Safety is reviewing content within it."
                )
            }
        )


class ThreadViewSet(viewsets.ModelViewSet):
    serializer_class = ThreadSerializer
    permission_classes = [
        IsAuthenticated,
        CanParticipateInCommunity,
        CanContributeToCommunity,
        IsThreadOwnerOrReadOnly,
    ]
    pagination_class = StandardCursorPagination

    def get_queryset(self):
        action = getattr(self, "action", None)

        # Dynamic sorting based on parameter
        sort_order = self.request.query_params.get("sort", "newest")
        order_field = "created_at" if sort_order == "oldest" else "-created_at"

        claim_type = (
            self.request.query_params.get("claim_type") if action == "list" else None
        )
        if claim_type is not None and claim_type not in Claim.ClaimType.values:
            raise ValidationError(
                {
                    "claim_type": (
                        "Select a valid claim type: "
                        f"{', '.join(Claim.ClaimType.values)}."
                    )
                }
            )

        assessment_source = (
            self.request.query_params.get("assessment_source")
            if action == "list"
            else None
        )
        if assessment_source is not None and assessment_source not in {"human", "ai"}:
            raise ValidationError(
                {
                    "assessment_source": (
                        "Select a valid assessment source: human or ai."
                    )
                }
            )

        topic = (
            self.request.query_params.get("topic")
            if action == "list"
            else None
        )
        topic_category = None
        campus_affairs_filter = False
        if topic is not None:
            from .verification.subject_taxonomy import (
                CAMPUS_CONTEXT_CODE,
                public_category_for_code,
            )

            if topic == CAMPUS_CONTEXT_CODE:
                campus_affairs_filter = True
            else:
                topic_category = public_category_for_code(topic)
                if topic_category is None:
                    raise ValidationError(
                        {"topic": "Select a valid community topic."}
                    )

        queryset = (
            Thread.objects.exclude(status=Thread.Status.REJECTED)
            .select_related(
                "claim", "claim__investigation_classification",
                "author", "author__profile",
            )
            .order_by(order_field)
        )
        queryset = exclude_platform_staff_identities(queryset, "author")
        queryset = prefetch_public_partner_affiliations(queryset, "author")

        search_query = self.request.query_params.get("search", "").strip()[:120]
        if search_query or assessment_source:
            queryset = annotate_claim_authoritative_verdict(
                queryset,
                claim_id_field="claim_id",
            )

        if search_query:
            queryset = queryset.filter(
                Q(caption__icontains=search_query)
                | Q(author__username__icontains=search_query)
                | Q(claim__context_text__icontains=search_query)
                | Q(claim__ai_summary__icontains=search_query)
                | Q(claim__source_link__icontains=search_query)
                | Q(claim__ai_verdict__icontains=search_query)
                | Q(authoritative_final_verdict__icontains=search_query)
            )

        if claim_type is not None:
            queryset = queryset.filter(claim__claim_type=claim_type)

        classification_path = "claim__investigation_classification"
        if campus_affairs_filter:
            queryset = queryset.filter(
                **{
                    f"{classification_path}__campus_context_state": (
                        ClaimInvestigationClassification.CampusContextState.CONFIRMED
                    )
                }
            )
        elif topic_category is not None:
            topic_filter = Q(
                **{
                    f"{classification_path}__primary_subject__in": (
                        topic_category.domains
                    )
                }
            )
            missing_primary = (
                Q(**{f"{classification_path}__primary_subject__isnull": True})
                | Q(**{f"{classification_path}__primary_subject": ""})
            )
            for domain in topic_category.domains:
                topic_filter |= missing_primary & Q(
                    **{f"{classification_path}__domains": [domain]}
                )
            queryset = queryset.filter(topic_filter)

        if assessment_source == "human":
            queryset = queryset.filter(authoritative_final_verdict__isnull=False)
        elif assessment_source == "ai":
            queryset = queryset.filter(
                authoritative_final_verdict__isnull=True,
                claim__ai_verdict__isnull=False,
            ).exclude(claim__ai_verdict="")

        claim_id = self.request.query_params.get("claim_id")
        if claim_id:
            queryset = queryset.filter(claim_id=claim_id)

        if action == "list":
            queryset = queryset.annotate(
                comment_count=Count(
                    "comments",
                    filter=~platform_staff_identity_q("comments__commenter"),
                    distinct=True,
                ),
                evidence_count=Count(
                    "evidence_submissions",
                    filter=(
                        Q(evidence_submissions__safety_removed_at__isnull=True)
                        & ~platform_staff_identity_q(
                            "evidence_submissions__contributor"
                        )
                    ),
                    distinct=True,
                ),
                verified_evidence_count=Count(
                    "claim__threads__evidence_submissions",
                    filter=(
                        Q(
                            claim__threads__evidence_submissions__evidence_status=(
                                EvidenceSubmission.EvidenceStatus.VERIFIED
                            )
                        )
                        & Q(
                            claim__threads__evidence_submissions__safety_removed_at__isnull=True
                        )
                        & ~platform_staff_identity_q(
                            "claim__threads__evidence_submissions__contributor"
                        )
                    ),
                    distinct=True,
                ),
            )
        elif action == "retrieve":
            queryset = queryset.annotate(
                verified_evidence_count=Count(
                    "claim__threads__evidence_submissions",
                    filter=(
                        Q(
                            claim__threads__evidence_submissions__evidence_status=(
                                EvidenceSubmission.EvidenceStatus.VERIFIED
                            )
                        )
                        & Q(
                            claim__threads__evidence_submissions__safety_removed_at__isnull=True
                        )
                        & ~platform_staff_identity_q(
                            "claim__threads__evidence_submissions__contributor"
                        )
                    ),
                    distinct=True,
                ),
            )
            comment_queryset = prefetch_public_partner_affiliations(
                exclude_platform_staff_identities(
                    ThreadComment.objects.select_related(
                        "commenter__profile",
                        "parent__commenter",
                    )
                    .prefetch_related("likes")
                    .order_by("-commented_at"),
                    "commenter",
                ),
                "commenter",
            )
            evidence_queryset = prefetch_public_partner_affiliations(
                exclude_platform_staff_identities(
                    EvidenceSubmission.objects.filter(
                        safety_removed_at__isnull=True,
                    ).select_related(
                        "contributor__profile",
                        "verified_by__profile",
                    ).prefetch_related("votes"),
                    "contributor",
                ),
                "contributor",
            )
            queryset = queryset.prefetch_related(
                Prefetch(
                    "evidence_submissions",
                    queryset=evidence_queryset,
                ),
                Prefetch(
                    "comments",
                    queryset=comment_queryset,
                ),
            )
        else:
            queryset = queryset.prefetch_related("evidence_submissions")

        return prefetch_claim_adjudication_provenance(
            queryset,
            claim_path="claim",
            include_legacy_threads=True,
        )

    @action(
        detail=True,
        methods=["post"],
        url_path="flag-for-safety-review",
        permission_classes=[IsAuthenticated, CanReviewSafety],
    )
    def flag_for_safety_review(self, request, pk=None):
        payload = PlatformStaffThreadSafetyFlagSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        thread = self.get_object()
        existing_case = get_active_safety_case(
            thread,
            target_type=ModerationCase.SafetyTargetType.THREAD,
        )
        if existing_case is not None:
            return Response(
                {
                    "created": False,
                    "safety_case_id": str(existing_case.pk),
                    "status": existing_case.status,
                    "source": existing_case.source,
                },
                status=status.HTTP_200_OK,
            )

        reason = payload.validated_data["reason"]
        notes = payload.validated_data.get("notes", "")
        try:
            case = create_moderation_case(
                case_type=ModerationCase.CaseType.SAFETY,
                actor=request.user,
                source=ModerationCase.Source.MODERATOR,
                thread=thread,
                safety_target_type=ModerationCase.SafetyTargetType.THREAD,
                creation_reason_code=reason,
                creation_notes=notes,
                creation_metadata={
                    "staff_flag": True,
                    "reason_label": CommunityReport.Reason(reason).label,
                },
            )
            created = True
        except DuplicateActiveModerationCase:
            case = get_active_safety_case(
                thread,
                target_type=ModerationCase.SafetyTargetType.THREAD,
            )
            if case is None:
                raise
            created = False

        return Response(
            {
                "created": created,
                "safety_case_id": str(case.pk),
                "status": case.status,
                "source": case.source,
            },
            status=(
                status.HTTP_201_CREATED
                if created
                else status.HTTP_200_OK
            ),
        )

    def perform_create(self, serializer):
        claim_id = serializer.validated_data.pop("claim_id")
        try:
            claim = Claim.objects.get(id=claim_id)
        except Claim.DoesNotExist:
            raise NotFound("Claim not found.")

        if claim.claimability_status == Claim.ClaimabilityStatus.PENDING:
            raise ValidationError({
                "detail": (
                    "This claim is still being checked for sufficient context. "
                    "Please wait for the verification result before starting a discussion."
                )
            })
        if claim.claimability_status == Claim.ClaimabilityStatus.INSUFFICIENT_CONTEXT:
            raise ValidationError({
                "detail": (
                    "This submission needs more context before it can be escalated "
                    "to Community verification."
                )
            })
        if claim.claimability_status == Claim.ClaimabilityStatus.OUT_OF_SCOPE:
            raise ValidationError({
                "detail": (
                    "Out-of-scope submissions cannot be escalated to Community verification."
                )
            })

        # ── Thread Deduplication: Block + Redirect ──
        # Check if this claim (or a matching claim) already has an active thread
        existing_thread = self._find_existing_thread(claim)
        if existing_thread:
            raise ValidationError(
                {
                    "detail": "A community discussion already exists for this claim.",
                    "existing_thread_id": str(existing_thread.id),
                    "redirect": True,
                }
            )

        with transaction.atomic():
            serializer.save(
                author=self.request.user,
                claim=claim,
            )

            ensure_verification_assignment(
                claim=claim,
            )
            from .investigation_classifier import dispatch_classification_task
            transaction.on_commit(
                lambda claim_id=claim.pk: dispatch_classification_task(claim_id)
            )

    def perform_update(self, serializer):
        thread = serializer.instance
        _ensure_no_active_safety_review(
            target_type=ModerationCase.SafetyTargetType.THREAD,
            thread=thread,
            action_label="edited",
        )
        serializer.save()

    def perform_destroy(self, instance):
        _ensure_thread_context_not_under_safety_review(
            instance,
            action_label="deleted",
        )
        super().perform_destroy(instance)

    def _find_existing_thread(self, claim):
        """
        Check if the claim (or a fingerprint-matched claim) already has an
        active thread. Returns the existing Thread or None.
        """
        # Direct check: does this exact claim already have a non-rejected thread?
        direct_thread = (
            Thread.objects.filter(claim=claim)
            .exclude(status=Thread.Status.REJECTED)
            .order_by("-created_at")
            .first()
        )
        if direct_thread:
            return direct_thread

        # Fingerprint check: does a matching claim have a thread?
        if claim.claim_fingerprint:
            matched_claim = find_matching_claim(
                claim.claim_fingerprint, claim.claim_type
            )
            if matched_claim and matched_claim.id != claim.id:
                matched_thread = (
                    Thread.objects.filter(claim=matched_claim)
                    .exclude(status=Thread.Status.REJECTED)
                    .order_by("-created_at")
                    .first()
                )
                if matched_thread:
                    return matched_thread

        return None

    def get_serializer_class(self):
        if self.action == "list":
            return CommunityFeedThreadSerializer
        if self.action == "retrieve":
            return ThreadDetailSerializer
        return ThreadSerializer


class ClaimViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ClaimSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Claim.objects.filter(
            Q(claimability_status__isnull=True)
            | Q(claimability_status=Claim.ClaimabilityStatus.CLAIMABLE)
        )


class EvidenceSubmissionViewSet(viewsets.ModelViewSet):
    serializer_class = EvidenceSubmissionSerializer
    permission_classes = [
        IsAuthenticated,
        CanParticipateInCommunity,
        CanContributeToCommunity,
        IsEvidenceContributorOrReadOnly,
    ]

    def get_queryset(self):
        queryset = (
            EvidenceSubmission.objects.filter(
                safety_removed_at__isnull=True,
            ).select_related(
                "contributor__profile",
                "verified_by__profile",
                "thread__claim",
            )
            .prefetch_related("votes")
        )
        return prefetch_public_partner_affiliations(queryset, "contributor")

    def perform_create(self, serializer):
        thread_id = serializer.validated_data.pop("thread_id")

        try:
            thread = Thread.objects.select_related("claim").get(id=thread_id)
        except Thread.DoesNotExist:
            raise NotFound("Thread not found.")

        if thread.status == Thread.Status.REJECTED:
            raise NotFound("Thread not found.")

        # Snapshot canonical live reputation before entering the claim-locking
        # transaction so an old persisted profile cache cannot become
        # historical evidence metadata.
        contributor_trust_snapshot = calculate_trust_components(
            self.request.user,
        )["trust_score"]

        with transaction.atomic():
            # Coordinate new evidence with action-time adjudication readiness.
            locked_claim = Claim.objects.select_for_update().get(
                pk=thread.claim_id,
            )
            organization = get_claim_verification_organization(
                locked_claim,
                lock=True,
            )

            evidence = serializer.save(
                contributor=self.request.user,
                thread=thread,
                contributor_trust_snapshot=contributor_trust_snapshot,
                evidence_status=(EvidenceSubmission.EvidenceStatus.UNVERIFIED),
            )

            ensure_evidence_case(
                evidence=evidence,
                actor=self.request.user,
                organization=organization,
            )
            if evidence.evidence_url:
                transaction.on_commit(
                    lambda evidence_id=evidence.pk, evidence_url=evidence.evidence_url:
                        dispatch_evidence_url_preview(evidence_id, evidence_url)
                )

    def perform_update(self, serializer):
        evidence = serializer.instance
        _ensure_no_active_safety_review(
            target_type=ModerationCase.SafetyTargetType.EVIDENCE,
            thread=evidence.thread,
            evidence_submission=evidence,
            action_label="edited",
        )
        url_was_supplied = "evidence_url" in serializer.validated_data
        evidence = serializer.save()
        if url_was_supplied and evidence.evidence_url:
            transaction.on_commit(
                lambda evidence_id=evidence.pk, evidence_url=evidence.evidence_url:
                    dispatch_evidence_url_preview(evidence_id, evidence_url)
            )

    def perform_destroy(self, instance):
        _ensure_no_active_safety_review(
            target_type=ModerationCase.SafetyTargetType.EVIDENCE,
            thread=instance.thread,
            evidence_submission=instance,
            action_label="deleted",
        )
        super().perform_destroy(instance)


class ThreadCommentViewSet(viewsets.ModelViewSet):
    serializer_class = ThreadCommentSerializer
    permission_classes = [
        IsAuthenticated,
        CanParticipateInCommunity,
        CanContributeToCommunity,
        IsCommenterOrReadOnly,
    ]

    def get_queryset(self):
        queryset = (
            ThreadComment.objects.select_related(
                "commenter__profile",
                "parent__commenter",
            )
            .prefetch_related("likes")
            .order_by("-commented_at")
        )
        return prefetch_public_partner_affiliations(queryset, "commenter")

    def perform_create(self, serializer):
        thread_id = serializer.validated_data.pop("thread_id")
        try:
            thread = Thread.objects.get(id=thread_id)
        except Thread.DoesNotExist:
            raise NotFound("Thread not found.")

        if thread.status == Thread.Status.REJECTED:
            raise NotFound("Thread not found.")

        parent = serializer.validated_data.get("parent")
        if parent is not None and parent.safety_removed_at is not None:
            raise NotFound("Parent comment not found.")

        comment = serializer.save(
            commenter=self.request.user,
            thread=thread,
        )
        dispatch_after_commit(notify_thread_commented, comment)

    def perform_update(self, serializer):
        comment = serializer.instance
        if comment.safety_removed_at is not None:
            raise NotFound("Comment not found.")
        _ensure_no_active_safety_review(
            target_type=ModerationCase.SafetyTargetType.COMMENT,
            thread=comment.thread,
            comment=comment,
            action_label="edited",
        )
        serializer.save()

    def perform_destroy(self, instance):
        if instance.safety_removed_at is not None:
            raise NotFound("Comment not found.")
        _ensure_no_active_safety_review(
            target_type=ModerationCase.SafetyTargetType.COMMENT,
            thread=instance.thread,
            comment=instance,
            action_label="deleted",
        )
        super().perform_destroy(instance)

    @action(
        detail=True,
        methods=["post", "delete"],
        permission_classes=[
            IsAuthenticated,
            CanParticipateInCommunity,
            CanContributeToCommunity,
        ],
    )
    def like(self, request, pk=None):
        comment = self.get_object()
        if comment.safety_removed_at is not None:
            raise NotFound("Comment not found.")

        if request.method == "POST":
            try:
                with transaction.atomic():
                    ThreadCommentLike.objects.get_or_create(
                        comment=comment,
                        user=request.user,
                    )
            except IntegrityError:
                # A concurrent duplicate like still satisfies idempotent POST.
                pass
            is_liked = True
        else:
            ThreadCommentLike.objects.filter(
                comment=comment,
                user=request.user,
            ).delete()
            is_liked = False

        return Response(
            {
                "comment_id": str(comment.id),
                "like_count": ThreadCommentLike.objects.filter(
                    comment=comment,
                ).count(),
                "is_liked": is_liked,
            },
            status=status.HTTP_200_OK,
        )


class CommunityReportViewSet(viewsets.ModelViewSet):
    serializer_class = CommunityReportSerializer
    permission_classes = [IsAuthenticated, CanParticipateInCommunity]
    throttle_classes = [
        TruthLensUserRateThrottle,
        CommunityReportBurstRateThrottle,
        CommunityReportHourlyRateThrottle,
    ]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        queryset = CommunityReport.objects.select_related(
            "thread",
            "comment",
            "evidence_submission",
            "reporter",
        ).order_by("-reported_at")

        if has_capability(
            self.request.user,
            PartnerCapability.REVIEW_SAFETY,
        ):
            return queryset

        return queryset.filter(reporter=self.request.user)

    def perform_create(self, serializer):
        target_type = serializer.validated_data.pop(
            "target_type",
            CommunityReport.TargetType.THREAD,
        )
        thread_id = serializer.validated_data.pop("thread_id")
        comment_id = serializer.validated_data.pop("comment_id", None)
        evidence_id = serializer.validated_data.pop(
            "evidence_submission_id",
            None,
        )

        try:
            thread = Thread.objects.get(id=thread_id)
        except Thread.DoesNotExist as error:
            raise NotFound("Thread not found.") from error

        if thread.status == Thread.Status.REJECTED:
            raise NotFound("Thread not found.")

        comment = None
        evidence = None
        if target_type == CommunityReport.TargetType.THREAD:
            owner_id = thread.author_id
        elif target_type == CommunityReport.TargetType.COMMENT:
            try:
                comment = ThreadComment.objects.get(
                    pk=comment_id,
                    thread=thread,
                    safety_removed_at__isnull=True,
                )
            except ThreadComment.DoesNotExist as error:
                raise NotFound("Comment not found.") from error
            owner_id = comment.commenter_id
        elif target_type == CommunityReport.TargetType.EVIDENCE:
            try:
                evidence = EvidenceSubmission.objects.get(
                    pk=evidence_id,
                    thread=thread,
                    safety_removed_at__isnull=True,
                )
            except EvidenceSubmission.DoesNotExist as error:
                raise NotFound("Evidence not found.") from error
            owner_id = evidence.contributor_id
        else:
            raise ValidationError({"target_type": "Unsupported report target."})

        if owner_id == self.request.user.id:
            raise ValidationError(
                {"detail": "You cannot report your own Community content."}
            )

        try:
            with transaction.atomic():
                serializer.save(
                    reporter=self.request.user,
                    target_type=target_type,
                    thread=thread,
                    comment=comment,
                    evidence_submission=evidence,
                )

                ensure_safety_case(
                    thread=thread,
                    actor=self.request.user,
                    target_type=target_type,
                    comment=comment,
                    evidence_submission=evidence,
                )
        except IntegrityError as error:
            raise ValidationError(
                {"detail": "You already reported this content."}
            ) from error


def _schedule_vote_target_trust_refresh(user_id, *, action):
    """Refresh vote-target reputation directly after the vote transaction commits."""

    def refresh():
        try:
            recompute_user_trust_score(user_id)
        except Exception:
            logger.exception(
                "Failed post-commit vote-triggered Trust recomputation for "
                "user_id=%s action=%s.",
                user_id,
                action,
            )

    transaction.on_commit(refresh, robust=True)


class VoteViewSet(viewsets.ModelViewSet):
    serializer_class = VoteSerializer
    permission_classes = [
        IsAuthenticated,
        CanParticipateInCommunity,
        CanContributeToCommunity,
        IsVoterOrReadOnly,
    ]

    def get_queryset(self):
        return Vote.objects.select_related("evidence", "voter", "evidence__contributor")

    def perform_create(self, serializer):
        evidence = serializer.validated_data["evidence"]
        if evidence.safety_removed_at is not None:
            raise NotFound("Evidence not found.")
        if evidence.contributor_id == self.request.user.id:
            raise ValidationError({"detail": "You cannot vote on your own evidence."})

        snapshot = build_vote_reputation_snapshot(
            self.request.user,
        )

        try:
            vote = serializer.save(
                voter=self.request.user,
                vote_trust_snapshot=snapshot["trust_score"],
                vote_resolved_actions_snapshot=snapshot["resolved_actions"],
                vote_validated_actions_snapshot=snapshot["validated_actions"],
                vote_reputation_weight_snapshot=snapshot["reputation_weight"],
            )
        except IntegrityError:
            raise ValidationError({"detail": "You already voted on this evidence."})

        _schedule_vote_target_trust_refresh(
            vote.evidence.contributor_id,
            action="CREATE",
        )

    def perform_update(self, serializer):
        current_vote = serializer.instance
        if current_vote.evidence.safety_removed_at is not None:
            raise NotFound("Evidence not found.")
        next_value = serializer.validated_data.get(
            "vote_value",
            current_vote.vote_value,
        )

        if next_value == current_vote.vote_value:
            vote = serializer.save()
        else:
            snapshot = build_vote_reputation_snapshot(
                self.request.user,
            )
            vote = serializer.save(
                vote_trust_snapshot=snapshot["trust_score"],
                vote_resolved_actions_snapshot=snapshot["resolved_actions"],
                vote_validated_actions_snapshot=snapshot["validated_actions"],
                vote_reputation_weight_snapshot=snapshot["reputation_weight"],
            )

        _schedule_vote_target_trust_refresh(
            vote.evidence.contributor_id,
            action="UPDATE",
        )

    def perform_destroy(self, instance):
        contributor_id = instance.evidence.contributor_id
        instance.delete()
        _schedule_vote_target_trust_refresh(
            contributor_id,
            action="DELETE",
        )


# FOR AI-GENERATED IMAGE DETECTION
@csrf_exempt
@api_view(["POST"])
def test_deepfake(request):
    """Endpoint to test AI image detection with image standardization."""
    try:
        parsed_data = json.loads(request.body)
        base64_string = parsed_data.get("image_data")

        if not base64_string:
            return JsonResponse({"error": "No image data provided"}, status=400)

        if "," in base64_string:
            base64_string = base64_string.split(",")[1]

        # 1. Decode the raw bytes safely
        raw_image_bytes = base64.b64decode(base64_string)

        # 2. Standardize and optimize the image using Pillow
        img = Image.open(io.BytesIO(raw_image_bytes))

        # Strip alpha channels (transparency) which confuse AI models
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")

        # Resize down if the image is massive (keeps API fast and under limits)
        img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)

        # Save to a new buffer as a clean JPEG
        output_buffer = io.BytesIO()
        img.save(output_buffer, format="JPEG", quality=90)
        optimized_image_bytes = output_buffer.getvalue()
        # 3. Send the clean, optimized bytes to your model
        ai_data = detect_ai_image(optimized_image_bytes)

        if not ai_data:
            return JsonResponse({"error": "Detection API unavailable."}, status=503)

        ai_probability = ai_data["score"]
        fake_category = ai_data["category"]
        is_fake = ai_probability > 0.65

        # 4. Generate the dynamic explanation!
        summary_text = ""
        if is_fake:
            base64_for_groq = base64.b64encode(optimized_image_bytes).decode("utf-8")
            # Pass the category into the Groq function
            summary_text = generate_deepfake_explanation(base64_for_groq, fake_category)
        else:
            summary_text = "No significant indicators of AI generation were detected. The image appears to possess natural digital noise and structural consistency."

        return JsonResponse(
            {
                "ai_probability": ai_probability,
                "is_fake": is_fake,
                "summary": summary_text,  # <-- Pass this back to React!
            },
            status=200,
        )

    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON payload"}, status=400)
    except Exception as e:
        logger.exception("Unexpected deepfake image processing failure.")
        return JsonResponse({"error": "Failed to process image format."}, status=400)


@csrf_exempt
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([FactCheckRateThrottle])
def verify_text(request):
    """Endpoint for pure text fact-checking."""
    text_content = request.data.get("text")

    if not text_content:
        return Response({"error": "Text is required"}, status=400)

    if _is_standalone_http_url(text_content):
        return Response(
            {
                "code": "URL_INPUT_DETECTED",
                "detail": STANDALONE_TEXT_URL_MESSAGE,
            },
            status=400,
        )

    # ── Claim Deduplication Pre-Check ──
    fingerprint = compute_fingerprint("TEXT", text_content)
    # Even if fingerprint is None or exact match fails, we want semantic fallback!
    matched_claim = find_matching_claim(
        fingerprint,
        "TEXT",
        context_text=text_content,
        allow_semantic_fallback=False,
        allowed_claimability_statuses=(
            Claim.ClaimabilityStatus.PENDING,
            Claim.ClaimabilityStatus.CLAIMABLE,
        ),
    )
    authenticated_user = _authenticated_user_or_none(request)

    if (
        matched_claim
        and inspect_direct_text_claim_fidelity(
            text_content,
            matched_claim.context_text,
        ) == "FAIL"
    ):
        logger.info(
            "Bypassing TEXT cache reuse because the stored proposition does not "
            "preserve deterministic material anchors from the submitted claim."
        )
        matched_claim = None

    if matched_claim and not _should_retry_unresolved_cached_claim(matched_claim):
        _record_authenticated_claim_check(authenticated_user, matched_claim)
        match_result = get_match_result(
            matched_claim,
            triggered_by=(authenticated_user),
            record_reuse=True,
            query_text=text_content,
        )
        return JsonResponse(
            {"claim_id": str(matched_claim.id), "cached": True, "match": match_result},
            status=200,
        )

    # TEMP HACK: Save as URL so we don't have to run migrations yet.
    # We set url_link to a short string so it doesn't crash the 500-character database limit!
    # Proper Implementation: Save as TEXT and store the content in context_text
    claim = Claim.objects.create(
        claim_type=Claim.ClaimType.TEXT,
        context_text=text_content,
        claim_fingerprint=fingerprint,
        claimability_status=Claim.ClaimabilityStatus.PENDING,
        verified_via=Claim.VerificationSource.PENDING,
    )
    _record_authenticated_claim_check(authenticated_user, claim)
    claim_id = claim.id
    verification_run, cancel_token = _prepare_verification_run(
        claim,
        authenticated_user,
    )

    # Send the raw text to the Celery worker
    text_fact_check_process.delay(
        text_content, claim_id,
        triggered_by_id=authenticated_user.pk if authenticated_user else None,
        verification_run_id=str(verification_run.pk),
    )

    return JsonResponse(
        {
            "claim_id": str(claim_id),
            "cached": False,
            "cancel_token": cancel_token,
        },
        status=200,
    )


@csrf_exempt
@api_view(["GET"])
def claim_match(request):
    """
    Pre-check endpoint for the extension to check if a claim already exists.
    Used to skip AI pipeline entirely when a resolved verdict is cached.

    Query params:
        fingerprint: the computed claim fingerprint
        claim_type: IMAGE, URL, or TEXT
        text: (optional) raw text for semantic matching fallback
    """
    fingerprint = request.query_params.get("fingerprint")
    claim_type = request.query_params.get("claim_type", "").upper()
    text = request.query_params.get("text")

    authenticated_user = _authenticated_user_or_none(request)

    if not fingerprint and not text:
        return Response({"match": None}, status=200)

    matched_claim = find_matching_claim(
        fingerprint,
        claim_type,
        context_text=text,
        allow_semantic_fallback=False,
        allowed_claimability_statuses=(
            Claim.ClaimabilityStatus.PENDING,
            Claim.ClaimabilityStatus.CLAIMABLE,
        ),
    )
    if matched_claim and not _should_retry_unresolved_cached_claim(matched_claim):
        match_result = get_match_result(
            matched_claim,
            triggered_by=(authenticated_user),
            record_reuse=True,
            query_text=text,
        )
        serializer = ClaimMatchSerializer(data=match_result)
        serializer.is_valid(raise_exception=True)
        return Response({"match": serializer.validated_data}, status=200)

    return Response({"match": None}, status=200)


# for user view
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def search_users(request):
    """Return lightweight public user cards for global search."""
    query = (request.query_params.get("search") or "").strip()
    if not query:
        return Response([], status=200)

    try:
        limit = int(request.query_params.get("limit", 6))
    except (TypeError, ValueError):
        limit = 6

    limit = max(1, min(limit, 20))

    users = (
        exclude_platform_staff_identities(
            User.objects.select_related("profile")
        )
        .filter(Q(username__icontains=query) | Q(profile__bio__icontains=query))
        .exclude(id=request.user.id)
        .order_by("username")
    )
    users = prefetch_public_partner_affiliations(users)[:limit]

    serializer = PublicUserSearchSerializer(
        users, many=True, context={"request": request}
    )
    return Response(serializer.data, status=200)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_public_user_profile(request, username):
    """Fetch community-visible identity fields for an authenticated member."""
    target_user = get_object_or_404(
        prefetch_public_partner_affiliations(
            exclude_platform_staff_identities(
                User.objects.select_related("profile")
            )
        ),
        username=username,
    )

    serializer = PublicIdentityProfileSerializer(
        target_user, context={"request": request}
    )
    return Response(serializer.data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def public_user_threads(request, username):
    """Fetch non-removed community threads initiated by a specific user."""
    target_user = get_object_or_404(
        exclude_platform_staff_identities(
            User.objects.select_related("profile")
        ),
        username=username,
    )

    threads = (
        Thread.objects.filter(author=target_user)
        .exclude(status=Thread.Status.REJECTED)
        .select_related("claim")
        .annotate(
            evidence_count=Count(
                "evidence_submissions",
                filter=Q(evidence_submissions__safety_removed_at__isnull=True),
                distinct=True,
            ),
            comment_count=Count("comments", distinct=True),
        )
        .order_by("-created_at")
    )

    serializer = PublicUserThreadSerializer(
        threads, many=True, context={"request": request}
    )
    return Response(serializer.data, status=200)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def public_user_evidence(request, username):
    """Fetch contributions attached to non-removed community threads."""
    target_user = get_object_or_404(
        exclude_platform_staff_identities(
            User.objects.select_related("profile")
        ),
        username=username,
    )

    evidence_items = list(
        EvidenceSubmission.objects.filter(
            contributor=target_user,
            safety_removed_at__isnull=True,
        )
        .exclude(thread__status=Thread.Status.REJECTED)
        .select_related("thread__claim")
        .order_by("-submitted_at")
    )
    comment_items = list(
        ThreadComment.objects.filter(commenter=target_user)
        .exclude(thread__status=Thread.Status.REJECTED)
        .select_related("thread__claim")
        .order_by("-commented_at")
    )

    merged_activity = []
    for item in evidence_items:
        merged_activity.append((item.submitted_at, "EVIDENCE", item))
    for item in comment_items:
        merged_activity.append((item.commented_at, "COMMENT", item))

    merged_activity.sort(key=lambda row: row[0], reverse=True)

    payload = []
    for _, activity_type, item in merged_activity:
        if activity_type == "EVIDENCE":
            payload.append(
                PublicUserEvidenceSerializer(item, context={"request": request}).data
            )
        else:
            payload.append(
                PublicUserCommentSerializer(item, context={"request": request}).data
            )

    return Response(payload, status=200)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def public_user_claims(request, username):
    """Fetch public claims submitted by a specific user."""
    target_user = get_object_or_404(
        exclude_platform_staff_identities(User.objects.select_related("profile")),
        username=username,
    )
    claims = (
        Claim.objects.filter(check_history__user=target_user)
        .filter(
            Q(claimability_status__isnull=True)
            | Q(claimability_status=Claim.ClaimabilityStatus.CLAIMABLE)
        )
        .annotate(last_checked_at=Max("check_history__checked_at"))
        .order_by("-last_checked_at", "-last_updated")
    )
    claims = prefetch_claim_adjudication_provenance(
        claims,
        include_legacy_threads=True,
    )

    serializer = ClaimSerializer(claims, many=True)
    return Response(serializer.data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def toggle_follow_user(request, username):
    """Toggle follow/unfollow for a specific Community participant."""
    if not can_participate_in_community(request.user):
        raise PermissionDenied(
            "Platform staff identities do not participate in Community social activity."
        )

    if request.user.username == username:
        return Response({"error": "You cannot follow yourself."}, status=400)

    target_user = get_object_or_404(
        exclude_platform_staff_identities(User.objects.select_related("profile")),
        username=username,
    )
    through_model = UserProfile.followers.through

    with transaction.atomic():
        profile = UserProfile.objects.select_for_update().get(user=target_user)
        relationship = (
            through_model.objects.select_for_update()
            .filter(
                userprofile_id=profile.pk,
                user_id=request.user.pk,
            )
            .first()
        )

        if relationship is not None:
            relationship.delete()
            is_following = False
        else:
            restriction = community_contribution_restriction_payload(
                request.user
            )
            if restriction is not None:
                raise PermissionDenied(restriction)
            relationship = through_model.objects.create(
                userprofile_id=profile.pk,
                user_id=request.user.pk,
            )
            is_following = True
            dispatch_after_commit(
                notify_user_followed,
                relationship_id=relationship.pk,
                actor_id=request.user.pk,
                recipient_id=target_user.pk,
            )

    return Response(
        {"is_following": is_following, "followers_count": profile.followers.count()},
        status=200,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_user_followers(request, username):
    """Get community-safe identities for users who follow this profile."""
    target_user = get_object_or_404(
        exclude_platform_staff_identities(User.objects.select_related("profile")),
        username=username,
    )
    followers = prefetch_public_partner_affiliations(
        exclude_platform_staff_identities(
            target_user.profile.followers.select_related("profile")
        ).order_by("username")
    )
    serializer = CommunityUserIdentitySerializer(followers, many=True)
    return Response(serializer.data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_user_following(request, username):
    """Get community-safe identities this profile is following."""
    target_user = get_object_or_404(
        exclude_platform_staff_identities(User.objects.select_related("profile")),
        username=username,
    )
    following = (
        exclude_platform_staff_identities(
            User.objects.filter(profile__followers=target_user)
            .select_related("profile")
        )
        .order_by("username")
    )
    following = prefetch_public_partner_affiliations(following)
    serializer = CommunityUserIdentitySerializer(following, many=True)
    return Response(serializer.data)


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def update_profile(request):
    """Update ordinary profile fields without changing account identity."""
    serializer = ProfileUpdateSerializer(
        request.user,
        data=request.data,
        partial=True,
        context={"request": request},
    )
    serializer.is_valid(raise_exception=True)

    validated_avatar = serializer.validated_data.pop("avatar_base64", None)
    avatar_url = None
    if validated_avatar is not None:
        try:
            avatar_url = upload_profile_avatar(
                user_id=request.user.pk,
                avatar=validated_avatar,
            )
        except ProfileAvatarStorageError:
            return Response(
                {"avatar_base64": ["Unable to store the avatar image right now."]},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    user = serializer.save(avatar_url=avatar_url)
    response_serializer = UserWithTrustBreakdownSerializer(
        user,
        context={"request": request},
    )
    return Response(response_serializer.data, status=status.HTTP_200_OK)


class UserHubView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        profile = user.profile

        if is_platform_staff_identity(user):
            return Response(
                {
                    "detail": (
                        "Platform staff identities do not have a Community "
                        "reputation dashboard."
                    )
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        # 1. Reputation & Progression
        components = calculate_trust_components(user)
        progression = get_reputation_progression(components)

        # 2. Personal Impact Metrics
        total_scans = Claim.objects.filter(check_history__user=user).distinct().count()

        evidence_submitted = EvidenceSubmission.objects.filter(contributor=user).count()
        votes_cast = Vote.objects.filter(voter=user).count()

        # Impact Ripple: How many votes did other people give to THIS user's evidence?
        impact_ripple = Vote.objects.filter(evidence__contributor=user).count()

        return Response(
            {
                "user_info": {
                    "username": user.username,
                    "avatar_url": (
                        profile.avatar_url
                        if hasattr(profile, "avatar_url") and profile.avatar_url
                        else None
                    ),
                    "professional_identity": get_partner_professional_identity(user),
                },
                "community_standing": get_community_standing(user),
                "reputation": {
                    "trust_score": components["trust_score"],
                    "status": progression["status"],
                    "current_rank": progression["current_rank"],
                    "next_rank": progression["next_rank"],
                    "score_to_next_rank": progression["score_to_next_rank"],
                    "actions_to_next_rank": progression["actions_to_next_rank"],
                    "validated_actions_to_next_rank": progression[
                        "validated_actions_to_next_rank"
                    ],
                    "progress_percent": progression["progress_percent"],
                    "resolved_actions": progression["resolved_actions"],
                    "validated_actions": progression["validated_actions"],
                    "confidence": progression["confidence"],
                    "breakdown": {
                        "base_score": components["base_score"],
                        "contribution_points": components["contribution_points"],
                        "community_points": components["community_points"],
                        "history_points": components["history_points"],
                        "moderation_penalty": components["moderation_penalty"],
                    },
                },
                "impact": {
                    "total_scans": total_scans,
                    "community_contributions": evidence_submitted + votes_cast,
                    "impact_ripple": impact_ripple,
                },
            }
        )


class UserFactCheckLibraryView(APIView):
    permission_classes = [IsAuthenticated]

    DEFAULT_PAGE_SIZE = 10
    MAX_PAGE_SIZE = 50

    VALID_VIEWS = {"history", "saved"}
    VALID_SORTS = {"newest", "oldest"}

    VALID_VERDICTS = {
        "FACT",
        "FAKE",
        "MISLEADING",
        "SATIRE",
        "UNVERIFIED",
        "OUT_OF_SCOPE",
    }

    VALID_TYPES = {
        Claim.ClaimType.TEXT,
        Claim.ClaimType.IMAGE,
        Claim.ClaimType.VIDEO,
        Claim.ClaimType.URL,
        Claim.ClaimType.FILE,
    }

    def get(self, request):
        user = request.user

        history_count = (
            Claim.objects.filter(check_history__user=user).distinct().count()
        )

        saved_count = user.profile.saved_claims.count()

        view_mode = request.query_params.get("view", "history").strip().lower()

        if view_mode not in self.VALID_VIEWS:
            return Response(
                {"detail": "Invalid view. Use 'history' or 'saved'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        search_query = request.query_params.get("search", "").strip()[:120]

        verdict = request.query_params.get("verdict", "").strip().upper()

        claim_type = request.query_params.get("type", "").strip().upper()

        sort_order = request.query_params.get("sort", "newest").strip().lower()

        if sort_order not in self.VALID_SORTS:
            sort_order = "newest"

        try:
            page_number = max(
                int(request.query_params.get("page", 1)),
                1,
            )
        except (TypeError, ValueError):
            page_number = 1

        try:
            page_size = int(
                request.query_params.get(
                    "page_size",
                    self.DEFAULT_PAGE_SIZE,
                )
            )
        except (TypeError, ValueError):
            page_size = self.DEFAULT_PAGE_SIZE

        page_size = max(
            1,
            min(page_size, self.MAX_PAGE_SIZE),
        )

        if view_mode == "history":
            queryset = Claim.objects.filter(check_history__user=user).annotate(
                activity_at=Max("check_history__checked_at")
            )

            ordering = (
                "activity_at",
                "id",
            )

            if sort_order == "newest":
                ordering = (
                    "-activity_at",
                    "-id",
                )

        else:
            queryset = user.profile.saved_claims.all().annotate(
                activity_at=F("last_updated")
            )

            ordering = (
                "activity_at",
                "id",
            )

            if sort_order == "newest":
                ordering = (
                    "-activity_at",
                    "-id",
                )

        queryset = annotate_claim_authoritative_verdict(queryset)

        if search_query:
            queryset = queryset.filter(
                Q(context_text__icontains=search_query)
                | Q(ai_summary__icontains=search_query)
                | Q(ai_verdict__icontains=search_query)
                | Q(authoritative_final_verdict__icontains=search_query)
                | Q(source_link__icontains=search_query)
                | Q(top_verdict_source__icontains=search_query)
                | Q(url_link__icontains=search_query)
            )

        if verdict:
            if verdict not in self.VALID_VERDICTS:
                return Response(
                    {"detail": "Invalid verdict filter."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            queryset = queryset.filter(
                Q(authoritative_final_verdict=verdict)
                | Q(
                    authoritative_final_verdict__isnull=True,
                    ai_verdict=verdict,
                )
            )

        if claim_type:
            if claim_type not in self.VALID_TYPES:
                return Response(
                    {"detail": "Invalid claim type filter."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            queryset = queryset.filter(claim_type=claim_type)

        queryset = prefetch_claim_adjudication_provenance(
            queryset.order_by(*ordering),
            include_legacy_threads=True,
        )

        paginator = Paginator(
            queryset,
            page_size,
        )

        try:
            page_obj = paginator.page(page_number)
        except EmptyPage:
            page_obj = paginator.page(paginator.num_pages)

        page_claim_ids = [claim.id for claim in page_obj.object_list]

        saved_claim_ids = set(
            user.profile.saved_claims.filter(id__in=page_claim_ids).values_list(
                "id", flat=True
            )
        )

        serializer = ClaimSerializer(
            page_obj.object_list,
            many=True,
            context={
                "request": request,
                "saved_claim_ids": saved_claim_ids,
            },
        )

        return Response(
            {
                "view": view_mode,
                "counts": {
                    "history": history_count,
                    "saved": saved_count,
                },
                "count": paginator.count,
                "page": page_obj.number,
                "page_size": page_size,
                "total_pages": paginator.num_pages,
                "has_next": page_obj.has_next(),
                "has_previous": page_obj.has_previous(),
                "results": serializer.data,
            },
            status=status.HTTP_200_OK,
        )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def toggle_save_claim(request, claim_id):
    """Allows a user to bookmark or un-bookmark a claim for their Personal Hub."""
    try:
        claim = Claim.objects.get(id=claim_id)
    except Claim.DoesNotExist:
        return Response({"error": "Claim not found."}, status=404)

    profile = request.user.profile

    if profile.saved_claims.filter(id=claim.id).exists():
        profile.saved_claims.remove(claim)
        is_saved = False
    else:
        profile.saved_claims.add(claim)
        is_saved = True

    return Response(
        {
            "is_saved": is_saved,
            "saved_count": profile.saved_claims.count(),
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def get_claim_analysis(request, claim_id):
    claim = get_object_or_404(Claim, id=claim_id)
    serializer = ClaimDeepAnalysisSerializer(claim, context={"request": request})
    return Response(serializer.data)


@csrf_exempt
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([FactCheckRateThrottle])
def verify_file(request):
    base64_string = request.data.get("file_data")
    file_name = request.data.get("file_name", "")

    if not base64_string:
        return Response({"error": "No document data provided"}, status=400)

    if "," in base64_string:
        base64_string = base64_string.split(",")[1]

    try:
        # Decode base64 to raw bytes
        file_bytes = base64.b64decode(base64_string)
        file_obj = io.BytesIO(file_bytes)
        extracted_text = ""

        # Extract text based on file extension
        if file_name.lower().endswith(".pdf"):
            reader = PyPDF2.PdfReader(file_obj)
            for page in reader.pages:
                page_text = page.extract_text()
                if page_text:
                    extracted_text += page_text + "\n"

        elif file_name.lower().endswith(".docx") and docx:
            doc = docx.Document(file_obj)
            extracted_text = "\n".join([para.text for para in doc.paragraphs])

        elif file_name.lower().endswith(".txt"):
            extracted_text = file_bytes.decode("utf-8")

        else:
            return Response(
                {"error": "Unsupported file format. Please use PDF, DOCX, or TXT."},
                status=400,
            )

        # Limit text to 5000 characters to protect your Groq/Llama-3 context window
        extracted_text = extracted_text.strip()[:5000]

        if not extracted_text:
            return Response(
                {
                    "error": "Could not extract text. If this is a scanned image PDF, OCR is required."
                },
                status=400,
            )

        # ── Claim Deduplication Pre-Check ──
        fingerprint = compute_fingerprint("TEXT", extracted_text)
        matched_claim = find_matching_claim(
            fingerprint,
            "TEXT",
            context_text=extracted_text,
            allowed_claimability_statuses=(
                Claim.ClaimabilityStatus.PENDING,
                Claim.ClaimabilityStatus.CLAIMABLE,
            ),
        )
        authenticated_user = _authenticated_user_or_none(request)

        if matched_claim and not _should_retry_unresolved_cached_claim(matched_claim):
            _record_authenticated_claim_check(authenticated_user, matched_claim)
            match_result = get_match_result(
                matched_claim,
                triggered_by=authenticated_user,
                record_reuse=True,
                query_text=extracted_text,
            )
            return JsonResponse(
                {
                    "claim_id": str(matched_claim.id),
                    "cached": True,
                    "match": match_result,
                },
                status=200,
            )

        # Save as FILE claim type
        claim = Claim.objects.create(
            claim_type=Claim.ClaimType.FILE,
            url_link=f"Document Input: {file_name}",
            claim_fingerprint=fingerprint,
            claimability_status=Claim.ClaimabilityStatus.PENDING,
            verified_via=Claim.VerificationSource.PENDING,
        )
        _record_authenticated_claim_check(authenticated_user, claim)
        claim_id = claim.id
        verification_run, cancel_token = _prepare_verification_run(
            claim,
            authenticated_user,
        )

        # Send the extracted text to your existing Celery worker
        text_fact_check_process.delay(
            extracted_text, claim_id,
            triggered_by_id=authenticated_user.pk if authenticated_user else None,
            verification_run_id=str(verification_run.pk),
        )

        return JsonResponse(
            {
                "claim_id": str(claim_id),
                "cached": False,
                "cancel_token": cancel_token,
            },
            status=200,
        )

    except Exception as e:
        return Response({"error": f"Failed to process document: {str(e)}"}, status=500)


# Password Reset Request Endpoint
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([PasswordResetRateThrottle])
def request_password_reset(request):
    email = str(request.data.get("email", "")).strip().lower()

    generic_message = (
        "If an account exists for this email, "
        "password reset instructions have been sent."
    )

    if not email:
        return Response(
            {"detail": "Email is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user = User.objects.filter(email__iexact=email).first()

    if user:
        is_password_setup = not user.has_usable_password()
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)

        frontend_url = os.getenv(
            "FRONTEND_URL",
            "http://localhost:5173",
        ).rstrip("/")

        reset_url = f"{frontend_url}/reset-password/{uid}/{token}"

        if is_password_setup:
            subject = "Set your TruthLens password"
            text_body = (
                "We received a request to add a password to your "
                "TruthLens account.\n\n"
                f"Set your password here:\n{reset_url}\n\n"
                "This link is single-use and will expire.\n\n"
                "If you did not request this, you can ignore this email."
            )
        else:
            subject = "Reset your TruthLens password"
            text_body = (
                "We received a request to reset your TruthLens password.\n\n"
                f"Reset your password here:\n{reset_url}\n\n"
                "This link is single-use and will expire.\n\n"
                "If you did not request this, you can ignore this email."
            )

        html_body = render_to_string(
            "emails/password_reset.html",
            {
                "reset_url": reset_url,
                "is_password_setup": is_password_setup,
            },
        )

        email_message = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[user.email],
        )

        email_message.attach_alternative(
            html_body,
            "text/html",
        )

        try:
            email_message.send(fail_silently=False)

        except Exception as error:
            logger.exception("Failed to deliver password reset email.")

    return Response(
        {"detail": generic_message},
        status=status.HTTP_200_OK,
    )


# Password Reset Confirmation Endpoint
@api_view(["POST"])
@permission_classes([AllowAny])
def confirm_password_reset(request):
    uid = request.data.get("uid")
    token = request.data.get("token")
    new_password = request.data.get("new_password")
    confirm_password = request.data.get("confirm_password")

    if not all([uid, token, new_password, confirm_password]):
        return Response(
            {"detail": "All fields are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if new_password != confirm_password:
        return Response(
            {"detail": "Passwords do not match."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        user_id = force_str(urlsafe_base64_decode(uid))
        user = User.objects.get(pk=user_id)

    except (TypeError, ValueError, OverflowError, User.DoesNotExist) as error:
        return Response(
            {"detail": "This password reset link is invalid or has expired."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    token_is_valid = default_token_generator.check_token(user, token)

    if not token_is_valid:
        return Response(
            {"detail": "This password reset link is invalid or has expired."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not default_token_generator.check_token(user, token):
        return Response(
            {"detail": "This password reset link is invalid or has expired."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        validate_password(new_password, user=user)
    except DjangoValidationError as error:
        return Response(
            {"detail": error.messages},
            status=status.HTTP_400_BAD_REQUEST,
        )

    user.set_password(new_password)
    user.save(update_fields=["password"])

    return Response(
        {"detail": "Your password has been reset successfully."},
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def complete_onboarding(request):
    profile = request.user.profile

    if not profile.has_completed_onboarding:
        profile.has_completed_onboarding = True
        profile.save(update_fields=["has_completed_onboarding"])

    return Response(
        {
            "has_completed_onboarding": True,
        },
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([PublicPartnerRateThrottle])
def public_partner_directory(request):
    query_serializer = PublicPartnerDirectoryQuerySerializer(
        data=request.query_params,
    )

    query_serializer.is_valid(
        raise_exception=True,
    )

    search = query_serializer.validated_data.get("search", "")
    organization_type = query_serializer.validated_data.get("type", "")
    cached_payload = get_public_partner_directory_payload(
        search=search,
        organization_type=organization_type,
    )
    if cached_payload is not None:
        return Response(cached_payload, status=status.HTTP_200_OK)

    organizations = get_public_partner_directory(
        search=search,
        organization_type=organization_type,
    )

    serializer = PublicPartnerSummarySerializer(
        organizations,
        many=True,
    )
    payload = {
        "count": organizations.count(),
        "results": serializer.data,
    }
    set_public_partner_directory_payload(
        payload,
        search=search,
        organization_type=organization_type,
    )

    return Response(
        payload,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([PublicPartnerRateThrottle])
def public_partner_detail(
    request,
    slug,
):
    organization = get_public_partner_by_slug(slug)

    if organization is None:
        raise NotFound()

    return Response(
        PublicPartnerDetailSerializer(
            organization,
            context={"request": request},
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def toggle_public_partner_follow_view(request, slug):
    if not can_participate_in_community(request.user):
        raise PermissionDenied(
            "Platform staff identities do not participate in Community social activity."
        )

    try:
        result = toggle_public_partner_follow(
            slug=slug,
            user=request.user,
        )
    except PublicPartnerFollowUnavailable as error:
        raise NotFound() from error
    except PublicPartnerFollowRestricted as error:
        restriction = community_contribution_restriction_payload(
            request.user
        )
        raise PermissionDenied(
            restriction
            or {
                "code": "COMMUNITY_CONTRIBUTION_RESTRICTED",
                "detail": str(error),
                "restriction_ends_at": None,
                "standing_url": "/dashboard#community-standing",
            }
        ) from error

    return Response(
        result,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([PublicPartnerRateThrottle])
def public_partner_fact_checks(request, slug):
    query_serializer = PublicFactCheckQuerySerializer(data=request.query_params)
    query_serializer.is_valid(raise_exception=True)

    organization = get_publication_organization_by_slug(slug)
    if organization is None:
        raise NotFound()

    limit = query_serializer.validated_data["limit"]
    offset = query_serializer.validated_data["offset"]
    cached_payload = get_public_fact_check_collection_payload(
        organization_id=organization.id,
        limit=limit,
        offset=offset,
    )
    if cached_payload is not None:
        return Response(cached_payload, status=status.HTTP_200_OK)

    result = list_public_partner_fact_checks(
        organization=organization,
        limit=limit,
        offset=offset,
    )
    payload = PublicFactCheckPageSerializer(result).data
    set_public_fact_check_collection_payload(
        payload,
        organization_id=organization.id,
        limit=limit,
        offset=offset,
    )
    return Response(
        payload,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([PublicPartnerRateThrottle])
def public_partner_fact_check_detail(request, slug, publication_id):
    organization = get_publication_organization_by_slug(slug)
    if organization is None:
        raise NotFound()

    cached_payload = get_public_fact_check_detail_payload(
        organization_id=organization.id,
        publication_id=publication_id,
    )
    if cached_payload is not None:
        return Response(cached_payload, status=status.HTTP_200_OK)

    try:
        result = get_public_partner_fact_check_detail(
            organization=organization,
            publication_id=publication_id,
        )
    except PublicPublicationNotFound as error:
        raise NotFound() from error
    payload = PublicFactCheckDetailSerializer(result).data
    set_public_fact_check_detail_payload(
        payload,
        organization_id=organization.id,
        publication_id=publication_id,
    )
    return Response(
        payload,
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([PublicReachRateThrottle])
def public_reach_events(request):
    serializer = PublicReachRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    payload = serializer.validated_data
    publication_id = payload.get("publication_id")
    organization = (
        get_publication_organization_by_slug(payload["organization_slug"])
        if publication_id is not None
        else get_public_partner_by_slug(payload["organization_slug"])
    )
    if organization is None:
        raise NotFound()
    fact_check = None
    if publication_id is not None:
        fact_check = OfficialFactCheck.objects.filter(
            pk=publication_id,
            organization=organization,
        ).first()
        if fact_check is None:
            raise NotFound()
    try:
        _, created = record_public_reach_event(
            client_event_id=payload["client_event_id"],
            event_type=payload["event_type"],
            source_surface=payload["source_surface"],
            organization=organization,
            fact_check=fact_check,
        )
    except PublicReachTargetNotFound as error:
        raise NotFound() from error
    except PublicReachConflict:
        return Response(
            {"detail": "Conflicting client_event_id."}, status=status.HTTP_409_CONFLICT
        )
    except InvalidPublicReach:
        return Response(
            {"detail": "Invalid reach event."}, status=status.HTTP_400_BAD_REQUEST
        )
    return Response(
        {"recorded": True},
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


def _organization_public_profile_error_response(error):
    if isinstance(
        error,
        OrganizationPublicProfileAuthorizationError,
    ):
        return Response(
            {
                "detail": str(error),
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    if isinstance(
        error,
        InvalidOrganizationPublicProfileChanges,
    ):
        return Response(
            {
                "detail": str(error),
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    return Response(
        {
            "detail": str(error),
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(
    [
        "GET",
        "PATCH",
    ]
)
@permission_classes([IsAuthenticated])
def organization_public_profile(
    request,
    organization_id,
):
    organization = get_object_or_404(
        Organization,
        id=organization_id,
    )

    try:
        ensure_can_manage_organization_public_profile(
            organization=organization,
            actor=request.user,
        )

    except OrganizationPublicProfileAuthorizationError as error:
        return _organization_public_profile_error_response(error)

    if request.method == "PATCH":
        update_serializer = OrganizationPublicProfileUpdateSerializer(
            data=request.data,
            partial=True,
        )

        update_serializer.is_valid(
            raise_exception=True,
        )

        try:
            organization = update_organization_public_profile(
                organization=organization,
                actor=request.user,
                changes=update_serializer.validated_data,
            )

        except (
            OrganizationPublicProfileAuthorizationError,
            InvalidOrganizationPublicProfileChanges,
        ) as error:
            return _organization_public_profile_error_response(error)

    return Response(
        OrganizationPublicProfileAdminSerializer(
            organization,
        ).data,
        status=status.HTTP_200_OK,
    )


def _organization_logo_error_response(error):
    if isinstance(
        error,
        OrganizationPublicProfileAuthorizationError,
    ):
        return _organization_public_profile_error_response(error)

    if isinstance(
        error,
        OrganizationLogoStorageError,
    ):
        return Response(
            {
                "detail": str(error),
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    return Response(
        {
            "detail": str(error),
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(
    [
        "POST",
        "DELETE",
    ]
)
@permission_classes([IsAuthenticated])
@parser_classes(
    [
        MultiPartParser,
        FormParser,
    ]
)
def organization_public_profile_logo(
    request,
    organization_id,
):
    organization = get_object_or_404(
        Organization,
        id=organization_id,
    )

    try:
        ensure_can_manage_organization_public_profile(
            organization=organization,
            actor=request.user,
        )

    except OrganizationPublicProfileAuthorizationError as error:
        return _organization_logo_error_response(error)

    if request.method == "POST":
        upload_serializer = OrganizationLogoUploadSerializer(
            data=request.data,
        )
        upload_serializer.is_valid(
            raise_exception=True,
        )

        try:
            organization = upload_organization_logo(
                organization=organization,
                actor=request.user,
                uploaded_file=upload_serializer.validated_data["logo"],
            )

        except (
            OrganizationPublicProfileAuthorizationError,
            OrganizationLogoStorageError,
            OrganizationLogoValidationError,
        ) as error:
            return _organization_logo_error_response(error)

    else:
        try:
            organization = remove_organization_logo(
                organization=organization,
                actor=request.user,
            )

        except (
            OrganizationPublicProfileAuthorizationError,
            OrganizationLogoStorageError,
        ) as error:
            return _organization_logo_error_response(error)

    return Response(
        OrganizationPublicProfileAdminSerializer(
            organization,
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(
    [
        "GET",
        "POST",
    ]
)
@permission_classes([IsAuthenticated])
def organization_invitations(
    request,
    organization_id,
):
    organization = _get_managed_organization(
        request,
        organization_id,
    )

    if request.method == "GET":
        try:
            invitations = get_organization_invitations(
                organization=organization,
                actor=request.user,
            )

        except OrganizationInvitationError as error:
            return _organization_invitation_error_response(
                error,
            )

        serializer = OrganizationInvitationAdminSerializer(
            invitations,
            many=True,
        )

        return Response(
            {
                "organization": {
                    "id": str(organization.id),
                    "name": (organization.name),
                    "slug": (organization.slug),
                },
                "count": (invitations.count()),
                "summary": {
                    "pending": (
                        invitations.filter(
                            status=(OrganizationInvitation.Status.PENDING),
                        ).count()
                    ),
                    "accepted": (
                        invitations.filter(
                            status=(OrganizationInvitation.Status.ACCEPTED),
                        ).count()
                    ),
                    "cancelled": (
                        invitations.filter(
                            status=(OrganizationInvitation.Status.CANCELLED),
                        ).count()
                    ),
                    "expired": (
                        invitations.filter(
                            status=(OrganizationInvitation.Status.EXPIRED),
                        ).count()
                    ),
                },
                "results": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    serializer = OrganizationInvitationCreateSerializer(
        data=request.data,
    )

    serializer.is_valid(
        raise_exception=True,
    )

    try:
        invitation = create_and_send_organization_invitation(
            organization=organization,
            email=(serializer.validated_data["email"]),
            invited_role=(serializer.validated_data["invited_role"]),
            actor=request.user,
        )

    except OrganizationInvitationError as error:
        return _organization_invitation_error_response(
            error,
        )

    return Response(
        OrganizationInvitationAdminSerializer(
            invitation,
        ).data,
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def organization_invitation_resend(
    request,
    organization_id,
    invitation_id,
):
    organization = _get_managed_organization(
        request,
        organization_id,
    )

    invitation = get_object_or_404(
        OrganizationInvitation.objects.select_related(
            "organization",
            "invited_by",
        ),
        id=invitation_id,
        organization=organization,
    )

    try:
        invitation = resend_organization_invitation(
            invitation=invitation,
            actor=request.user,
        )

    except OrganizationInvitationError as error:
        return _organization_invitation_error_response(
            error,
        )

    return Response(
        OrganizationInvitationAdminSerializer(
            invitation,
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def organization_invitation_cancel(
    request,
    organization_id,
    invitation_id,
):
    organization = _get_managed_organization(
        request,
        organization_id,
    )

    invitation = get_object_or_404(
        OrganizationInvitation.objects.select_related(
            "organization",
            "invited_by",
            "cancelled_by",
        ),
        id=invitation_id,
        organization=organization,
    )

    try:
        invitation = cancel_organization_invitation(
            invitation=invitation,
            actor=request.user,
        )

    except OrganizationInvitationError as error:
        return _organization_invitation_error_response(
            error,
        )

    return Response(
        OrganizationInvitationAdminSerializer(
            invitation,
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def organization_members(
    request,
    organization_id,
):
    """
    Return the current administrative roster for
    one organization.

    Only users with MANAGE_ORGANIZATION for the
    requested organization may access the roster.

    LEFT memberships are historical relationships
    and are intentionally excluded from the current
    administrative roster.
    """

    organization = get_object_or_404(
        Organization,
        id=organization_id,
    )

    if not has_capability(
        request.user,
        PartnerCapability.MANAGE_ORGANIZATION,
        organization=organization,
    ):
        return Response(
            {
                "detail": (
                    "You do not have permission " "to manage this organization."
                ),
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    memberships = (
        OrganizationMembership.objects.filter(
            organization=organization,
        )
        .exclude(
            status=(OrganizationMembership.Status.LEFT),
        )
        .select_related(
            "user",
            "approved_by",
        )
        .order_by(
            "user__username",
            "id",
        )
    )

    serializer = OrganizationMembershipAdminSerializer(
        memberships,
        many=True,
    )

    return Response(
        {
            "organization": {
                "id": str(organization.id),
                "name": organization.name,
                "slug": organization.slug,
            },
            "count": memberships.count(),
            "summary": {
                "active": memberships.filter(
                    status=(OrganizationMembership.Status.ACTIVE),
                ).count(),
                "pending": memberships.filter(
                    status=(OrganizationMembership.Status.PENDING),
                ).count(),
                "suspended": memberships.filter(
                    status=(OrganizationMembership.Status.SUSPENDED),
                ).count(),
            },
            "results": serializer.data,
        },
        status=status.HTTP_200_OK,
    )


def _get_managed_organization(
    request,
    organization_id,
):
    organization = get_object_or_404(
        Organization,
        id=organization_id,
    )

    if not has_capability(
        request.user,
        PartnerCapability.MANAGE_ORGANIZATION,
        organization=organization,
    ):
        raise PermissionDenied(
            "You do not have permission " "to manage this organization."
        )

    return organization


def _organization_membership_error_response(
    error,
):
    if isinstance(
        error,
        OrganizationMembershipNotFound,
    ):
        return Response(
            {
                "detail": str(error),
            },
            status=status.HTTP_404_NOT_FOUND,
        )

    if isinstance(
        error,
        OrganizationMembershipAuthorizationError,
    ):
        return Response(
            {
                "detail": str(error),
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    if isinstance(
        error,
        OrganizationMembershipConflict,
    ):
        return Response(
            {
                "detail": str(error),
            },
            status=status.HTTP_409_CONFLICT,
        )

    if isinstance(
        error,
        InvalidOrganizationMembershipRole,
    ):
        return Response(
            {
                "detail": str(error),
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    return Response(
        {
            "detail": str(error),
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def organization_invitation_detail(
    request,
    token,
):
    try:
        invitation = get_organization_invitation_by_token(token)

    except OrganizationInvitationError as error:
        return _organization_invitation_error_response(
            error,
        )

    return Response(
        OrganizationInvitationPublicSerializer(
            invitation,
            context={
                "request": request,
            },
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def organization_invitation_accept(
    request,
    token,
):
    try:
        result = accept_organization_invitation(
            raw_token=token,
            actor=request.user,
        )

    except OrganizationInvitationError as error:
        return _organization_invitation_error_response(
            error,
        )

    invitation = result["invitation"]
    membership = result["membership"]

    return Response(
        {
            "invitation": (
                OrganizationInvitationPublicSerializer(
                    invitation,
                    context={
                        "request": request,
                    },
                ).data
            ),
            "membership": {
                "id": str(membership.id),
                "organization": {
                    "id": str(membership.organization.id),
                    "name": (membership.organization.name),
                    "slug": (membership.organization.slug),
                },
                "role": membership.role,
                "status": membership.status,
            },
        },
        status=status.HTTP_200_OK,
    )


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def organization_membership_role_update(
    request,
    organization_id,
    membership_id,
):
    organization = _get_managed_organization(
        request,
        organization_id,
    )

    serializer = OrganizationMembershipRoleUpdateSerializer(
        data=request.data,
    )

    serializer.is_valid(
        raise_exception=True,
    )

    try:
        membership = change_organization_membership_role(
            organization=organization,
            membership_id=membership_id,
            role=serializer.validated_data["role"],
            actor=request.user,
        )

    except OrganizationMembershipManagementError as error:
        return _organization_membership_error_response(
            error,
        )

    return Response(
        OrganizationMembershipAdminSerializer(
            membership,
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def organization_membership_suspend(
    request,
    organization_id,
    membership_id,
):
    organization = _get_managed_organization(
        request,
        organization_id,
    )

    try:
        membership = suspend_organization_membership(
            organization=organization,
            membership_id=membership_id,
            actor=request.user,
        )

    except OrganizationMembershipManagementError as error:
        return _organization_membership_error_response(
            error,
        )

    return Response(
        OrganizationMembershipAdminSerializer(
            membership,
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def organization_membership_restore(
    request,
    organization_id,
    membership_id,
):
    organization = _get_managed_organization(
        request,
        organization_id,
    )

    try:
        membership = restore_organization_membership(
            organization=organization,
            membership_id=membership_id,
            actor=request.user,
        )

    except OrganizationMembershipManagementError as error:
        return _organization_membership_error_response(
            error,
        )

    return Response(
        OrganizationMembershipAdminSerializer(
            membership,
        ).data,
        status=status.HTTP_200_OK,
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def organization_membership_remove(
    request,
    organization_id,
    membership_id,
):
    organization = _get_managed_organization(
        request,
        organization_id,
    )

    try:
        membership = remove_organization_membership(
            organization=organization,
            membership_id=membership_id,
            actor=request.user,
        )

    except OrganizationMembershipManagementError as error:
        return _organization_membership_error_response(
            error,
        )

    return Response(
        OrganizationMembershipAdminSerializer(
            membership,
        ).data,
        status=status.HTTP_200_OK,
    )
