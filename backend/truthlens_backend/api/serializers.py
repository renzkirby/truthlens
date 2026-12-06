from collections.abc import Mapping

from rest_framework import serializers
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.validators import URLValidator
from django.db import transaction
from django.utils.dateparse import parse_datetime
from django.utils import timezone as django_timezone
from datetime import timezone as datetime_timezone
from .models import (
    Notification,
    Claim,
    Thread,
    UserProfile,
    EvidenceReviewDecision,
    EvidenceSubmission,
    Vote,
    ThreadComment,
    CommunityReport,
    ModerationEvent,
    AdjudicationDecision,
    ModerationCase,
    OfficialFactCheck,
    OfficialFactCheckSource,
    VerificationAssignment,
    Organization,
    OrganizationMembership,
    OrganizationInvitation,
    AccountabilityEvent,
    CommunitySafetyReconsideration,
)
from .accountability_query_service import (
    AccountabilityDomain,
    DOMAIN_LABELS as ACCOUNTABILITY_DOMAIN_LABELS,
    DOMAIN_RESOURCES as ACCOUNTABILITY_DOMAIN_RESOURCES,
    ORGANIZATION_ACTIONS,
    ORGANIZATION_DOMAINS,
    SAFETY_ACTIONS,
)
from .services import validate_public_url, check_url_threat_reputation
from .url_safety import normalize_url_safety_result, url_safety_is_known_threat
from .trust_service import calculate_trust_components
from django.contrib.auth.password_validation import validate_password
import json, ast
from .organization_service import (
    get_workspace_access_context,
)
from .management_permissions import can_access_management_console
from .platform_identity_service import (
    exclude_platform_staff_identities,
    get_community_identity_context,
    is_platform_staff_identity,
)
from .organization_invitation_service import (
    get_invitation_role_label,
)
from .organization_public_presence_service import (
    is_public_partner_eligible,
)
from .organization_public_affiliation_service import (
    get_public_partner_affiliations,
)
from .organization_member_identity_service import get_partner_professional_identity
from .verification_domain_policy import VERIFICATION_DOMAINS
from .public_publication_query_service import (
    PublicPublicationNotFound,
    get_public_partner_fact_check_detail,
)
from .profile_avatar_service import (
    ProfileAvatarValidationError,
    validate_profile_avatar_data_url,
)
from .moderation_service import ACTIVE_CASE_STATUSES
from .community_safety_target_service import target_excerpt, target_owner
from .community_policy import (
    COMMUNITY_VIOLATION_CHOICES,
    community_policy_payload,
    community_policy_supports_account_enforcement,
)
from .adjudication_provenance import (
    AdjudicationProvenance,
    get_adjudication_decision_provenance,
    get_claim_adjudication_provenance,
)
from .verification.confidence_report import build_confidence_report
from .rich_text_schema import (
    PROFILE_COMMENT,
    PROFILE_DISCUSSION,
    PROFILE_EVIDENCE,
    PROFILE_PUBLICATION,
    RichTextSchemaError,
    normalize_rich_text_with_plain,
)


HUMAN_VERDICT_CHOICES = (
    (AdjudicationDecision.Verdict.FACT, "Fact"),
    (AdjudicationDecision.Verdict.FAKE, "Fake"),
    (AdjudicationDecision.Verdict.MISLEADING, "Misleading"),
    (AdjudicationDecision.Verdict.SATIRE, "Satire"),
)


def _apply_rich_text_projection(
    serializer,
    attrs,
    *,
    rich_field,
    plain_field,
    profile,
):
    if rich_field in attrs:
        rich_value = attrs[rich_field]
        if rich_value is None:
            attrs[rich_field] = None
            if plain_field not in attrs and serializer.instance is None:
                attrs[plain_field] = ""
            return attrs
        try:
            normalized, plain = normalize_rich_text_with_plain(
                rich_value,
                profile=profile,
            )
        except RichTextSchemaError as error:
            raise serializers.ValidationError(
                {rich_field: str(error)}
            ) from error

        if plain_field in attrs and (attrs[plain_field] or "").strip() != plain:
            raise serializers.ValidationError(
                {
                    plain_field: (
                        "Plain text must match the server projection of the "
                        "rich-text document."
                    )
                }
            )
        attrs[rich_field] = normalized
        attrs[plain_field] = plain
        return attrs

    if serializer.instance is not None and plain_field in attrs:
        attrs[rich_field] = None
    return attrs


class NotificationSerializer(serializers.ModelSerializer):
    category = serializers.SerializerMethodField()
    priority = serializers.SerializerMethodField()
    destination = serializers.SerializerMethodField()
    actor = serializers.SerializerMethodField()
    organization = serializers.SerializerMethodField()
    is_read = serializers.BooleanField(read_only=True)

    class Meta:
        model = Notification
        fields = (
            "id", "notification_type", "category", "priority", "title", "message",
            "actor", "organization", "target_type", "target_id", "destination",
            "is_read", "read_at", "created_at",
        )
        read_only_fields = fields

    def get_category(self, obj):
        from .notification_service import NOTIFICATION_METADATA
        return NOTIFICATION_METADATA[obj.notification_type][0]

    def get_priority(self, obj):
        from .notification_service import NOTIFICATION_METADATA
        return NOTIFICATION_METADATA[obj.notification_type][1]

    def get_destination(self, obj):
        from .notification_service import notification_destination
        return notification_destination(obj)

    def get_actor(self, obj):
        if not obj.actor_id:
            return None
        try:
            avatar_url = obj.actor.profile.avatar_url
        except UserProfile.DoesNotExist:
            avatar_url = None
        return {
            "id": obj.actor_id,
            "username": obj.actor.username,
            "avatar_url": avatar_url,
        }

    def get_organization(self, obj):
        return {"id": str(obj.organization_id), "name": obj.organization.name} if obj.organization_id else None


class PublicPartnerAffiliationsField(serializers.Field):
    def to_representation(self, user):
        return get_public_partner_affiliations(user)


def _public_trust_score(user):
    if is_platform_staff_identity(user) or get_partner_professional_identity(user):
        return None
    return user.profile.trust_score


class PublicIdentityProfileSerializer(serializers.ModelSerializer):
    trust_score = serializers.SerializerMethodField()
    role = serializers.CharField(source="profile.role", read_only=True)
    avatar_url = serializers.CharField(source="profile.avatar_url", read_only=True)
    bio = serializers.CharField(source="profile.bio", read_only=True)
    followers_count = serializers.SerializerMethodField()
    following_count = serializers.SerializerMethodField()
    is_following = serializers.SerializerMethodField()
    partner_affiliations = PublicPartnerAffiliationsField(
        source="*",
        read_only=True,
    )

    def get_trust_score(self, obj):
        return _public_trust_score(obj)

    def get_followers_count(self, obj):
        return exclude_platform_staff_identities(
            obj.profile.followers.select_related("profile")
        ).count()

    def get_following_count(self, obj):
        return exclude_platform_staff_identities(
            obj.following_profiles.select_related("user"),
            "user",
        ).count()

    def get_is_following(self, obj):
        request = self.context.get("request")
        if request and request.user and request.user.is_authenticated:
            if is_platform_staff_identity(request.user):
                return False
            return obj.profile.followers.filter(id=request.user.id).exists()
        return False

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "trust_score",
            "role",
            "avatar_url",
            "bio",
            "date_joined",
            "followers_count",
            "following_count",
            "is_following",
            "partner_affiliations",
        ]


class CommunityUserIdentitySerializer(serializers.ModelSerializer):
    trust_score = serializers.SerializerMethodField()
    role = serializers.CharField(source="profile.role", read_only=True)
    avatar_url = serializers.CharField(source="profile.avatar_url", read_only=True)
    partner_affiliations = PublicPartnerAffiliationsField(
        source="*",
        read_only=True,
    )

    def get_trust_score(self, obj):
        return _public_trust_score(obj)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "avatar_url",
            "role",
            "trust_score",
            "partner_affiliations",
        ]
        read_only_fields = fields


class PublicProfileClaimSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Claim
        fields = ["id", "claim_type", "context_text"]
        read_only_fields = fields


class PublicUserThreadSerializer(serializers.ModelSerializer):
    claim = PublicProfileClaimSummarySerializer(read_only=True)
    evidence_count = serializers.IntegerField(read_only=True)
    comment_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Thread
        fields = [
            "id",
            "claim",
            "caption",
            "status",
            "escalation_reason",
            "created_at",
            "evidence_count",
            "comment_count",
        ]


class PublicThreadSummarySerializer(serializers.ModelSerializer):
    claim_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = Thread
        fields = ["id", "claim_id", "caption", "status", "created_at"]


class PublicProfileThreadSummarySerializer(serializers.ModelSerializer):
    claim = PublicProfileClaimSummarySerializer(read_only=True)

    class Meta:
        model = Thread
        fields = ["id", "caption", "status", "created_at", "claim"]
        read_only_fields = fields


class PublicUserEvidenceSerializer(serializers.ModelSerializer):
    activity_type = serializers.CharField(default="EVIDENCE", read_only=True)
    activity_at = serializers.DateTimeField(source="submitted_at", read_only=True)
    thread = PublicProfileThreadSummarySerializer(read_only=True)

    class Meta:
        model = EvidenceSubmission
        fields = [
            "id",
            "activity_type",
            "activity_at",
            "evidence_caption",
            "evidence_url",
            "evidence_type",
            "evidence_verdict",
            "evidence_status",
            "thread",
        ]


class PublicUserCommentSerializer(serializers.ModelSerializer):
    activity_type = serializers.CharField(default="COMMENT", read_only=True)
    activity_at = serializers.DateTimeField(source="commented_at", read_only=True)
    thread = PublicProfileThreadSummarySerializer(read_only=True)
    safety_removed = serializers.SerializerMethodField()

    def get_safety_removed(self, obj):
        return obj.safety_removed_at is not None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.safety_removed_at is not None:
            data["comment_text"] = ""
        return data

    class Meta:
        model = ThreadComment
        fields = [
            "id",
            "activity_type",
            "activity_at",
            "comment_text",
            "thread",
            "safety_removed",
        ]


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True,
        validators=[validate_password],
    )

    class Meta:
        model = User
        fields = ["username", "email", "password"]

    def validate_username(self, value):
        value = value.strip()

        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("This username is already taken.")

        return value

    def validate_email(self, value):
        value = value.strip().lower()

        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )

        return value

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class UserSerializer(serializers.ModelSerializer):
    trust_score = serializers.SerializerMethodField()
    is_email_verified = serializers.BooleanField(
        source="profile.is_email_verified", read_only=True
    )
    has_completed_onboarding = serializers.BooleanField(
        source="profile.has_completed_onboarding",
        read_only=True,
    )
    date_joined = serializers.DateTimeField(read_only=True)
    role = serializers.CharField(source="profile.role", read_only=True)
    organization_name = serializers.CharField(
        source="profile.organization_name", read_only=True
    )
    followers_count = serializers.SerializerMethodField()
    following_count = serializers.SerializerMethodField()
    is_following = serializers.SerializerMethodField()
    avatar_url = serializers.CharField(source="profile.avatar_url", read_only=True)
    bio = serializers.CharField(source="profile.bio", read_only=True)

    def get_trust_score(self, obj):
        if is_platform_staff_identity(obj):
            return None
        return obj.profile.trust_score

    def get_followers_count(self, obj):
        if is_platform_staff_identity(obj):
            return 0
        return exclude_platform_staff_identities(
            obj.profile.followers.select_related("profile")
        ).count()

    def get_following_count(self, obj):
        if is_platform_staff_identity(obj):
            return 0
        return exclude_platform_staff_identities(
            obj.following_profiles.select_related("user"),
            "user",
        ).count()

    def get_is_following(self, obj):
        request = self.context.get("request")
        if is_platform_staff_identity(obj):
            return False
        if request and request.user.is_authenticated:
            if is_platform_staff_identity(request.user):
                return False
            return obj.profile.followers.filter(id=request.user.id).exists()
        return False

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "trust_score",
            "is_email_verified",
            "has_completed_onboarding",
            "date_joined",
            "role",
            "organization_name",
            "followers_count",
            "following_count",
            "is_following",
            "avatar_url",
            "bio",
        ]


class PublicUserSearchSerializer(serializers.ModelSerializer):
    trust_score = serializers.SerializerMethodField()
    role = serializers.CharField(source="profile.role", read_only=True)
    avatar_url = serializers.CharField(source="profile.avatar_url", read_only=True)
    bio = serializers.CharField(source="profile.bio", read_only=True)
    followers_count = serializers.SerializerMethodField()
    partner_affiliations = PublicPartnerAffiliationsField(
        source="*",
        read_only=True,
    )

    def get_followers_count(self, obj):
        return exclude_platform_staff_identities(
            obj.profile.followers.select_related("profile")
        ).count()

    def get_trust_score(self, obj):
        return _public_trust_score(obj)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "trust_score",
            "role",
            "avatar_url",
            "bio",
            "followers_count",
            "partner_affiliations",
        ]


class UserWithTrustBreakdownSerializer(UserSerializer):
    trust_breakdown = serializers.SerializerMethodField()

    def get_trust_breakdown(self, obj):
        if is_platform_staff_identity(obj):
            return None
        return calculate_trust_components(obj)

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ["trust_breakdown"]


class CurrentUserSerializer(UserWithTrustBreakdownSerializer):
    workspace = serializers.SerializerMethodField()
    management_console = serializers.SerializerMethodField()
    community_identity = serializers.SerializerMethodField()
    auth_methods = serializers.SerializerMethodField()
    partner_affiliations = PublicPartnerAffiliationsField(
        source="*",
        read_only=True,
    )

    def get_workspace(self, obj):
        return get_workspace_access_context(obj)

    def get_management_console(self, obj):
        return {"can_access": can_access_management_console(obj)}

    def get_community_identity(self, obj):
        return get_community_identity_context(obj)

    def get_auth_methods(self, obj):
        methods = []

        if obj.has_usable_password():
            methods.append("password")

        social_providers = obj.socialaccount_set.values_list("provider", flat=True)
        methods.extend(sorted(set(social_providers)))

        return methods

    class Meta(UserWithTrustBreakdownSerializer.Meta):
        fields = UserWithTrustBreakdownSerializer.Meta.fields + [
            "workspace",
            "management_console",
            "community_identity",
            "auth_methods",
            "partner_affiliations",
        ]


class ProfileUpdateSerializer(serializers.Serializer):
    ALLOWED_FIELDS = {"username", "bio", "avatar_base64"}

    username = serializers.CharField(
        required=False,
        allow_blank=False,
        max_length=User._meta.get_field("username").max_length,
        trim_whitespace=True,
        validators=[UnicodeUsernameValidator()],
    )
    bio = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        trim_whitespace=False,
    )
    avatar_base64 = serializers.CharField(
        required=False,
        allow_blank=False,
        trim_whitespace=False,
        write_only=True,
    )

    def to_internal_value(self, data):
        if not isinstance(data, Mapping):
            raise serializers.ValidationError(
                {"detail": "Profile updates must be submitted as an object."}
            )

        unsupported_fields = set(data) - self.ALLOWED_FIELDS
        if unsupported_fields:
            errors = {}
            for field_name in sorted(unsupported_fields):
                if field_name == "email":
                    errors[field_name] = [
                        "Email cannot be changed through profile updates."
                    ]
                else:
                    errors[field_name] = ["This profile field is not supported."]
            raise serializers.ValidationError(errors)

        return super().to_internal_value(data)

    def validate_username(self, value):
        user = self.instance
        duplicate_exists = (
            User.objects.filter(username__iexact=value)
            .exclude(pk=user.pk)
            .exists()
        )
        if duplicate_exists:
            raise serializers.ValidationError("This username is already taken.")
        return value

    def validate_avatar_base64(self, value):
        try:
            return validate_profile_avatar_data_url(value)
        except ProfileAvatarValidationError as error:
            raise serializers.ValidationError(str(error)) from error

    def update(self, instance, validated_data):
        profile = instance.profile
        avatar_url = validated_data.pop("avatar_url", None)
        user_update_fields = []
        profile_update_fields = []

        if "username" in validated_data:
            instance.username = validated_data["username"]
            user_update_fields.append("username")

        if "bio" in validated_data:
            profile.bio = validated_data["bio"]
            profile_update_fields.append("bio")

        if avatar_url is not None:
            profile.avatar_url = avatar_url
            profile_update_fields.append("avatar_url")

        with transaction.atomic():
            if user_update_fields:
                instance.save(update_fields=user_update_fields)
            if profile_update_fields:
                profile.save(update_fields=profile_update_fields)

        return instance


class UserProfileSerializer(serializers.ModelSerializer):
    trust_score = serializers.FloatField(read_only=True)
    role = serializers.CharField(read_only=True)

    class Meta:
        model = UserProfile
        fields = [
            "id",
            "user",
            "trust_score",
            "bio",
            "is_email_verified",
            "role",
            "organization_name",
        ]
        read_only_fields = ["id", "user", "trust_score", "is_email_verified", "role"]


def get_canonical_claim_source_url(claim):
    def extract_url(value):
        if not value:
            return None

        if isinstance(value, dict):
            url = value.get("url")
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                return url
            return None

        if not isinstance(value, str):
            return None

        value = value.strip()

        if value.startswith(("http://", "https://")):
            return value

        if value.startswith("{"):
            parsed = None

            try:
                parsed = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                pass

            if parsed is None:
                try:
                    parsed = ast.literal_eval(value)
                except (ValueError, SyntaxError):
                    pass

            if isinstance(parsed, dict):
                url = parsed.get("url")

                if isinstance(url, str) and url.startswith(("http://", "https://")):
                    return url

        return None

    if claim.claim_type == Claim.ClaimType.URL:
        url = extract_url(claim.url_link)
        if url:
            return url

    url = extract_url(claim.source_link)
    if url:
        return url

    url = extract_url(claim.top_verdict_source)
    if url:
        return url

    if claim.ai_sources:
        for source in claim.ai_sources:
            url = extract_url(source)
            if url:
                return url

    return None


class ClaimSerializer(serializers.ModelSerializer):
    final_verdict = serializers.SerializerMethodField()
    effective_verdict = serializers.SerializerMethodField()
    has_moderator_verdict = serializers.SerializerMethodField()
    verified_evidence_count = serializers.SerializerMethodField()
    moderator_verdict_info = serializers.SerializerMethodField()
    canonical_source_url = serializers.SerializerMethodField()
    activity_at = serializers.SerializerMethodField()
    is_saved = serializers.SerializerMethodField()

    def get_is_saved(self, obj):
        saved_claim_ids = self.context.get("saved_claim_ids")

        if saved_claim_ids is not None:
            return obj.id in saved_claim_ids

        request = self.context.get("request")

        if request and request.user and request.user.is_authenticated:
            return request.user.profile.saved_claims.filter(id=obj.id).exists()

        return False

    def get_activity_at(self, obj):
        activity_at = getattr(
            obj,
            "activity_at",
            None,
        )

        return activity_at or obj.last_updated

    def get_canonical_source_url(self, obj):
        return get_canonical_claim_source_url(obj)

    def _get_adjudication_provenance(self, obj):
        cache = getattr(self, "_adjudication_provenance_cache", None)

        if cache is None:
            cache = {}
            self._adjudication_provenance_cache = cache

        if obj.pk not in cache:
            cache[obj.pk] = get_claim_adjudication_provenance(obj)

        return cache[obj.pk]

    def get_final_verdict(self, obj):
        return self._get_adjudication_provenance(obj)["verdict"]

    def get_effective_verdict(self, obj):
        return self.get_final_verdict(obj) or obj.ai_verdict

    def get_has_moderator_verdict(self, obj):
        """Return whether the current verdict has attributable human provenance."""
        return self._get_adjudication_provenance(obj)["is_attributable"]

    def get_verified_evidence_count(self, obj):
        """Get count of verified evidence for this claim"""
        from .models import EvidenceSubmission

        return EvidenceSubmission.objects.filter(
            thread__claim=obj, evidence_status="VERIFIED"
        ).count()

    def get_moderator_verdict_info(self, obj):
        """Return only a verdict backed by attributable adjudication provenance."""
        provenance = self._get_adjudication_provenance(obj)

        if provenance["is_attributable"]:
            return {
                "verdict": provenance["verdict"],
                "source": "MODERATORS",
                "verified_evidence_count": self.get_verified_evidence_count(obj),
            }
        return None

    class Meta:
        model = Claim
        fields = [
            "id",
            "claim_type",
            "context_text",
            "claimability_status",
            "ai_verdict",
            "final_verdict",
            "effective_verdict",
            "ai_summary",
            "source_type",
            "consensus_score",
            "verified_via",
            "url_link",
            "source_link",
            "media_url",
            "has_moderator_verdict",
            "verified_evidence_count",
            "moderator_verdict_info",
            "activity_at",
            "last_updated",
            "score_context",
            "top_verdict_source",
            "is_ai_generated",
            "canonical_source_url",
            "is_saved",
        ]


class ClaimDeepAnalysisSerializer(ClaimSerializer):
    confidence_analysis = serializers.SerializerMethodField()

    def get_confidence_analysis(self, obj):
        # This report already presents automated analysis separately from any
        # institutional decision. Bind this projection only to the AI fields.
        return build_confidence_report(
            getattr(obj, "confidence_breakdown", None),
            expected_score=obj.consensus_score,
            expected_verdict=obj.ai_verdict,
            sources=obj.ai_sources,
        )

    class Meta(ClaimSerializer.Meta):
        fields = ClaimSerializer.Meta.fields + [
            "ai_reasoning",
            "ai_sources",
            "confidence_analysis",
            "context_text",
            "url_link",
            "claim_fingerprint",
        ]


class VerificationIntakeClaimSerializer(serializers.ModelSerializer):
    """
    Lightweight claim representation for the
    professional verification workspace.

    Keep this intentionally smaller than ClaimSerializer
    because intake/workload endpoints may return many
    assignments at once.
    """

    community_threads = PublicThreadSummarySerializer(
        source="threads",
        many=True,
        read_only=True,
    )
    final_verdict = serializers.SerializerMethodField()

    def get_final_verdict(self, obj):
        return get_claim_adjudication_provenance(obj)["verdict"]

    class Meta:
        model = Claim

        fields = [
            "id",
            "claim_type",
            "context_text",
            "ai_verdict",
            "final_verdict",
            "ai_summary",
            "consensus_score",
            "source_type",
            "url_link",
            "source_link",
            "media_url",
            "last_updated",
            "community_threads",
        ]

        read_only_fields = fields


class VerificationAssignmentUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User

        fields = [
            "id",
            "username",
        ]

        read_only_fields = fields


class OrganizationAdminUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User

        fields = [
            "id",
            "username",
            "email",
        ]

        read_only_fields = fields


class OrganizationInvitationActorSerializer(serializers.ModelSerializer):
    class Meta:
        model = User

        fields = [
            "id",
            "username",
        ]

        read_only_fields = fields


class PublicPartnerDirectoryQuerySerializer(serializers.Serializer):
    search = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )

    type = serializers.ChoiceField(
        choices=Organization.OrganizationType.choices,
        required=False,
        allow_blank=True,
    )


class PublicPartnerSummarySerializer(serializers.ModelSerializer):
    logo_url = serializers.SerializerMethodField()
    verification_specializations = serializers.SerializerMethodField()

    def get_verification_specializations(self, obj):
        from .verification_domain_policy import organization_specializations
        return organization_specializations(obj)

    organization_type_label = serializers.CharField(
        source="get_organization_type_display",
        read_only=True,
    )

    def get_logo_url(
        self,
        obj,
    ):
        if not obj.public_logo_enabled:
            return None

        return obj.logo_url

    class Meta:
        model = Organization

        fields = [
            "id",
            "name",
            "slug",
            "description",
            "website",
            "logo_url",
            "organization_type",
            "organization_type_label",
            "expertise_areas",
            "verification_specializations",
        ]

        read_only_fields = fields


class PublicPartnerDetailSerializer(PublicPartnerSummarySerializer):
    followers_count = serializers.SerializerMethodField()
    is_following = serializers.SerializerMethodField()

    def get_followers_count(self, obj):
        return obj.followers.count()

    def get_is_following(self, obj):
        request = self.context.get("request")
        if request and request.user and request.user.is_authenticated:
            return obj.followers.filter(user=request.user).exists()
        return False

    class Meta(PublicPartnerSummarySerializer.Meta):
        fields = PublicPartnerSummarySerializer.Meta.fields + [
            "followers_count",
            "is_following",
        ]
        read_only_fields = fields


class StrictBooleanField(serializers.BooleanField):
    def to_internal_value(
        self,
        data,
    ):
        if type(data) is not bool:
            self.fail("invalid", input=data)

        return data


class StrictCharField(serializers.CharField):
    def to_internal_value(
        self,
        data,
    ):
        if not isinstance(data, str):
            self.fail("invalid")

        return super().to_internal_value(data)


class OrganizationPublicProfileUpdateSerializer(serializers.Serializer):
    description = StrictCharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )

    website = serializers.URLField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=2000,
        validators=[
            URLValidator(
                schemes=[
                    "http",
                    "https",
                ]
            ),
        ],
    )

    expertise_areas = serializers.ListField(
        required=False,
        max_length=20,
        child=StrictCharField(
            allow_blank=False,
            max_length=100,
            trim_whitespace=True,
        ),
    )

    verification_specializations = serializers.ListField(
        required=False,
        max_length=len(VERIFICATION_DOMAINS),
        child=serializers.ChoiceField(choices=VERIFICATION_DOMAINS),
    )

    public_profile_enabled = StrictBooleanField(
        required=False,
    )

    public_logo_enabled = StrictBooleanField(
        required=False,
    )

    def to_internal_value(
        self,
        data,
    ):
        if hasattr(data, "keys"):
            unsupported_fields = set(data.keys()) - set(self.fields)

            if unsupported_fields:
                field_list = ", ".join(sorted(unsupported_fields))

                raise serializers.ValidationError(
                    {
                        "detail": f"Unsupported public-profile fields: {field_list}."
                    }
                )

        return super().to_internal_value(data)

    def validate_website(
        self,
        value,
    ):
        return value or None

    def validate_expertise_areas(
        self,
        values,
    ):
        normalized_values = []
        seen_values = set()

        for value in values:
            comparison_value = value.casefold()

            if comparison_value in seen_values:
                continue

            seen_values.add(comparison_value)
            normalized_values.append(value)

        return normalized_values


    def validate_verification_specializations(
        self,
        values,
    ):
        if len(values) != len(set(values)):
            raise serializers.ValidationError(
                "Duplicate verification specializations are not allowed."
            )
        return sorted(values)


class OrganizationPublicProfileAdminSerializer(serializers.ModelSerializer):
    organization_type_label = serializers.CharField(
        source="get_organization_type_display",
        read_only=True,
    )

    publicly_visible = serializers.SerializerMethodField()

    def get_publicly_visible(
        self,
        obj,
    ):
        return is_public_partner_eligible(obj)

    class Meta:
        model = Organization

        fields = [
            "id",
            "name",
            "slug",
            "organization_type",
            "organization_type_label",
            "verification_status",
            "partner_status",
            "description",
            "website",
            "logo_url",
            "expertise_areas",
            "verification_specializations",
            "public_profile_enabled",
            "public_logo_enabled",
            "publicly_visible",
        ]

        read_only_fields = fields


class OrganizationLogoUploadSerializer(serializers.Serializer):
    logo = serializers.FileField()


class OrganizationInvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()

    invited_role = serializers.ChoiceField(
        choices=(OrganizationMembership.Role.choices),
    )


class OrganizationInvitationAdminSerializer(serializers.ModelSerializer):
    organization = serializers.SerializerMethodField()

    invited_by = OrganizationInvitationActorSerializer(
        read_only=True,
    )

    accepted_by = OrganizationInvitationActorSerializer(
        read_only=True,
    )

    cancelled_by = OrganizationInvitationActorSerializer(
        read_only=True,
    )

    def get_organization(
        self,
        obj,
    ):
        return {
            "id": str(obj.organization.id),
            "name": obj.organization.name,
            "slug": obj.organization.slug,
        }

    class Meta:
        model = OrganizationInvitation

        fields = [
            "id",
            "organization",
            "email",
            "invited_role",
            "status",
            "invited_by",
            "expires_at",
            "last_sent_at",
            "send_count",
            "accepted_by",
            "accepted_at",
            "cancelled_by",
            "cancelled_at",
            "created_at",
            "updated_at",
        ]

        read_only_fields = fields


class OrganizationInvitationPublicSerializer(serializers.ModelSerializer):
    organization = serializers.SerializerMethodField()

    invited_by = OrganizationInvitationActorSerializer(
        read_only=True,
    )

    invited_role_label = serializers.SerializerMethodField()

    recipient_matches_current_user = serializers.SerializerMethodField()

    def get_invited_role_label(
        self,
        obj,
    ):
        return get_invitation_role_label(obj)

    def get_recipient_matches_current_user(
        self,
        obj,
    ):
        request = self.context.get("request")
        actor = getattr(request, "user", None)

        if not actor or not actor.is_authenticated:
            return None

        actor_email = str(actor.email or "").strip().casefold()
        invited_email = str(obj.email or "").strip().casefold()

        return bool(actor_email and actor_email == invited_email)

    def get_organization(
        self,
        obj,
    ):
        return {
            "id": str(obj.organization.id),
            "name": obj.organization.name,
            "slug": obj.organization.slug,
            "logo_url": (
                obj.organization.logo_url
                if obj.organization.public_logo_enabled
                else None
            ),
        }

    class Meta:
        model = OrganizationInvitation

        fields = [
            "organization",
            "invited_role",
            "invited_role_label",
            "recipient_matches_current_user",
            "status",
            "expires_at",
            "invited_by",
        ]

        read_only_fields = fields


class OrganizationMembershipRoleUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(
        choices=[
            (
                OrganizationMembership.Role.ADMIN,
                "Administrator",
            ),
            (
                OrganizationMembership.Role.LEAD_VERIFIER,
                "Lead Verifier",
            ),
            (
                OrganizationMembership.Role.VERIFICATION_REVIEWER,
                "Verification Reviewer",
            ),
            (
                OrganizationMembership.Role.RESEARCHER,
                "Researcher",
            ),
        ],
    )


class OrganizationMembershipAdminSerializer(serializers.ModelSerializer):
    user = OrganizationAdminUserSerializer(
        read_only=True,
    )

    approved_by = serializers.SerializerMethodField()

    def get_approved_by(
        self,
        obj,
    ):
        if not obj.approved_by:
            return None

        return {
            "id": obj.approved_by.id,
            "username": obj.approved_by.username,
        }

    class Meta:
        model = OrganizationMembership

        fields = [
            "id",
            "user",
            "role",
            "status",
            "joined_at",
            "approved_at",
            "approved_by",
        ]

        read_only_fields = fields


class VerificationAssignmentSerializer(serializers.ModelSerializer):
    claim = VerificationIntakeClaimSerializer(read_only=True)

    claimed_by = VerificationAssignmentUserSerializer(read_only=True)

    organization = serializers.SerializerMethodField()

    def get_organization(
        self,
        obj,
    ):
        if not obj.organization:
            return None

        return {
            "id": str(obj.organization.id),
            "name": obj.organization.name,
            "slug": obj.organization.slug,
        }

    class Meta:
        model = VerificationAssignment

        fields = [
            "id",
            "claim",
            "organization",
            "claimed_by",
            "status",
            "claimed_at",
            "released_at",
            "completed_at",
            "created_at",
            "updated_at",
        ]

        read_only_fields = fields


class VerificationWorkloadAssignmentSerializer(
    VerificationAssignmentSerializer
):
    evidence_count = serializers.IntegerField(
        read_only=True,
    )

    class Meta(VerificationAssignmentSerializer.Meta):
        fields = VerificationAssignmentSerializer.Meta.fields + [
            "evidence_count",
        ]

        read_only_fields = fields


class VerificationIntakeAssignmentSerializer(
    VerificationAssignmentSerializer
):
    evidence_count = serializers.IntegerField(
        read_only=True,
    )

    class Meta(VerificationAssignmentSerializer.Meta):
        fields = VerificationAssignmentSerializer.Meta.fields + [
            "evidence_count",
        ]

        read_only_fields = fields


class VerificationAssignmentClaimSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()


class CommunityFeedAuthorSerializer(serializers.ModelSerializer):
    avatar_url = serializers.CharField(source="profile.avatar_url", read_only=True)
    partner_affiliations = PublicPartnerAffiliationsField(
        source="*",
        read_only=True,
    )

    class Meta:
        model = User
        fields = ["id", "username", "avatar_url", "partner_affiliations"]
        read_only_fields = fields


def _serialize_public_human_verdict(claim):
    provenance = get_claim_adjudication_provenance(claim)
    if not provenance["is_attributable"]:
        return None

    decision = provenance["decision"]
    organization = None

    if provenance["status"] == AdjudicationProvenance.HUMAN_ADJUDICATION:
        case = decision.moderation_case
        if case and case.organization_id:
            organization = case.organization
    elif provenance["status"] == AdjudicationProvenance.LEGACY_HUMAN_REVIEW:
        organization = decision.organization

    public_organization = None
    if organization and is_public_partner_eligible(organization):
        public_organization = {
            "id": str(organization.id),
            "name": organization.name,
            "slug": organization.slug,
            "logo_url": (
                organization.logo_url
                if organization.public_logo_enabled and organization.logo_url
                else None
            ),
        }

    return {
        "verdict": decision.verdict,
        "reviewed_at": serializers.DateTimeField().to_representation(
            decision.decided_at
        ),
        "organization": public_organization,
    }


def _serialize_thread_detail_published_fact_check(claim, human_verdict):
    public_review_organization = (
        human_verdict.get("organization") if human_verdict else None
    )
    if not public_review_organization:
        return None

    candidates = list(
        OfficialFactCheck.objects.filter(
            claim_id=claim.pk,
            publication_status=OfficialFactCheck.PublicationStatus.PUBLISHED,
            published_at__isnull=False,
            adjudication_decision__isnull=False,
            organization__isnull=False,
            publication_snapshot__isnull=False,
        )
        .select_related("organization")
        .order_by("id")[:2]
    )
    if len(candidates) != 1:
        return None

    candidate = candidates[0]
    organization = candidate.organization
    if (
        str(organization.id) != public_review_organization.get("id")
        or not is_public_partner_eligible(organization)
    ):
        return None

    try:
        public_detail = get_public_partner_fact_check_detail(
            organization=organization,
            publication_id=candidate.id,
        )
    except PublicPublicationNotFound:
        return None

    public_organization = public_detail.get("organization")
    article = public_detail.get("article")
    publication_id = public_detail.get("selected_publication_id")
    published_at = public_detail.get("published_at")
    if (
        public_detail.get("history_state") != "CURRENT"
        or public_detail.get("current_publication_id") != str(candidate.id)
        or publication_id != str(candidate.id)
        or public_detail.get("claim_id") != str(claim.pk)
        or not isinstance(public_organization, Mapping)
        or public_organization.get("id") != public_review_organization.get("id")
        or not isinstance(article, Mapping)
        or not article.get("headline")
        or not published_at
    ):
        return None

    return {
        "publication_id": publication_id,
        "headline": article["headline"],
        "published_at": published_at,
        "organization": {
            "id": public_organization["id"],
            "name": public_organization["name"],
            "slug": public_organization["slug"],
            "logo_url": public_organization.get("logo_url"),
        },
    }


class CommunityFeedClaimSerializer(serializers.ModelSerializer):
    canonical_source_url = serializers.SerializerMethodField()
    human_verdict = serializers.SerializerMethodField()
    verified_evidence_count = serializers.SerializerMethodField()
    public_topic = serializers.SerializerMethodField()

    def get_canonical_source_url(self, obj):
        return get_canonical_claim_source_url(obj)

    def get_human_verdict(self, obj):
        return _serialize_public_human_verdict(obj)

    def get_verified_evidence_count(self, obj):
        return self.context["verified_evidence_count"]

    def get_public_topic(self, obj):
        from .verification.subject_taxonomy import public_category_for_classification

        classification = getattr(obj, "investigation_classification", None)
        category = public_category_for_classification(classification)
        if category is None:
            return None
        return {
            "code": category.code,
            "label": category.label,
        }

    class Meta:
        model = Claim
        fields = [
            "id",
            "claim_type",
            "context_text",
            "media_url",
            "canonical_source_url",
            "ai_verdict",
            "ai_summary",
            "consensus_score",
            "human_verdict",
            "public_topic",
            "verified_evidence_count",
        ]
        read_only_fields = fields


class ThreadDetailClaimSerializer(serializers.ModelSerializer):
    human_verdict = serializers.SerializerMethodField()
    published_fact_check = serializers.SerializerMethodField()
    verified_evidence_count = serializers.SerializerMethodField()

    def _human_verdict_for(self, obj):
        cache = getattr(self, "_human_verdict_cache", {})
        if obj.pk not in cache:
            cache[obj.pk] = _serialize_public_human_verdict(obj)
            self._human_verdict_cache = cache
        return cache[obj.pk]

    def get_human_verdict(self, obj):
        return self._human_verdict_for(obj)

    def get_published_fact_check(self, obj):
        return _serialize_thread_detail_published_fact_check(
            obj,
            self._human_verdict_for(obj),
        )

    def get_verified_evidence_count(self, obj):
        return self.context["verified_evidence_count"]

    class Meta:
        model = Claim
        fields = [
            "id",
            "claim_type",
            "context_text",
            "media_url",
            "url_link",
            "ai_verdict",
            "ai_summary",
            "consensus_score",
            "verified_evidence_count",
            "human_verdict",
            "published_fact_check",
        ]
        read_only_fields = fields


class CommunityFeedThreadSerializer(serializers.ModelSerializer):
    author = CommunityFeedAuthorSerializer(read_only=True)
    claim = serializers.SerializerMethodField()
    comment_count = serializers.IntegerField(read_only=True)
    evidence_count = serializers.IntegerField(read_only=True)

    def get_claim(self, obj):
        context = {
            **self.context,
            "verified_evidence_count": obj.verified_evidence_count,
        }
        return CommunityFeedClaimSerializer(obj.claim, context=context).data

    class Meta:
        model = Thread
        fields = [
            "id",
            "display_id",
            "caption",
            "caption_rich",
            "status",
            "created_at",
            "comment_count",
            "evidence_count",
            "author",
            "claim",
        ]
        read_only_fields = fields


class ThreadSerializer(serializers.ModelSerializer):
    author = UserSerializer(read_only=True)
    claim = ClaimSerializer(read_only=True)
    claim_id = serializers.UUIDField(write_only=True)
    evidence_count = serializers.SerializerMethodField()
    comment_count = serializers.SerializerMethodField()
    flag_count = serializers.SerializerMethodField()
    recent_flag_reason = serializers.SerializerMethodField()

    def get_recent_flag_reason(self, obj):
        latest_flag = (
            obj.community_reports.filter(
                target_type=CommunityReport.TargetType.THREAD,
                resolved_at__isnull=True,
            ).order_by("-reported_at").first()
        )

        return latest_flag.reason if latest_flag else None

    def get_flag_count(self, obj):
        return obj.community_reports.filter(
            target_type=CommunityReport.TargetType.THREAD,
            resolved_at__isnull=True,
        ).count()

    def get_evidence_count(self, obj):
        annotated_count = getattr(obj, "evidence_count", None)
        if annotated_count is not None:
            return annotated_count
        return obj.evidence_submissions.filter(
            safety_removed_at__isnull=True,
        ).count()

    def get_comment_count(self, obj):
        return obj.comments.count()

    def validate(self, attrs):
        if self.instance and "claim_id" in attrs:
            raise serializers.ValidationError(
                {"claim_id": "Cannot be changed after thread creation."}
            )
        if self.instance and "escalation_reason" in attrs:
            raise serializers.ValidationError(
                {"escalation_reason": "Cannot be changed after thread creation."}
            )
        if "other_concern" in attrs:
            value = attrs["other_concern"]
            if value is None:
                attrs["other_concern"] = None
            elif not isinstance(value, str):
                raise serializers.ValidationError(
                    {"other_concern": "Other concern must be plain text."}
                )
            else:
                value = value.strip()
                if len(value) > 2000:
                    raise serializers.ValidationError(
                        {"other_concern": "Other concern must be 2000 characters or fewer."}
                    )
                attrs["other_concern"] = value or None

        escalation_reason = (
            self.instance.escalation_reason
            if self.instance is not None
            else attrs.get("escalation_reason")
        )
        concern_was_provided = "other_concern" in attrs
        other_concern = (
            attrs.get("other_concern")
            if concern_was_provided
            else (
                self.instance.other_concern
                if self.instance is not None
                else None
            )
        )
        if (
            escalation_reason == Thread.EscalationReason.OTHER
            and not other_concern
            and (self.instance is None or concern_was_provided)
        ):
            raise serializers.ValidationError(
                {"other_concern": "Other concern is required for this escalation reason."}
            )
        if escalation_reason != Thread.EscalationReason.OTHER and other_concern:
            raise serializers.ValidationError(
                {
                    "other_concern": (
                        "Other concern is only allowed when the escalation reason is OTHER."
                    )
                }
            )

        return _apply_rich_text_projection(
            self,
            attrs,
            rich_field="caption_rich",
            plain_field="caption",
            profile=PROFILE_DISCUSSION,
        )

    class Meta:
        model = Thread
        fields = [
            "id",
            "display_id",
            "claim",
            "claim_id",
            "author",
            "caption",
            "caption_rich",
            "status",
            "recent_flag_reason",
            "escalation_reason",
            "other_concern",
            "moderator_verdict",
            "moderator_notes",
            "moderated_at",
            "created_at",
            "evidence_count",
            "comment_count",
            "flag_count",
        ]
        read_only_fields = [
            "id",
            "display_id",
            "claim",
            "author",
            "status",
            # "flag_reason",
            "moderator_verdict",
            "moderator_notes",
            "moderated_at",
            "created_at",
            "evidence_count",
            "comment_count",
            "flag_count",
        ]


class CommunityReportSerializer(serializers.ModelSerializer):
    reporter = UserSerializer(read_only=True)
    thread_id = serializers.UUIDField(write_only=True)
    comment_id = serializers.UUIDField(write_only=True, required=False)
    evidence_submission_id = serializers.UUIDField(write_only=True, required=False)

    def validate(self, attrs):
        target_type = attrs.get(
            "target_type",
            CommunityReport.TargetType.THREAD,
        )
        comment_id = attrs.get("comment_id")
        evidence_id = attrs.get("evidence_submission_id")

        if target_type == CommunityReport.TargetType.THREAD:
            valid_shape = comment_id is None and evidence_id is None
        elif target_type == CommunityReport.TargetType.COMMENT:
            valid_shape = comment_id is not None and evidence_id is None
        elif target_type == CommunityReport.TargetType.EVIDENCE:
            valid_shape = comment_id is None and evidence_id is not None
        else:
            valid_shape = False

        if not valid_shape:
            raise serializers.ValidationError(
                {
                    "target_type": (
                        "Supply only the target identifier required by the "
                        "selected Community content type."
                    )
                }
            )

        reason = attrs.get("reason")
        active_reasons = {
            CommunityReport.Reason.SPAM,
            CommunityReport.Reason.HARASSMENT,
            CommunityReport.Reason.HATE,
            CommunityReport.Reason.VIOLENCE_DANGEROUS,
            CommunityReport.Reason.PRIVACY,
            CommunityReport.Reason.SEXUAL_EXPLOITATIVE,
            CommunityReport.Reason.IMPERSONATION_FRAUD,
            CommunityReport.Reason.OTHER,
        }
        if reason not in active_reasons:
            raise serializers.ValidationError(
                {"reason": "Choose a current Community report reason."}
            )

        notes = str(attrs.get("notes") or "").strip()
        if len(notes) > 1000:
            raise serializers.ValidationError(
                {"notes": "Report details must be 1000 characters or fewer."}
            )
        if reason == CommunityReport.Reason.OTHER and len(notes) < 10:
            raise serializers.ValidationError(
                {
                    "notes": (
                        "Please explain your concern in at least 10 characters "
                        "when selecting Others."
                    )
                }
            )
        attrs["notes"] = notes or None

        return attrs

    class Meta:
        model = CommunityReport
        fields = [
            "id",
            "target_type",
            "thread_id",
            "comment_id",
            "evidence_submission_id",
            "reporter",
            "reason",
            "notes",
            "reported_at",
        ]
        read_only_fields = ["id", "reporter", "reported_at"]




class PlatformStaffThreadSafetyFlagSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(
        choices=[
            (CommunityReport.Reason.SPAM, CommunityReport.Reason.SPAM.label),
            (CommunityReport.Reason.HARASSMENT, CommunityReport.Reason.HARASSMENT.label),
            (CommunityReport.Reason.HATE, CommunityReport.Reason.HATE.label),
            (
                CommunityReport.Reason.VIOLENCE_DANGEROUS,
                CommunityReport.Reason.VIOLENCE_DANGEROUS.label,
            ),
            (CommunityReport.Reason.PRIVACY, CommunityReport.Reason.PRIVACY.label),
            (
                CommunityReport.Reason.SEXUAL_EXPLOITATIVE,
                CommunityReport.Reason.SEXUAL_EXPLOITATIVE.label,
            ),
            (
                CommunityReport.Reason.IMPERSONATION_FRAUD,
                CommunityReport.Reason.IMPERSONATION_FRAUD.label,
            ),
            (CommunityReport.Reason.OTHER, CommunityReport.Reason.OTHER.label),
        ],
    )
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
        max_length=1000,
        default="",
    )

    def validate(self, attrs):
        unsupported_fields = set(self.initial_data) - {"reason", "notes"}
        if unsupported_fields:
            raise serializers.ValidationError(
                {
                    field: "This field is not supported."
                    for field in sorted(unsupported_fields)
                }
            )

        notes = attrs.get("notes", "").strip()
        if attrs["reason"] == CommunityReport.Reason.OTHER and len(notes) < 10:
            raise serializers.ValidationError(
                {
                    "notes": (
                        "Explain the Safety concern in at least 10 characters "
                        "when selecting Others."
                    )
                }
            )
        attrs["notes"] = notes
        return attrs


class SafetyCaseQueueFilterSerializer(serializers.Serializer):
    target_type = serializers.ChoiceField(
        choices=ModerationCase.SafetyTargetType.choices,
        required=False,
        allow_blank=True,
    )
    status = serializers.ChoiceField(
        choices=[
            ModerationCase.Status.OPEN,
            ModerationCase.Status.IN_REVIEW,
            ModerationCase.Status.ESCALATED,
            ModerationCase.Status.REOPENED,
        ],
        required=False,
        allow_blank=True,
    )
    priority = serializers.ChoiceField(
        choices=ModerationCase.Priority.choices,
        required=False,
        allow_blank=True,
    )
    assigned = serializers.ChoiceField(
        choices=["me", "unassigned"],
        required=False,
        allow_blank=True,
    )


class SafetyCaseActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(
        choices=["DISMISS", "REMOVE"],
    )
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
        max_length=2000,
        default="",
    )
    violation_code = serializers.ChoiceField(
        choices=COMMUNITY_VIOLATION_CHOICES,
        required=False,
    )
    confirmed_report_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        allow_empty=True,
    )

    def validate(self, attrs):
        supported_fields = {
            "action",
            "notes",
            "violation_code",
            "confirmed_report_ids",
        }
        unsupported_fields = set(self.initial_data) - supported_fields
        if unsupported_fields:
            raise serializers.ValidationError(
                {
                    field: "This field is not supported."
                    for field in sorted(unsupported_fields)
                }
            )

        action = attrs["action"]
        notes = attrs["notes"]
        violation_code = attrs.get("violation_code")
        confirmed_report_ids = attrs.get("confirmed_report_ids")

        if action == "REMOVE" and not notes:
            raise serializers.ValidationError(
                {
                    "notes": "Notes are required when removing content."
                }
            )

        if action == "REMOVE":
            if not violation_code:
                raise serializers.ValidationError(
                    {
                        "violation_code": (
                            "Select the Community Guidelines violation "
                            "that supports this removal."
                        )
                    }
                )
            if "confirmed_report_ids" not in self.initial_data:
                raise serializers.ValidationError(
                    {
                        "confirmed_report_ids": (
                            "Explicitly review which reports identified "
                            "the confirmed issue. An empty list is allowed."
                        )
                    }
                )
            values = [str(value) for value in (confirmed_report_ids or [])]
            if len(values) != len(set(values)):
                raise serializers.ValidationError(
                    {
                        "confirmed_report_ids": (
                            "Confirmed report selections cannot contain duplicates."
                        )
                    }
                )
        else:
            if violation_code is not None:
                raise serializers.ValidationError(
                    {
                        "violation_code": (
                            "Only removed content can record a confirmed violation."
                        )
                    }
                )
            if confirmed_report_ids is not None:
                raise serializers.ValidationError(
                    {
                        "confirmed_report_ids": (
                            "Only removed content can confirm individual reports."
                        )
                    }
                )

        return attrs


class CommunitySafetyReconsiderationRequestSerializer(serializers.Serializer):
    request_statement = serializers.CharField(
        trim_whitespace=True,
        min_length=20,
        max_length=2000,
    )

    def validate(self, attrs):
        unsupported_fields = set(self.initial_data) - {"request_statement"}
        if unsupported_fields:
            raise serializers.ValidationError(
                {
                    field: "This field is not supported."
                    for field in sorted(unsupported_fields)
                }
            )
        return attrs


class SafetyReconsiderationResolveSerializer(serializers.Serializer):
    outcome = serializers.ChoiceField(
        choices=CommunitySafetyReconsideration.Outcome.choices,
    )
    resolution_rationale = serializers.CharField(
        trim_whitespace=True,
        min_length=20,
        max_length=2000,
    )

    def validate(self, attrs):
        supported_fields = {"outcome", "resolution_rationale"}
        unsupported_fields = set(self.initial_data) - supported_fields
        if unsupported_fields:
            raise serializers.ValidationError(
                {
                    field: "This field is not supported."
                    for field in sorted(unsupported_fields)
                }
            )
        return attrs


class SafetyUserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username"]
        read_only_fields = fields


class SafetyClaimSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Claim
        fields = ["id", "claim_type", "context_text"]
        read_only_fields = fields


class SafetyThreadSummarySerializer(serializers.ModelSerializer):
    author = SafetyUserSummarySerializer(read_only=True)
    claim = SafetyClaimSummarySerializer(read_only=True)

    class Meta:
        model = Thread
        fields = ["id", "caption", "created_at", "claim", "author"]
        read_only_fields = fields


class SafetyReportDetailSerializer(serializers.ModelSerializer):
    reason_label = serializers.CharField(
        source="get_reason_display",
        read_only=True,
    )

    class Meta:
        model = CommunityReport
        fields = [
            "id",
            "target_type",
            "reason",
            "reason_label",
            "notes",
            "reported_at",
        ]
        read_only_fields = fields


class SafetyModerationEventSerializer(serializers.ModelSerializer):
    actor = serializers.SerializerMethodField()

    def get_actor(self, obj):
        if (
            obj.event_type == ModerationEvent.EventType.CASE_CREATED
            and obj.case.source == ModerationCase.Source.USER_REPORT
        ):
            return None

        if not obj.actor:
            return None

        return SafetyUserSummarySerializer(obj.actor).data

    class Meta:
        model = ModerationEvent
        fields = [
            "event_type",
            "actor",
            "from_status",
            "to_status",
            "reason_code",
            "notes",
            "created_at",
        ]
        read_only_fields = fields


class SafetyCaseSummarySerializer(serializers.ModelSerializer):
    assigned_to = SafetyUserSummarySerializer(read_only=True)
    thread = SafetyThreadSummarySerializer(read_only=True)
    target = serializers.SerializerMethodField()
    report_count = serializers.SerializerMethodField()
    report_reason_summary = serializers.SerializerMethodField()
    removal_review_requested = serializers.SerializerMethodField()

    def get_removal_review_requested(self, obj):
        decision = getattr(obj, "community_safety_decision", None)
        review = getattr(decision, "reconsideration", None)
        return review is not None and not review.outcome

    @staticmethod
    def _reports(obj):
        decision = getattr(obj, "community_safety_decision", None)
        reconsideration = (
            getattr(decision, "reconsideration", None)
            if decision is not None
            else None
        )
        if reconsideration is not None:
            return getattr(obj, "case_linked_safety_reports", [])

        if obj.status in ACTIVE_CASE_STATUSES:
            if obj.organization_post_id:
                reports = getattr(obj.organization_post, "unresolved_safety_reports", [])
                return [report for report in reports if report.target_type == obj.safety_target_type and report.organization_post_comment_id == obj.organization_post_comment_id]
            if not obj.thread:
                return []
            reports = getattr(obj.thread, "unresolved_safety_reports", [])
            if obj.safety_target_type == ModerationCase.SafetyTargetType.THREAD:
                return [
                    report
                    for report in reports
                    if report.target_type == CommunityReport.TargetType.THREAD
                ]
            if obj.safety_target_type == ModerationCase.SafetyTargetType.COMMENT:
                return [
                    report
                    for report in reports
                    if (
                        report.target_type == CommunityReport.TargetType.COMMENT
                        and report.comment_id == obj.thread_comment_id
                    )
                ]
            if obj.safety_target_type == ModerationCase.SafetyTargetType.EVIDENCE:
                return [
                    report
                    for report in reports
                    if (
                        report.target_type == CommunityReport.TargetType.EVIDENCE
                        and report.evidence_submission_id == obj.evidence_submission_id
                    )
                ]
            return []

        return getattr(obj, "case_linked_safety_reports", [])

    def get_target(self, obj):
        if obj.safety_target_type == ModerationCase.SafetyTargetType.THREAD:
            target = obj.thread
        elif obj.safety_target_type == ModerationCase.SafetyTargetType.COMMENT:
            target = obj.thread_comment
        elif obj.safety_target_type == ModerationCase.SafetyTargetType.EVIDENCE:
            target = obj.evidence_submission
        elif obj.safety_target_type == "PARTNER_POST":
            target = obj.organization_post
        elif obj.safety_target_type == "PARTNER_COMMENT":
            target = obj.organization_post_comment
        else:
            return None

        if target is None:
            return None

        owner = target_owner(obj.safety_target_type, target)
        return {
            "type": obj.safety_target_type,
            "id": str(target.pk),
            "owner": None if obj.organization_post_id and owner is None else SafetyUserSummarySerializer(owner).data,
            **({"organization": {"id": str(obj.organization_post.organization_id), "name": obj.organization_post.organization.name}, "post_id": str(obj.organization_post_id), "content_type": obj.organization_post.content_type} if obj.organization_post_id else {}),
            "excerpt": target_excerpt(obj.safety_target_type, target),
        }

    def get_report_count(self, obj):
        return len(self._reports(obj))

    def get_report_reason_summary(self, obj):
        from .safety_review_service import summarize_report_reasons

        return summarize_report_reasons(self._reports(obj))

    class Meta:
        model = ModerationCase
        fields = [
            "id",
            "status",
            "priority",
            "source",
            "created_at",
            "updated_at",
            "assigned_at",
            "assigned_to",
            "report_count",
            "report_reason_summary",
            "removal_review_requested",
            "thread",
            "safety_target_type",
            "target",
        ]
        read_only_fields = fields


class SafetyCaseDetailSerializer(SafetyCaseSummarySerializer):
    reports = serializers.SerializerMethodField()
    events = serializers.SerializerMethodField()
    community_policy = serializers.SerializerMethodField()
    reconsideration = serializers.SerializerMethodField()
    safety_decision = serializers.SerializerMethodField()
    account_enforcement = serializers.SerializerMethodField()
    account_enforcement_available = serializers.SerializerMethodField()
    partner_content = serializers.SerializerMethodField()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not instance.organization_post_id:
            data.pop("partner_content", None)
        return data

    def get_partner_content(self, obj):
        if not obj.organization_post_id:
            return None
        post = obj.organization_post
        comment = obj.organization_post_comment
        # This is current review context, not an immutable decision snapshot.
        return {
            "id": str(post.pk), "title": post.title, "body": post.body,
            "body_rich": post.body_rich, "published_at": post.published_at,
            "withdrawn": bool(post.withdrawn_at), "safety_removed": bool(post.safety_removed_at),
            "image_available": bool(post.image_object_key and obj.status in ACTIVE_CASE_STATUSES),
            "image_alt": post.image_alt,
            "comment": {"id": str(comment.pk), "body": comment.comment_text, "body_rich": comment.comment_rich, "withdrawn": bool(comment.withdrawn_at), "safety_removed": bool(comment.safety_removed_at)} if comment else None,
        }

    def get_reports(self, obj):
        return SafetyReportDetailSerializer(
            self._reports(obj),
            many=True,
        ).data

    def get_events(self, obj):
        events = getattr(obj, "recent_safety_events", [])[:50]
        return SafetyModerationEventSerializer(events, many=True).data

    def get_community_policy(self, obj):
        payload = community_policy_payload()
        if payload is None:
            return None
        payload.pop("public_explanation", None)
        return payload

    def get_safety_decision(self, obj):
        decision = getattr(obj, "community_safety_decision", None)
        if decision is None:
            return None
        return {
            "id": str(decision.id),
            "action": decision.action,
            "target_type": decision.target_type,
            "target_id": str(decision.target_id_snapshot),
            "violation_code": decision.violation_code,
            "violation_title": decision.violation_label_snapshot,
            "policy_title": decision.policy_title_snapshot,
            "policy_version": decision.policy_version,
            "rationale": decision.rationale,
            "decided_at": decision.decided_at,
        }

    def get_account_enforcement(self, obj):
        decision = getattr(obj, "community_safety_decision", None)
        enforcement = (
            getattr(decision, "account_enforcement", None)
            if decision is not None
            else None
        )
        if enforcement is None:
            return None
        from .community_account_enforcement_service import serialize_enforcement

        return serialize_enforcement(
            enforcement,
            include_internal=True,
        )

    def get_account_enforcement_available(self, obj):
        decision = getattr(obj, "community_safety_decision", None)
        if decision is None or decision.action != "REMOVE" or decision.target_type == "PARTNER_POST":
            return False
        if not community_policy_supports_account_enforcement(
            decision.policy_version
        ):
            return False
        reconsideration = getattr(decision, "reconsideration", None)
        if reconsideration is None:
            return True
        return bool(
            reconsideration.outcome
            == CommunitySafetyReconsideration.Outcome.UPHELD
        )

    def get_reconsideration(self, obj):
        decision = getattr(obj, "community_safety_decision", None)
        reconsideration = (
            getattr(decision, "reconsideration", None)
            if decision is not None
            else None
        )
        if reconsideration is None:
            return None

        return {
            "id": str(reconsideration.id),
            "request_statement": reconsideration.request_statement,
            "submitted_at": reconsideration.submitted_at,
            "outcome": reconsideration.outcome or None,
            "resolution_rationale": reconsideration.resolution_rationale,
            "resolved_at": reconsideration.resolved_at,
            "original_decision": {
                "id": str(decision.id),
                "action": decision.action,
                "target_type": decision.target_type,
                "target_id": str(decision.target_id_snapshot),
                "violation_code": decision.violation_code,
                "violation_title": decision.violation_label_snapshot,
                "policy_title": decision.policy_title_snapshot,
                "policy_version": decision.policy_version,
                "rationale": decision.rationale,
                "decided_at": decision.decided_at,
            },
        }

    class Meta(SafetyCaseSummarySerializer.Meta):
        fields = SafetyCaseSummarySerializer.Meta.fields + [
            "reports",
            "events",
            "community_policy",
            "reconsideration",
            "safety_decision",
            "account_enforcement",
            "account_enforcement_available",
            "partner_content",
        ]
        read_only_fields = fields


class EvidenceCaseOrganizationQuerySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()

    def validate(self, attrs):
        unsupported_fields = set(self.initial_data) - {"organization_id"}
        if unsupported_fields:
            raise serializers.ValidationError(
                {
                    field: "This query parameter is not supported."
                    for field in sorted(unsupported_fields)
                }
            )
        return attrs


class EvidenceCaseQueueFilterSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    evidence_status = serializers.ChoiceField(
        choices=EvidenceSubmission.EvidenceStatus.choices,
        required=False,
        default=EvidenceSubmission.EvidenceStatus.UNVERIFIED,
    )
    limit = serializers.IntegerField(
        required=False,
        default=20,
        min_value=1,
        max_value=100,
    )
    offset = serializers.IntegerField(
        required=False,
        default=0,
        min_value=0,
    )

    def validate(self, attrs):
        supported_fields = {
            "organization_id",
            "evidence_status",
            "limit",
            "offset",
        }
        unsupported_fields = set(self.initial_data) - supported_fields
        if unsupported_fields:
            raise serializers.ValidationError(
                {
                    field: "This query parameter is not supported."
                    for field in sorted(unsupported_fields)
                }
            )
        return attrs


class EvidenceCaseActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(
        choices=["REVIEW", "ACCEPT_PRIOR_REVIEW"],
        required=False,
        default="REVIEW",
    )
    decision = serializers.ChoiceField(
        choices=[
            EvidenceSubmission.EvidenceStatus.VERIFIED,
            EvidenceSubmission.EvidenceStatus.REJECTED,
        ],
        required=False,
    )
    source_review_id = serializers.UUIDField(required=False)
    expected_status = serializers.ChoiceField(
        choices=EvidenceSubmission.EvidenceStatus.choices,
    )
    moderator_notes = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
        max_length=2000,
        default="",
    )
    rejection_reason = serializers.ChoiceField(
        choices=EvidenceSubmission.RejectionReason.choices,
        required=False,
        allow_null=True,
    )

    def validate(self, attrs):
        supported_fields = {
            "action",
            "decision",
            "source_review_id",
            "expected_status",
            "moderator_notes",
            "rejection_reason",
        }
        unsupported_fields = set(self.initial_data) - supported_fields
        if unsupported_fields:
            raise serializers.ValidationError(
                {
                    field: "This field is not supported."
                    for field in sorted(unsupported_fields)
                }
            )

        action = attrs["action"]
        decision = attrs.get("decision")
        source_review_id = attrs.get("source_review_id")
        rejection_reason = attrs.get("rejection_reason")

        if action == "ACCEPT_PRIOR_REVIEW":
            if source_review_id is None:
                raise serializers.ValidationError(
                    {
                        "source_review_id": (
                            "The prior institutional review is required."
                        )
                    }
                )
            if decision is not None:
                raise serializers.ValidationError(
                    {"decision": "Do not supply a new disposition when accepting a prior review."}
                )
            if rejection_reason is not None:
                raise serializers.ValidationError(
                    {"rejection_reason": "Do not supply a new rejection reason when accepting a prior review."}
                )
            return attrs

        if decision is None:
            raise serializers.ValidationError(
                {"decision": "An evidence disposition is required."}
            )
        if source_review_id is not None:
            raise serializers.ValidationError(
                {"source_review_id": "A new independent review cannot accept a prior review."}
            )
        if (
            decision == EvidenceSubmission.EvidenceStatus.REJECTED
            and not rejection_reason
        ):
            raise serializers.ValidationError(
                {
                    "rejection_reason": (
                        "A rejection reason is required when rejecting evidence."
                    )
                }
            )
        if (
            decision == EvidenceSubmission.EvidenceStatus.VERIFIED
            and rejection_reason is not None
        ):
            raise serializers.ValidationError(
                {
                    "rejection_reason": (
                        "A rejection reason cannot be supplied when verifying "
                        "evidence."
                    )
                }
            )
        return attrs


class EvidenceReviewOrganizationSerializer(serializers.ModelSerializer):
    partner_status_label = serializers.CharField(
        source="get_partner_status_display",
        read_only=True,
    )

    class Meta:
        model = Organization
        fields = [
            "id",
            "name",
            "slug",
            "partner_status",
            "partner_status_label",
        ]
        read_only_fields = fields


class EvidenceReviewUserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username"]
        read_only_fields = fields


class EvidenceReviewClaimSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Claim
        fields = [
            "id",
            "claim_type",
            "context_text",
            "url_link",
            "source_link",
            "media_url",
        ]
        read_only_fields = fields


class EvidenceReviewThreadSummarySerializer(serializers.ModelSerializer):
    claim = EvidenceReviewClaimSummarySerializer(read_only=True)

    class Meta:
        model = Thread
        fields = ["id", "caption", "created_at", "claim"]
        read_only_fields = fields


class EvidenceReviewEvidenceSerializer(serializers.ModelSerializer):
    contributor = EvidenceReviewUserSummarySerializer(read_only=True)
    url_safety = serializers.SerializerMethodField()
    url_preview = serializers.SerializerMethodField()
    evidence_type_label = serializers.CharField(
        source="get_evidence_type_display",
        read_only=True,
    )
    evidence_status = serializers.SerializerMethodField()
    evidence_status_label = serializers.SerializerMethodField()
    is_self_submission = serializers.SerializerMethodField()

    def get_url_safety(self, obj):
        return _evidence_url_safety_payload(obj)

    def get_url_preview(self, obj):
        return _evidence_url_preview_payload(obj)

    def get_evidence_status(self, obj):
        case = self.context.get("evidence_case")
        if case is None or case.status in ACTIVE_CASE_STATUSES:
            return obj.evidence_status

        if (
            case.status == ModerationCase.Status.RESOLVED
            and case.resolution_code
            in {
                EvidenceSubmission.EvidenceStatus.VERIFIED,
                EvidenceSubmission.EvidenceStatus.REJECTED,
            }
        ):
            return case.resolution_code

        return None

    def get_evidence_status_label(self, obj):
        status_value = self.get_evidence_status(obj)
        return dict(EvidenceSubmission.EvidenceStatus.choices).get(status_value)

    def get_is_self_submission(self, obj):
        request = self.context.get("request")
        return bool(
            request
            and request.user
            and request.user.is_authenticated
            and obj.contributor_id == request.user.id
        )

    class Meta:
        model = EvidenceSubmission
        fields = [
            "id",
            "evidence_caption",
            "evidence_url",
            "evidence_type",
            "evidence_type_label",
            "evidence_verdict",
            "evidence_status",
            "evidence_status_label",
            "submitted_at",
            "contributor",
            "is_self_submission",
            "url_safety",
            "url_preview",
        ]
        read_only_fields = fields


class EvidenceModerationEventSerializer(serializers.ModelSerializer):
    actor = EvidenceReviewUserSummarySerializer(read_only=True)

    class Meta:
        model = ModerationEvent
        fields = [
            "event_type",
            "actor",
            "from_status",
            "to_status",
            "reason_code",
            "notes",
            "created_at",
        ]
        read_only_fields = fields


class EvidenceInstitutionalReviewSerializer(serializers.ModelSerializer):
    organization = EvidenceReviewOrganizationSerializer(read_only=True)
    reviewed_by = EvidenceReviewUserSummarySerializer(read_only=True)
    decision_type_label = serializers.CharField(
        source="get_decision_type_display",
        read_only=True,
    )
    disposition_label = serializers.CharField(
        source="get_disposition_display",
        read_only=True,
    )
    source_organization = serializers.SerializerMethodField()

    def get_source_organization(self, obj):
        if obj.source_review is None:
            return None
        payload = EvidenceReviewOrganizationSerializer(
            obj.source_review.organization
        ).data
        payload["name_snapshot"] = obj.source_review.organization_name_snapshot
        return payload

    class Meta:
        model = EvidenceReviewDecision
        fields = [
            "id",
            "decision_type",
            "decision_type_label",
            "disposition",
            "disposition_label",
            "organization",
            "reviewed_by",
            "organization_name_snapshot",
            "reviewer_username_snapshot",
            "notes",
            "rejection_reason",
            "reviewed_at",
            "created_at",
            "source_review_id",
            "source_organization",
        ]
        read_only_fields = fields


class EvidenceCaseSummarySerializer(serializers.ModelSerializer):
    evidence = serializers.SerializerMethodField()
    review_context = serializers.SerializerMethodField()
    thread = EvidenceReviewThreadSummarySerializer(
        source="evidence_submission.thread",
        read_only=True,
    )
    organization = EvidenceReviewOrganizationSerializer(read_only=True)

    def get_review_context(self, obj):
        organization = self.context.get("organization")
        if organization is None or obj.evidence_submission_id is None:
            return {
                "requires_successor_action": False,
                "prior_review": None,
                "current_organization_review": None,
            }

        decisions = list(
            obj.evidence_submission.review_decisions.all()
        )
        current = next(
            (
                decision
                for decision in reversed(decisions)
                if decision.organization_id == organization.id
            ),
            None,
        )
        prior = next(
            (
                decision
                for decision in reversed(decisions)
                if decision.organization_id != organization.id
            ),
            None,
        )
        return {
            "requires_successor_action": bool(
                obj.status in ACTIVE_CASE_STATUSES
                and current is None
                and prior is not None
            ),
            "prior_review": (
                EvidenceInstitutionalReviewSerializer(prior).data
                if prior is not None
                else None
            ),
            "current_organization_review": (
                EvidenceInstitutionalReviewSerializer(current).data
                if current is not None
                else None
            ),
        }

    def get_evidence(self, obj):
        return EvidenceReviewEvidenceSerializer(
            obj.evidence_submission,
            context={
                **self.context,
                "evidence_case": obj,
            },
        ).data

    class Meta:
        model = ModerationCase
        fields = [
            "id",
            "status",
            "priority",
            "source",
            "created_at",
            "updated_at",
            "evidence",
            "review_context",
            "thread",
            "organization",
        ]
        read_only_fields = fields


class EvidenceCaseDetailSerializer(EvidenceCaseSummarySerializer):
    verified_by = serializers.SerializerMethodField()
    verified_at = serializers.SerializerMethodField()
    moderator_notes = serializers.SerializerMethodField()
    rejection_reason = serializers.SerializerMethodField()
    rejection_reason_label = serializers.SerializerMethodField()
    resolved_by = serializers.SerializerMethodField()
    events = serializers.SerializerMethodField()

    @staticmethod
    def _uses_current_evidence_state(obj):
        return obj.status in ACTIVE_CASE_STATUSES

    @staticmethod
    def _historical_review_event(obj):
        event_type = {
            EvidenceSubmission.EvidenceStatus.VERIFIED: (
                ModerationEvent.EventType.EVIDENCE_VERIFIED
            ),
            EvidenceSubmission.EvidenceStatus.REJECTED: (
                ModerationEvent.EventType.EVIDENCE_REJECTED
            ),
        }.get(obj.resolution_code)

        if not event_type:
            return None

        return next(
            (
                event
                for event in getattr(obj, "recent_evidence_events", [])
                if event.event_type == event_type
            ),
            None,
        )

    def get_verified_by(self, obj):
        if self._uses_current_evidence_state(obj):
            reviewer = obj.evidence_submission.verified_by
        elif obj.status == ModerationCase.Status.RESOLVED:
            event = self._historical_review_event(obj)
            reviewer = obj.resolved_by or (event.actor if event else None)
        else:
            reviewer = None

        if reviewer is None:
            return None
        return EvidenceReviewUserSummarySerializer(reviewer).data

    def get_verified_at(self, obj):
        if self._uses_current_evidence_state(obj):
            value = obj.evidence_submission.verified_at
        elif obj.status == ModerationCase.Status.RESOLVED:
            event = self._historical_review_event(obj)
            value = obj.resolved_at or (event.created_at if event else None)
        else:
            value = None

        if value is None:
            return None
        return serializers.DateTimeField().to_representation(value)

    def get_resolved_by(self, obj):
        if obj.resolved_by is None:
            return None
        return EvidenceReviewUserSummarySerializer(obj.resolved_by).data

    def get_moderator_notes(self, obj):
        if self._uses_current_evidence_state(obj):
            return obj.evidence_submission.moderator_notes

        event = self._historical_review_event(obj)
        return event.notes if event else None

    def get_rejection_reason(self, obj):
        if self._uses_current_evidence_state(obj):
            return obj.evidence_submission.rejection_reason

        if (
            obj.status != ModerationCase.Status.RESOLVED
            or obj.resolution_code != EvidenceSubmission.EvidenceStatus.REJECTED
        ):
            return None

        event = self._historical_review_event(obj)
        valid_reasons = {
            value for value, _label in EvidenceSubmission.RejectionReason.choices
        }
        if event and event.reason_code in valid_reasons:
            return event.reason_code
        return None

    def get_rejection_reason_label(self, obj):
        reason = self.get_rejection_reason(obj)
        return dict(EvidenceSubmission.RejectionReason.choices).get(reason)

    def get_events(self, obj):
        events = getattr(obj, "recent_evidence_events", [])[:50]
        return EvidenceModerationEventSerializer(events, many=True).data

    class Meta(EvidenceCaseSummarySerializer.Meta):
        fields = EvidenceCaseSummarySerializer.Meta.fields + [
            "verified_by",
            "verified_at",
            "moderator_notes",
            "rejection_reason",
            "rejection_reason_label",
            "resolved_by",
            "resolved_at",
            "resolution_code",
            "resolution_summary",
            "events",
        ]
        read_only_fields = fields


class ThreadDetailAuthorSerializer(serializers.ModelSerializer):
    avatar_url = serializers.CharField(source="profile.avatar_url", read_only=True)
    role = serializers.CharField(source="profile.role", read_only=True)
    trust_score = serializers.SerializerMethodField()
    partner_affiliations = PublicPartnerAffiliationsField(
        source="*",
        read_only=True,
    )

    def get_trust_score(self, obj):
        return _public_trust_score(obj)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "avatar_url",
            "role",
            "trust_score",
            "partner_affiliations",
        ]
        read_only_fields = fields


class ThreadDetailCommenterSerializer(serializers.ModelSerializer):
    avatar_url = serializers.CharField(source="profile.avatar_url", read_only=True)
    role = serializers.CharField(source="profile.role", read_only=True)
    partner_affiliations = PublicPartnerAffiliationsField(
        source="*",
        read_only=True,
    )

    class Meta:
        model = User
        fields = ["id", "username", "avatar_url", "role", "partner_affiliations"]
        read_only_fields = fields


class ThreadDetailEvidenceContributorSerializer(serializers.ModelSerializer):
    avatar_url = serializers.CharField(source="profile.avatar_url", read_only=True)
    trust_score = serializers.SerializerMethodField()
    partner_affiliations = PublicPartnerAffiliationsField(
        source="*",
        read_only=True,
    )

    def get_trust_score(self, obj):
        return _public_trust_score(obj)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "avatar_url",
            "trust_score",
            "partner_affiliations",
        ]
        read_only_fields = fields


class ThreadDetailVerifiedBySerializer(serializers.ModelSerializer):
    avatar_url = serializers.CharField(source="profile.avatar_url", read_only=True)

    class Meta:
        model = User
        fields = ["id", "username", "avatar_url"]
        read_only_fields = fields


class ThreadCommentSerializer(serializers.ModelSerializer):
    commenter = ThreadDetailCommenterSerializer(read_only=True)
    thread_id = serializers.UUIDField(write_only=True)
    parent_id = serializers.PrimaryKeyRelatedField(
        source="parent",
        queryset=ThreadComment.objects.all(),
        required=False,
        allow_null=True,
    )
    reply_to_username = serializers.SerializerMethodField()
    like_count = serializers.SerializerMethodField()
    is_liked = serializers.SerializerMethodField()
    safety_removed = serializers.SerializerMethodField()

    def get_safety_removed(self, obj):
        return obj.safety_removed_at is not None

    def get_reply_to_username(self, obj):
        return obj.parent.commenter.username if obj.parent_id else None

    def get_like_count(self, obj):
        prefetched = getattr(obj, "_prefetched_objects_cache", {}).get("likes")
        if prefetched is not None:
            return len(prefetched)
        return obj.likes.count()

    def get_is_liked(self, obj):
        request = self.context.get("request")
        if not request or not request.user or not request.user.is_authenticated:
            return False

        prefetched = getattr(obj, "_prefetched_objects_cache", {}).get("likes")
        if prefetched is not None:
            return any(like.user_id == request.user.id for like in prefetched)
        return obj.likes.filter(user=request.user).exists()

    class Meta:
        model = ThreadComment
        fields = [
            "id",
            "thread_id",
            "commenter",
            "parent_id",
            "reply_to_username",
            "comment_text",
            "comment_rich",
            "commented_at",
            "like_count",
            "is_liked",
            "safety_removed",
        ]
        read_only_fields = [
            "id",
            "commenter",
            "reply_to_username",
            "commented_at",
            "like_count",
            "is_liked",
            "safety_removed",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.safety_removed_at is not None:
            data["comment_text"] = ""
            data["comment_rich"] = None
        return data

    def validate(self, attrs):
        if self.instance and "thread_id" in attrs:
            raise serializers.ValidationError(
                {"thread_id": "Cannot be changed after comment creation."}
            )
        if self.instance and "parent" in attrs:
            raise serializers.ValidationError(
                {"parent_id": "Cannot be changed after comment creation."}
            )

        parent = attrs.get("parent")
        thread_id = attrs.get("thread_id")
        if parent is not None and thread_id is not None and parent.thread_id != thread_id:
            raise serializers.ValidationError(
                {"parent_id": "Parent comment must belong to the same thread."}
            )
        return _apply_rich_text_projection(
            self,
            attrs,
            rich_field="comment_rich",
            plain_field="comment_text",
            profile=PROFILE_COMMENT,
        )


def _evidence_url_safety_payload(obj):
    if not obj.evidence_url:
        return None
    return {
        "status": obj.url_safety_status,
        "provider": obj.url_safety_provider or None,
        "checked_at": obj.url_safety_checked_at,
        "threat_types": list(obj.url_safety_threat_types or []),
        "reason": obj.url_safety_reason or None,
    }


def _evidence_url_preview_payload(obj):
    if not obj.evidence_url:
        return None
    return {
        "status": obj.url_preview_status,
        "title": obj.url_preview_title or None,
        "description": obj.url_preview_description or None,
        "site_name": obj.url_preview_site_name or None,
        "final_url": obj.url_preview_final_url or None,
        "checked_at": obj.url_preview_checked_at,
        "failure_reason": obj.url_preview_failure_reason or None,
    }


class EvidenceSubmissionSerializer(serializers.ModelSerializer):
    contributor = ThreadDetailEvidenceContributorSerializer(read_only=True)
    verified_by = ThreadDetailVerifiedBySerializer(read_only=True)
    thread_id = serializers.UUIDField(write_only=True)
    evidence_verdict = serializers.ChoiceField(
        choices=HUMAN_VERDICT_CHOICES,
        required=True,
    )
    # Include full thread and claim for moderation context
    thread = serializers.SerializerMethodField(read_only=True)
    upvotes = serializers.SerializerMethodField(read_only=True)
    downvotes = serializers.SerializerMethodField(read_only=True)
    my_vote = serializers.SerializerMethodField(read_only=True)
    weighted_score = serializers.SerializerMethodField(read_only=True)
    url_safety = serializers.SerializerMethodField(read_only=True)
    url_preview = serializers.SerializerMethodField(read_only=True)

    def get_url_safety(self, obj):
        return _evidence_url_safety_payload(obj)

    def get_url_preview(self, obj):
        return _evidence_url_preview_payload(obj)

    def get_thread(self, obj):
        """Return full thread with nested claim for moderation queue display."""
        if obj.thread:
            claim_provenance = (
                get_claim_adjudication_provenance(obj.thread.claim)
                if obj.thread.claim
                else None
            )

            return {
                "id": str(obj.thread.id),
                "caption": obj.thread.caption,
                "status": obj.thread.status,
                "created_at": obj.thread.created_at,
                "claim": (
                    {
                        "id": str(obj.thread.claim.id),
                        "context_text": obj.thread.claim.context_text,
                        "verdict": claim_provenance["verdict"]
                        or obj.thread.claim.ai_verdict,
                    }
                    if obj.thread.claim
                    else None
                ),
            }
        return None

    def get_upvotes(self, obj):
        prefetched = getattr(obj, "_prefetched_objects_cache", {}).get("votes")
        if prefetched is not None:
            return sum(1 for vote in prefetched if vote.vote_value is True)
        return obj.votes.filter(vote_value=True).count()

    def get_downvotes(self, obj):
        prefetched = getattr(obj, "_prefetched_objects_cache", {}).get("votes")
        if prefetched is not None:
            return sum(1 for vote in prefetched if vote.vote_value is False)
        return obj.votes.filter(vote_value=False).count()

    def get_my_vote(self, obj):
        request = self.context.get("request")
        if not request or not request.user or not request.user.is_authenticated:
            return None

        prefetched = getattr(obj, "_prefetched_objects_cache", {}).get("votes")
        if prefetched is not None:
            vote = next(
                (entry for entry in prefetched if entry.voter_id == request.user.id),
                None,
            )
        else:
            vote = obj.votes.filter(voter=request.user).first()
        if not vote:
            return None

        return {
            "id": str(vote.id),
            "vote_value": vote.vote_value,
        }

    def get_weighted_score(self, obj):
        upvotes = self.get_upvotes(obj)
        downvotes = self.get_downvotes(obj)
        contributor_trust = (
            obj.contributor.profile.trust_score
            if hasattr(obj.contributor, "profile")
            else 0
        )
        return round((upvotes * (contributor_trust / 100)) - (downvotes * 0.5), 2)

    def validate_evidence_url(self, value):
        if value in (None, ""):
            return value

        safe_url, url_error = validate_public_url(value, strip_tracking=False)
        if url_error:
            raise serializers.ValidationError(url_error)

        url_safety = check_url_threat_reputation(safe_url)
        normalized_safety = normalize_url_safety_result(url_safety)
        self._validated_url_safety = normalized_safety
        if url_safety_is_known_threat(url_safety):
            raise serializers.ValidationError(
                "This evidence URL is flagged as unsafe and cannot be submitted."
            )

        return safe_url

    def _apply_url_metadata(self, validated_data):
        if "evidence_url" not in validated_data:
            return validated_data

        evidence_url = validated_data.get("evidence_url")
        if not evidence_url:
            validated_data.update(
                url_safety_status=EvidenceSubmission.UrlSafetyStatus.NOT_CHECKED,
                url_safety_provider="",
                url_safety_checked_at=None,
                url_safety_threat_types=[],
                url_safety_reason="",
                url_preview_status=EvidenceSubmission.UrlPreviewStatus.NOT_REQUESTED,
                url_preview_title="",
                url_preview_description="",
                url_preview_site_name="",
                url_preview_final_url=None,
                url_preview_checked_at=None,
                url_preview_failure_reason="",
            )
            return validated_data

        safety = getattr(self, "_validated_url_safety", None) or {
            "status": EvidenceSubmission.UrlSafetyStatus.CHECK_UNAVAILABLE,
            "provider": "",
            "reason": "safety_result_unavailable",
            "threat_types": [],
        }
        validated_data.update(
            url_safety_status=safety["status"],
            url_safety_provider=safety["provider"],
            url_safety_checked_at=django_timezone.now(),
            url_safety_threat_types=safety["threat_types"],
            url_safety_reason=safety["reason"],
            url_preview_status=EvidenceSubmission.UrlPreviewStatus.PENDING,
            url_preview_title="",
            url_preview_description="",
            url_preview_site_name="",
            url_preview_final_url=None,
            url_preview_checked_at=None,
            url_preview_failure_reason="",
        )
        return validated_data

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance and "thread_id" in attrs:
            raise serializers.ValidationError(
                {"thread_id": "Cannot be changed after evidence creation."}
            )
        return _apply_rich_text_projection(
            self,
            attrs,
            rich_field="evidence_caption_rich",
            plain_field="evidence_caption",
            profile=PROFILE_EVIDENCE,
        )

    def create(self, validated_data):
        return super().create(self._apply_url_metadata(validated_data))

    def update(self, instance, validated_data):
        return super().update(instance, self._apply_url_metadata(validated_data))

    class Meta:
        model = EvidenceSubmission
        fields = [
            "id",
            "thread_id",
            "thread",
            "contributor",
            "evidence_caption",
            "evidence_caption_rich",
            "evidence_url",
            "evidence_type",
            "evidence_verdict",
            "evidence_status",
            "contributor_trust_snapshot",
            "submitted_at",
            "verified_by",
            "verified_at",
            "moderator_notes",
            "upvotes",
            "downvotes",
            "my_vote",
            "weighted_score",
            "rejection_reason",
            "url_safety",
            "url_preview",
        ]
        read_only_fields = [
            "id",
            "contributor",
            "contributor_trust_snapshot",
            "submitted_at",
            "verified_by",
            "verified_at",
            "moderator_notes",
            "thread",
            "evidence_status",
            "rejection_reason",
            "url_safety",
            "url_preview",
        ]

class ThreadDetailEvidenceSubmissionSerializer(serializers.ModelSerializer):
    contributor = ThreadDetailEvidenceContributorSerializer(read_only=True)
    verified_by = ThreadDetailVerifiedBySerializer(read_only=True)
    upvotes = serializers.SerializerMethodField()
    downvotes = serializers.SerializerMethodField()
    my_vote = serializers.SerializerMethodField()
    weighted_score = serializers.SerializerMethodField()
    url_safety = serializers.SerializerMethodField()
    url_preview = serializers.SerializerMethodField()

    def get_url_safety(self, obj):
        return _evidence_url_safety_payload(obj)

    def get_url_preview(self, obj):
        return _evidence_url_preview_payload(obj)

    def get_upvotes(self, obj):
        prefetched = getattr(obj, "_prefetched_objects_cache", {}).get("votes")
        if prefetched is not None:
            return sum(1 for vote in prefetched if vote.vote_value is True)
        return obj.votes.filter(vote_value=True).count()

    def get_downvotes(self, obj):
        prefetched = getattr(obj, "_prefetched_objects_cache", {}).get("votes")
        if prefetched is not None:
            return sum(1 for vote in prefetched if vote.vote_value is False)
        return obj.votes.filter(vote_value=False).count()

    def get_my_vote(self, obj):
        request = self.context.get("request")
        if not request or not request.user or not request.user.is_authenticated:
            return None
        prefetched = getattr(obj, "_prefetched_objects_cache", {}).get("votes")
        if prefetched is not None:
            vote = next(
                (entry for entry in prefetched if entry.voter_id == request.user.id),
                None,
            )
        else:
            vote = obj.votes.filter(voter=request.user).first()
        if not vote:
            return None
        return {"id": str(vote.id), "vote_value": vote.vote_value}

    def get_weighted_score(self, obj):
        contributor_trust = (
            obj.contributor.profile.trust_score
            if hasattr(obj.contributor, "profile")
            else 0
        )
        return round(
            (self.get_upvotes(obj) * (contributor_trust / 100))
            - (self.get_downvotes(obj) * 0.5),
            2,
        )

    class Meta:
        model = EvidenceSubmission
        fields = [
            "id",
            "contributor",
            "evidence_caption",
            "evidence_caption_rich",
            "evidence_url",
            "evidence_type",
            "evidence_verdict",
            "evidence_status",
            "submitted_at",
            "verified_by",
            "verified_at",
            "upvotes",
            "downvotes",
            "my_vote",
            "weighted_score",
            "url_safety",
            "url_preview",
        ]
        read_only_fields = fields


class ThreadDetailSerializer(serializers.ModelSerializer):
    author = ThreadDetailAuthorSerializer(read_only=True)
    claim = serializers.SerializerMethodField()
    evidence_submissions = serializers.SerializerMethodField()
    comments = ThreadCommentSerializer(many=True, read_only=True)
    evidence_count = serializers.SerializerMethodField()
    comment_count = serializers.SerializerMethodField()

    def get_claim(self, obj):
        context = {
            **self.context,
            "verified_evidence_count": obj.verified_evidence_count,
        }
        return ThreadDetailClaimSerializer(obj.claim, context=context).data

    def get_evidence_submissions(self, obj):
        evidence = [
            item
            for item in obj.evidence_submissions.all()
            if item.safety_removed_at is None
        ]
        return ThreadDetailEvidenceSubmissionSerializer(
            evidence,
            many=True,
            context=self.context,
        ).data

    def get_evidence_count(self, obj):
        return sum(
            1
            for item in obj.evidence_submissions.all()
            if item.safety_removed_at is None
        )

    def get_comment_count(self, obj):
        return obj.comments.count()

    class Meta:
        model = Thread
        fields = [
            "id",
            "display_id",
            "claim",
            "author",
            "caption",
            "caption_rich",
            "escalation_reason",
            "other_concern",
            "status",
            "created_at",
            "evidence_submissions",
            "comments",
            "evidence_count",
            "comment_count",
        ]
        read_only_fields = fields


class _RejectUnsupportedAdjudicationFieldsMixin:
    def validate(self, attrs):
        unsupported_fields = set(self.initial_data) - set(self.fields)
        if unsupported_fields:
            raise serializers.ValidationError(
                {
                    field: "This field is not supported."
                    for field in sorted(unsupported_fields)
                }
            )
        return attrs


class AdjudicationOrganizationQuerySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=True)


class AdjudicationCaseQueueFilterSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=True)
    status = serializers.ChoiceField(
        choices=ModerationCase.Status.choices,
        required=False,
        allow_null=True,
        default=None,
    )
    priority = serializers.ChoiceField(
        choices=ModerationCase.Priority.choices,
        required=False,
        allow_null=True,
        default=None,
    )
    limit = serializers.IntegerField(
        required=False,
        default=20,
        min_value=1,
        max_value=100,
    )
    offset = serializers.IntegerField(
        required=False,
        default=0,
        min_value=0,
    )

    def validate(self, attrs):
        supported_fields = {
            "organization_id",
            "status",
            "priority",
            "limit",
            "offset",
        }
        unsupported_fields = set(self.initial_data) - supported_fields
        errors = {
            field: "This query parameter is not supported."
            for field in sorted(unsupported_fields)
        }

        getlist = getattr(self.initial_data, "getlist", None)
        if getlist is not None:
            duplicate_fields = {
                field
                for field in supported_fields.intersection(self.initial_data)
                if len(getlist(field)) != 1
            }
            errors.update(
                {
                    field: "This query parameter may only be supplied once."
                    for field in sorted(duplicate_fields)
                }
            )

        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class AdjudicationCaseDetailQuerySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField(required=True)

    def validate(self, attrs):
        supported_fields = {"organization_id"}
        unsupported_fields = set(self.initial_data) - supported_fields
        errors = {
            field: "This query parameter is not supported."
            for field in sorted(unsupported_fields)
        }

        getlist = getattr(self.initial_data, "getlist", None)
        if getlist is not None:
            duplicate_fields = {
                field
                for field in supported_fields.intersection(self.initial_data)
                if len(getlist(field)) != 1
            }
            errors.update(
                {
                    field: "This query parameter may only be supplied once."
                    for field in sorted(duplicate_fields)
                }
            )

        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class AdjudicationActionSerializer(
    _RejectUnsupportedAdjudicationFieldsMixin,
    serializers.Serializer,
):
    moderator_verdict = serializers.ChoiceField(
        choices=HUMAN_VERDICT_CHOICES
    )

    moderator_notes = serializers.CharField(
        required=True,
        allow_blank=False,
        trim_whitespace=True,
    )

    canonical_claim = serializers.CharField(
        required=True,
        allow_blank=False,
        trim_whitespace=True,
    )

    expected_revision = serializers.IntegerField(
        required=True,
        min_value=0,
    )

    verification_run_id = serializers.UUIDField(
        required=False,
        allow_null=True,
    )


class AdjudicationDecisionSerializer(serializers.ModelSerializer):
    decided_by = UserSerializer(read_only=True)

    ai_agrees = serializers.BooleanField(read_only=True)

    organization = serializers.SerializerMethodField()

    moderation_case_id = serializers.SerializerMethodField()

    def get_organization(self, obj):
        if not obj.organization:
            return None

        return {
            "id": str(obj.organization.id),
            "name": obj.organization.name,
            "slug": obj.organization.slug,
        }

    def get_moderation_case_id(
        self,
        obj,
    ):
        return str(obj.moderation_case_id) if obj.moderation_case_id else None

    class Meta:
        model = AdjudicationDecision

        fields = [
            "id",
            "claim",
            "moderation_case_id",
            "verdict",
            "canonical_claim",
            "rationale",
            "decided_by",
            "organization",
            "verification_run",
            "ai_verdict_snapshot",
            "ai_confidence_snapshot",
            "ai_summary_snapshot",
            "ai_pipeline_version_snapshot",
            "ai_agrees",
            "revision_number",
            "supersedes",
            "is_current",
            "decided_at",
        ]

        read_only_fields = fields


class AdjudicationCaseQueueOrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ["id", "name"]
        read_only_fields = fields


class AdjudicationCaseQueueClaimSerializer(serializers.ModelSerializer):
    class Meta:
        model = Claim
        fields = ["id", "claim_type", "context_text"]
        read_only_fields = fields


class AdjudicationCaseQueueDecisionSerializer(serializers.ModelSerializer):
    verdict_label = serializers.CharField(
        source="get_verdict_display",
        read_only=True,
    )

    class Meta:
        model = AdjudicationDecision
        fields = [
            "id",
            "verdict",
            "verdict_label",
            "revision_number",
            "decided_at",
        ]
        read_only_fields = fields


class AdjudicationCaseQueueSerializer(serializers.ModelSerializer):
    claim = AdjudicationCaseQueueClaimSerializer(read_only=True)
    status_label = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )
    workflow_state = serializers.SerializerMethodField()
    priority_label = serializers.CharField(
        source="get_priority_display",
        read_only=True,
    )
    evidence_review = serializers.SerializerMethodField()
    current_decision = serializers.SerializerMethodField()
    adjudication_blocked = serializers.BooleanField(
        source="has_adjudication_history",
        read_only=True,
    )

    def get_workflow_state(self, obj):
        if obj.status == ModerationCase.Status.RESOLVED:
            return "RESOLVED"
        if obj.status == ModerationCase.Status.CANCELLED:
            return "CANCELLED"
        return "ACTIVE"

    def get_evidence_review(self, obj):
        return {
            "total": obj.total_evidence,
            "verified": obj.verified_evidence,
            "rejected": obj.rejected_evidence,
            "unreviewed": obj.unreviewed_evidence,
            "active_evidence_cases": obj.active_evidence_cases,
            "all_reviewed": (
                obj.total_evidence > 0 and obj.unreviewed_evidence == 0
            ),
        }

    def get_current_decision(self, obj):
        provenance = get_claim_adjudication_provenance(obj.claim)
        decision = provenance["decision"]
        organization = self.context.get("organization")

        if (
            decision is None
            or organization is None
            or decision.organization_id != organization.id
            or not provenance["is_attributable"]
        ):
            return None

        if (
            provenance["status"] == AdjudicationProvenance.HUMAN_ADJUDICATION
            and decision.moderation_case.organization_id != organization.id
        ):
            return None

        return AdjudicationCaseQueueDecisionSerializer(decision).data

    class Meta:
        model = ModerationCase
        fields = [
            "id",
            "status",
            "status_label",
            "workflow_state",
            "priority",
            "priority_label",
            "source",
            "created_at",
            "updated_at",
            "resolved_at",
            "claim",
            "evidence_review",
            "current_decision",
            "adjudication_blocked",
        ]
        read_only_fields = fields


class AdjudicationCaseDetailUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username"]
        read_only_fields = fields


class AdjudicationCaseDetailThreadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Thread
        fields = ["id", "caption", "created_at"]
        read_only_fields = fields


class AdjudicationCaseDetailClaimSerializer(serializers.ModelSerializer):
    threads = serializers.SerializerMethodField()

    def get_threads(self, obj):
        return AdjudicationCaseDetailThreadSerializer(
            self.context["case"].adjudication_threads,
            many=True,
        ).data

    class Meta:
        model = Claim
        fields = [
            "id",
            "claim_type",
            "context_text",
            "url_link",
            "source_link",
            "media_url",
            "threads",
        ]
        read_only_fields = fields


class AdjudicationCaseDetailEvidenceSerializer(serializers.ModelSerializer):
    evidence_type_label = serializers.CharField(
        source="get_evidence_type_display",
        read_only=True,
    )
    evidence_status_label = serializers.CharField(
        source="get_evidence_status_display",
        read_only=True,
    )
    contributor = AdjudicationCaseDetailUserSerializer(read_only=True)
    reviewed_by = AdjudicationCaseDetailUserSerializer(
        source="verified_by",
        read_only=True,
    )
    reviewed_at = serializers.DateTimeField(
        source="verified_at",
        read_only=True,
    )
    review_notes = serializers.CharField(
        source="moderator_notes",
        read_only=True,
    )
    rejection_reason_label = serializers.CharField(
        source="get_rejection_reason_display",
        read_only=True,
    )
    is_current_user_contributor = serializers.SerializerMethodField()
    evidence_case_id = serializers.UUIDField(
        source="adjudication_evidence_case_id",
        read_only=True,
        allow_null=True,
    )
    review_basis = serializers.SerializerMethodField()

    def get_review_basis(self, obj):
        basis = getattr(obj, "adjudication_institutional_review_basis", None)
        if basis is None:
            return None
        return EvidenceInstitutionalReviewSerializer(basis).data

    def get_is_current_user_contributor(self, obj):
        request = self.context.get("request")
        return bool(
            request
            and request.user
            and request.user.is_authenticated
            and obj.contributor_id == request.user.id
        )

    class Meta:
        model = EvidenceSubmission
        fields = [
            "id",
            "evidence_case_id",
            "review_basis",
            "thread_id",
            "evidence_caption",
            "evidence_type",
            "evidence_type_label",
            "evidence_status",
            "evidence_status_label",
            "evidence_url",
            "submitted_at",
            "contributor",
            "reviewed_by",
            "reviewed_at",
            "review_notes",
            "rejection_reason",
            "rejection_reason_label",
            "is_current_user_contributor",
        ]
        read_only_fields = fields


class AdjudicationCaseDetailDecisionSerializer(serializers.ModelSerializer):
    verdict_label = serializers.CharField(
        source="get_verdict_display",
        read_only=True,
    )
    decided_by = serializers.SerializerMethodField()
    organization = serializers.SerializerMethodField()
    moderation_case_id = serializers.SerializerMethodField()
    verification_run_id = serializers.UUIDField(
        read_only=True,
        allow_null=True,
    )
    supersedes_id = serializers.SerializerMethodField()
    provenance = serializers.SerializerMethodField()

    @staticmethod
    def _provenance(obj):
        provenance = getattr(obj, "adjudication_provenance", None)
        if provenance is None:
            provenance = get_adjudication_decision_provenance(
                obj.claim,
                obj,
            )
        return provenance

    def get_decided_by(self, obj):
        if not self._provenance(obj)["is_attributable"]:
            return None
        if obj.decided_by is None:
            return None
        return AdjudicationCaseDetailUserSerializer(obj.decided_by).data

    def get_organization(self, obj):
        if obj.organization is None:
            return None
        return AdjudicationCaseQueueOrganizationSerializer(
            obj.organization
        ).data

    def get_moderation_case_id(self, obj):
        return str(obj.moderation_case_id) if obj.moderation_case_id else None

    def get_supersedes_id(self, obj):
        visible_ids = self.context.get("visible_decision_ids", set())
        if obj.supersedes_id in visible_ids:
            return str(obj.supersedes_id)
        return None

    def get_provenance(self, obj):
        provenance = self._provenance(obj)
        return {
            "status": provenance["status"],
            "is_attributable": provenance["is_attributable"],
        }

    class Meta:
        model = AdjudicationDecision
        fields = [
            "id",
            "moderation_case_id",
            "verification_run_id",
            "verdict",
            "verdict_label",
            "canonical_claim",
            "rationale",
            "decided_by",
            "organization",
            "revision_number",
            "supersedes_id",
            "is_current",
            "decided_at",
            "provenance",
        ]
        read_only_fields = fields


class AdjudicationCaseDetailEventSerializer(serializers.ModelSerializer):
    event_type_label = serializers.CharField(
        source="get_event_type_display",
        read_only=True,
    )
    actor = AdjudicationCaseDetailUserSerializer(read_only=True)

    class Meta:
        model = ModerationEvent
        fields = [
            "event_type",
            "event_type_label",
            "actor",
            "from_status",
            "to_status",
            "reason_code",
            "notes",
            "created_at",
        ]
        read_only_fields = fields


class AdjudicationCaseDetailSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )
    workflow_state = serializers.SerializerMethodField()
    priority_label = serializers.CharField(
        source="get_priority_display",
        read_only=True,
    )
    source_label = serializers.CharField(
        source="get_source_display",
        read_only=True,
    )
    organization = AdjudicationCaseQueueOrganizationSerializer(read_only=True)
    claim = serializers.SerializerMethodField()
    evidence_review = serializers.SerializerMethodField()
    assignment = serializers.SerializerMethodField()
    resolution = serializers.SerializerMethodField()
    current_decision = serializers.SerializerMethodField()
    decision_history = serializers.SerializerMethodField()
    events = serializers.SerializerMethodField()
    action_state = serializers.SerializerMethodField()
    drafting_handoff = serializers.SerializerMethodField()

    def get_workflow_state(self, obj):
        if obj.status == ModerationCase.Status.RESOLVED:
            return "RESOLVED"
        if obj.status == ModerationCase.Status.CANCELLED:
            return "CANCELLED"
        return "ACTIVE"

    def get_claim(self, obj):
        return AdjudicationCaseDetailClaimSerializer(
            obj.claim,
            context={"case": obj},
        ).data

    def get_evidence_review(self, obj):
        evidence = obj.adjudication_evidence
        verified = sum(
            item.evidence_status == EvidenceSubmission.EvidenceStatus.VERIFIED
            for item in evidence
        )
        rejected = sum(
            item.evidence_status == EvidenceSubmission.EvidenceStatus.REJECTED
            for item in evidence
        )
        unreviewed = sum(
            item.evidence_status == EvidenceSubmission.EvidenceStatus.UNVERIFIED
            for item in evidence
        )
        institutional_basis_count = sum(
            getattr(item, "adjudication_institutional_review_basis", None) is not None
            and item.adjudication_institutional_review_basis.disposition == item.evidence_status
            for item in evidence
        )
        return {
            "basis": "CURRENT_EVIDENCE_RECORDS",
            "total": len(evidence),
            "verified": verified,
            "rejected": rejected,
            "unreviewed": unreviewed,
            "institutional_basis_count": institutional_basis_count,
            "institutional_basis_complete": bool(
                evidence and institutional_basis_count == len(evidence)
            ),
            "active_evidence_cases": (
                obj.adjudication_active_evidence_case_count
            ),
            "all_reviewed": bool(evidence and unreviewed == 0),
            "items": AdjudicationCaseDetailEvidenceSerializer(
                evidence,
                many=True,
                context={"request": self.context.get("request")},
            ).data,
        }

    def get_assignment(self, obj):
        assignment = obj.adjudication_assignment
        if assignment is None:
            return None
        return {
            "id": str(assignment.id),
            "status": assignment.status,
            "claimed_by": (
                AdjudicationCaseDetailUserSerializer(
                    assignment.claimed_by
                ).data
                if assignment.claimed_by is not None
                else None
            ),
        }

    def get_resolution(self, obj):
        if not any(
            [
                obj.resolution_code,
                obj.resolution_summary,
                obj.resolved_by_id,
                obj.resolved_at,
            ]
        ):
            return None
        return {
            "code": obj.resolution_code,
            "summary": obj.resolution_summary,
            "resolved_by": (
                AdjudicationCaseDetailUserSerializer(obj.resolved_by).data
                if obj.resolved_by is not None
                else None
            ),
            "resolved_at": obj.resolved_at,
        }

    def _serialize_decision(self, obj, decision):
        if decision is None:
            return None
        return AdjudicationCaseDetailDecisionSerializer(
            decision,
            context={
                "visible_decision_ids": obj.adjudication_visible_decision_ids,
            },
        ).data

    def get_current_decision(self, obj):
        return self._serialize_decision(
            obj,
            obj.adjudication_current_decision,
        )

    def get_decision_history(self, obj):
        history = [
            decision
            for decision in obj.adjudication_visible_decisions
            if not decision.is_current
        ]
        return {
            "count": obj.adjudication_visible_history_count,
            "truncated": obj.adjudication_visible_history_count > len(history),
            "has_restricted_records": obj.adjudication_has_restricted_history,
            "results": AdjudicationCaseDetailDecisionSerializer(
                history,
                many=True,
                context={
                    "visible_decision_ids": (
                        obj.adjudication_visible_decision_ids
                    ),
                },
            ).data,
        }

    def get_events(self, obj):
        events = obj.adjudication_events
        return {
            "count": obj.adjudication_event_count,
            "truncated": obj.adjudication_event_count > len(events),
            "results": AdjudicationCaseDetailEventSerializer(
                events,
                many=True,
            ).data,
        }

    def get_drafting_handoff(self, obj):
        return obj.adjudication_drafting_handoff

    def get_action_state(self, obj):
        state = obj.adjudication_action_state
        return {
            "can_issue_first_decision": state["can_issue_first_decision"],
            "expected_revision": state["expected_revision"],
            "preconditions": {
                "case_id": str(state["preconditions"]["case_id"]),
                "organization_id": str(
                    state["preconditions"]["organization_id"]
                ),
                "expected_revision": state["preconditions"][
                    "expected_revision"
                ],
            },
            "blockers": state["blockers"],
        }

    class Meta:
        model = ModerationCase
        fields = [
            "id",
            "status",
            "status_label",
            "workflow_state",
            "priority",
            "priority_label",
            "source",
            "source_label",
            "created_at",
            "updated_at",
            "resolved_at",
            "organization",
            "claim",
            "evidence_review",
            "assignment",
            "resolution",
            "current_decision",
            "decision_history",
            "events",
            "action_state",
            "drafting_handoff",
        ]
        read_only_fields = fields


class FactCheckInputProtectionMixin:
    protected_fields = {
        "claim",
        "canonical_claim",
        "verdict",
        "adjudication_decision",
        "organization",
        "publication_status",
        "version",
        "edit_generation",
        "drafted_by",
        "reviewed_by",
        "published_by",
        "published_at",
        "archived_at",
    }

    def validate(self, attrs):
        supplied_protected_fields = self.protected_fields.intersection(
            self.initial_data.keys()
        )

        if supplied_protected_fields:
            raise serializers.ValidationError(
                {
                    field: ("This field is " "read-only.")
                    for field in sorted(supplied_protected_fields)
                }
            )

        return attrs


class FactCheckDraftCreateSerializer(
    FactCheckInputProtectionMixin,
    serializers.Serializer,
):
    organization_id = serializers.UUIDField()

    expected_decision_revision = serializers.IntegerField(
        min_value=1,
    )

    headline = serializers.CharField(
        max_length=300,
        allow_blank=False,
        trim_whitespace=True,
    )

    summary = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
    )

    article_body = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )
    article_body_rich = serializers.JSONField(required=False)

    source_urls = serializers.ListField(
        child=serializers.URLField(
            max_length=2000,
        ),
        required=False,
        allow_empty=True,
        default=list,
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        return _apply_rich_text_projection(
            self,
            attrs,
            rich_field="article_body_rich",
            plain_field="article_body",
            profile=PROFILE_PUBLICATION,
        )


class FactCheckDraftUpdateSerializer(
    FactCheckInputProtectionMixin,
    serializers.Serializer,
):
    organization_id = serializers.UUIDField()

    expected_edit_generation = serializers.IntegerField(
        min_value=1,
    )

    expected_decision_revision = serializers.IntegerField(
        min_value=1,
    )

    headline = serializers.CharField(
        max_length=300,
        required=False,
        allow_blank=False,
        trim_whitespace=True,
    )

    summary = serializers.CharField(
        required=False,
        allow_blank=False,
        trim_whitespace=True,
    )

    article_body = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )
    article_body_rich = serializers.JSONField(required=False)

    source_urls = serializers.ListField(
        child=serializers.URLField(
            max_length=2000,
        ),
        required=False,
        allow_empty=True,
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        attrs = _apply_rich_text_projection(
            self,
            attrs,
            rich_field="article_body_rich",
            plain_field="article_body",
            profile=PROFILE_PUBLICATION,
        )

        editable_fields = {
            "headline",
            "summary",
            "article_body",
            "article_body_rich",
            "source_urls",
        }
        if not editable_fields.intersection(attrs):
            raise serializers.ValidationError(
                "At least one editable field " "must be provided."
            )

        return attrs


class EditorialRevisionDraftCreateSerializer(
    FactCheckInputProtectionMixin,
    serializers.Serializer,
):
    organization_id = serializers.UUIDField()
    expected_predecessor_version = serializers.IntegerField(min_value=1)
    expected_decision_revision = serializers.IntegerField(min_value=1)
    revision_reason = serializers.CharField(
        max_length=2000,
        allow_blank=False,
        trim_whitespace=True,
    )
    headline = serializers.CharField(
        max_length=300,
        required=False,
        allow_blank=False,
        trim_whitespace=True,
    )
    summary = serializers.CharField(
        required=False,
        allow_blank=False,
        trim_whitespace=True,
    )
    article_body = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )
    article_body_rich = serializers.JSONField(required=False)
    source_urls = serializers.ListField(
        child=serializers.URLField(max_length=2000),
        required=False,
        allow_empty=True,
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        return _apply_rich_text_projection(
            self,
            attrs,
            rich_field="article_body_rich",
            plain_field="article_body",
            profile=PROFILE_PUBLICATION,
        )


class EditorialRevisionPublishSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    expected_predecessor_version = serializers.IntegerField(min_value=1)
    expected_revision_version = serializers.IntegerField(min_value=1)
    expected_edit_generation = serializers.IntegerField(min_value=1)
    expected_decision_revision = serializers.IntegerField(min_value=1)


class FactCheckTransitionSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    expected_edit_generation = serializers.IntegerField(min_value=1)
    expected_decision_revision = serializers.IntegerField(min_value=1)


class FactCheckRecoverySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    expected_edit_generation = serializers.IntegerField(min_value=1)
    reason = serializers.CharField(
        max_length=2000,
        allow_blank=False,
        trim_whitespace=True,
    )


class PublicationWorkflowQueueQuerySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    queue = serializers.ChoiceField(choices=["DRAFTING", "REVIEW"])
    view = serializers.ChoiceField(
        choices=["ACTIVE", "ARCHIVED"],
        default="ACTIVE",
    )
    workflow_kind = serializers.ChoiceField(
        choices=["INITIAL", "EDITORIAL_REVISION", "ALL"],
        default="INITIAL",
    )
    limit = serializers.IntegerField(default=20, min_value=1, max_value=100)
    offset = serializers.IntegerField(default=0, min_value=0)

    def validate(self, attrs):
        if attrs["view"] == "ARCHIVED" and attrs["queue"] != "DRAFTING":
            raise serializers.ValidationError(
                {"view": "Archived publication work is only available in Drafting."}
            )
        return attrs


class PublicationWorkflowDetailQuerySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    workflow_kind = serializers.ChoiceField(
        choices=["INITIAL", "EDITORIAL_REVISION", "ALL"],
        default="INITIAL",
    )


class PublicationWorkflowActorSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()


class PublicationWorkflowAbandonmentSerializer(serializers.Serializer):
    abandoned_at = serializers.DateTimeField()
    abandoned_by = PublicationWorkflowActorSerializer(allow_null=True)
    reason = serializers.CharField(allow_blank=True)


class PublicationWorkflowOrganizationSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    slug = serializers.SlugField()


class PublicationWorkflowClaimSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    claim_type = serializers.CharField()
    context_text = serializers.CharField(allow_blank=True, allow_null=True)
    url_link = serializers.URLField(allow_null=True, required=False)
    source_link = serializers.URLField(allow_null=True, required=False)
    media_url = serializers.CharField(allow_null=True, required=False)


class PublicationWorkflowDecisionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    revision_number = serializers.IntegerField()
    canonical_claim = serializers.CharField(allow_blank=True)
    verdict = serializers.CharField()
    rationale = serializers.CharField(allow_blank=True)
    decided_at = serializers.DateTimeField()
    decided_by = PublicationWorkflowActorSerializer(allow_null=True)
    is_current = serializers.BooleanField()


class PublicationWorkflowBlockerSerializer(serializers.Serializer):
    code = serializers.CharField()
    detail = serializers.CharField()


class PublicationWorkflowSourceSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    url = serializers.URLField()
    title = serializers.CharField(allow_blank=True, allow_null=True)
    source_type = serializers.CharField()
    source_origin = serializers.ChoiceField(
        choices=[
            "DECISION_EVIDENCE",
            "ORGANIZATION_EDITORIAL",
            "LEGACY_IMPORT",
            "UNKNOWN",
        ]
    )
    provenance = serializers.ChoiceField(choices=["SEALED_EVIDENCE", "EDITORIAL"])
    immutable = serializers.BooleanField()
    is_editorially_selected = serializers.BooleanField(allow_null=True)
    added_by = PublicationWorkflowActorSerializer(allow_null=True)
    captured_evidence_ids = serializers.ListField(
        child=serializers.UUIDField(),
    )


class PublicationWorkflowSealedEvidenceEntrySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    thread_id = serializers.UUIDField()
    evidence_status = serializers.CharField()
    evidence_type = serializers.CharField(allow_blank=True, allow_null=True)
    evidence_caption = serializers.CharField(allow_blank=True, allow_null=True)
    evidence_url = serializers.CharField(allow_blank=True, allow_null=True)
    contributor_id = serializers.CharField()
    reviewer_id = serializers.CharField(allow_null=True)
    submitted_at = serializers.CharField(allow_null=True)
    reviewed_at = serializers.CharField(allow_null=True)
    moderator_notes = serializers.CharField(allow_blank=True, allow_null=True)
    rejection_reason = serializers.CharField(allow_blank=True, allow_null=True)


class PublicationWorkflowSealedEvidenceSerializer(serializers.Serializer):
    basis = serializers.ChoiceField(choices=["SEALED_DECISION_EVIDENCE"])
    decision_snapshot_id = serializers.UUIDField()
    schema_version = serializers.IntegerField()
    captured_at = serializers.DateTimeField()
    count = serializers.IntegerField()
    entries = PublicationWorkflowSealedEvidenceEntrySerializer(many=True)


class PublicationWorkflowConcurrencySerializer(serializers.Serializer):
    edit_generation = serializers.IntegerField(allow_null=True)
    article_version = serializers.IntegerField(allow_null=True)
    decision_revision = serializers.IntegerField()
    predecessor_version = serializers.IntegerField(allow_null=True)


class PublicationWorkflowRevisionPredecessorSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    version = serializers.IntegerField()
    headline = serializers.CharField(allow_blank=True)
    published_at = serializers.DateTimeField(allow_null=True)


class PublicationWorkflowRevisionSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["EDITORIAL_REVISION"])
    reason = serializers.CharField()
    requested_by = PublicationWorkflowActorSerializer(allow_null=True)
    requested_at = serializers.DateTimeField()
    predecessor = PublicationWorkflowRevisionPredecessorSerializer()


class PublicationWorkflowListArticleSerializer(serializers.Serializer):
    publication_status = serializers.CharField()
    version = serializers.IntegerField()
    edit_generation = serializers.IntegerField()
    headline = serializers.CharField(allow_blank=True)
    summary = serializers.CharField(allow_blank=True)


class PublicationWorkflowDetailArticleSerializer(
    PublicationWorkflowListArticleSerializer
):
    article_body = serializers.CharField(allow_blank=True)
    article_body_rich = serializers.JSONField(allow_null=True)


class PublicationWorkflowLifecycleSerializer(serializers.Serializer):
    actionable_at = serializers.DateTimeField()
    created_at = serializers.DateTimeField(allow_null=True)
    updated_at = serializers.DateTimeField(allow_null=True)
    drafted_at = serializers.DateTimeField(allow_null=True)
    drafted_by = PublicationWorkflowActorSerializer(allow_null=True)
    submitted_for_review_at = serializers.DateTimeField(allow_null=True)
    reviewed_at = serializers.DateTimeField(allow_null=True)
    reviewed_by = PublicationWorkflowActorSerializer(allow_null=True)
    published_at = serializers.DateTimeField(allow_null=True)
    published_by = PublicationWorkflowActorSerializer(allow_null=True)
    archived_at = serializers.DateTimeField(allow_null=True)


class PublicationWorkflowListItemSerializer(serializers.Serializer):
    resource_type = serializers.ChoiceField(
        choices=["ELIGIBLE_CLAIM", "FACT_CHECK"]
    )
    resource_id = serializers.UUIDField()
    workflow_kind = serializers.ChoiceField(
        choices=["INITIAL", "EDITORIAL_REVISION"]
    )
    revision = PublicationWorkflowRevisionSerializer(allow_null=True)
    fact_check_id = serializers.UUIDField(allow_null=True)
    organization = PublicationWorkflowOrganizationSerializer()
    claim = PublicationWorkflowClaimSerializer()
    decision = PublicationWorkflowDecisionSerializer()
    article = PublicationWorkflowListArticleSerializer(allow_null=True)
    lifecycle = PublicationWorkflowLifecycleSerializer()
    concurrency = PublicationWorkflowConcurrencySerializer()
    abandonment = PublicationWorkflowAbandonmentSerializer(allow_null=True)
    allowed_actions = serializers.ListField(child=serializers.CharField())
    blockers = PublicationWorkflowBlockerSerializer(many=True)


class PublicationWorkflowDetailSerializer(PublicationWorkflowListItemSerializer):
    article = PublicationWorkflowDetailArticleSerializer(allow_null=True)
    id = serializers.UUIDField(allow_null=True)
    claim_id = serializers.UUIDField()
    adjudication_decision_id = serializers.UUIDField()
    canonical_claim = serializers.CharField(allow_blank=True)
    verdict = serializers.CharField()
    headline = serializers.CharField(allow_blank=True, allow_null=True)
    summary = serializers.CharField(allow_blank=True, allow_null=True)
    article_body = serializers.CharField(allow_blank=True, allow_null=True)
    article_body_rich = serializers.JSONField(allow_null=True)
    publication_status = serializers.CharField(allow_null=True)
    version = serializers.IntegerField(allow_null=True)
    edit_generation = serializers.IntegerField(allow_null=True)
    sources = serializers.ListField(child=serializers.URLField())
    source_items = PublicationWorkflowSourceSerializer(many=True)
    drafted_by = PublicationWorkflowActorSerializer(allow_null=True)
    submitted_for_review_at = serializers.DateTimeField(allow_null=True)
    reviewed_by = PublicationWorkflowActorSerializer(allow_null=True)
    reviewed_at = serializers.DateTimeField(allow_null=True)
    published_by = PublicationWorkflowActorSerializer(allow_null=True)
    published_at = serializers.DateTimeField(allow_null=True)
    archived_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField(allow_null=True)
    updated_at = serializers.DateTimeField(allow_null=True)
    sealed_evidence = PublicationWorkflowSealedEvidenceSerializer(allow_null=True)


class PublicationWorkflowPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    limit = serializers.IntegerField()
    offset = serializers.IntegerField()
    organization = PublicationWorkflowOrganizationSerializer()
    results = PublicationWorkflowListItemSerializer(many=True)


class OrganizationPublicationLibraryQuerySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    search = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
        max_length=120,
        default="",
    )
    limit = serializers.IntegerField(default=20, min_value=1, max_value=100)
    offset = serializers.IntegerField(default=0, min_value=0)


class OrganizationPublicationDetailQuerySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()


class FactualCorrectionCollectionQuerySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    status = serializers.ChoiceField(
        choices=["ACTIVE", "COMPLETED", "CANCELLED", "ALL"],
        default="ACTIVE",
    )
    limit = serializers.IntegerField(default=20, min_value=1, max_value=100)
    offset = serializers.IntegerField(default=0, min_value=0)


class FactualCorrectionDetailQuerySerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()


class FactualCorrectionRequestMutationSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    expected_predecessor_version = serializers.IntegerField(min_value=1)
    expected_decision_revision = serializers.IntegerField(min_value=1)
    correction_reason = serializers.CharField(
        max_length=2000,
        allow_blank=False,
        trim_whitespace=True,
    )


class FactualCorrectionEvidenceReviewSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    evidence_status = serializers.ChoiceField(
        choices=[
            EvidenceSubmission.EvidenceStatus.VERIFIED,
            EvidenceSubmission.EvidenceStatus.REJECTED,
        ]
    )
    expected_evidence_status = serializers.ChoiceField(
        choices=EvidenceSubmission.EvidenceStatus.values
    )
    expected_case_id = serializers.UUIDField(required=False, allow_null=True)
    moderator_notes = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
        max_length=2000,
        default="",
    )
    rejection_reason = serializers.ChoiceField(
        choices=EvidenceSubmission.RejectionReason.values,
        required=False,
        allow_null=True,
    )
    expected_predecessor_version = serializers.IntegerField(min_value=1)
    expected_decision_revision = serializers.IntegerField(min_value=1)


class FactualCorrectionProposalSaveSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    expected_proposal_version = serializers.IntegerField(min_value=0)
    expected_predecessor_version = serializers.IntegerField(min_value=1)
    expected_decision_revision = serializers.IntegerField(min_value=1)
    proposed_verdict = serializers.ChoiceField(
        choices=AdjudicationDecision.Verdict.values
    )
    proposed_canonical_claim = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
    )
    proposed_rationale = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
    )
    headline = serializers.CharField(
        max_length=300,
        allow_blank=False,
        trim_whitespace=True,
    )
    summary = serializers.CharField(allow_blank=False, trim_whitespace=True)
    article_body = serializers.CharField(
        required=False,
        allow_blank=False,
        trim_whitespace=True,
    )
    article_body_rich = serializers.JSONField(required=False)
    source_urls = serializers.ListField(
        child=serializers.URLField(max_length=2000),
        allow_empty=False,
    )
    verification_run_id = serializers.UUIDField(required=False, allow_null=True)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        attrs = _apply_rich_text_projection(
            self,
            attrs,
            rich_field="article_body_rich",
            plain_field="article_body",
            profile=PROFILE_PUBLICATION,
        )
        if not attrs.get("article_body"):
            raise serializers.ValidationError(
                {"article_body": "Article body is required."}
            )
        return attrs


class FactualCorrectionConcurrencyMutationSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    expected_proposal_version = serializers.IntegerField(min_value=1)
    expected_predecessor_version = serializers.IntegerField(min_value=1)
    expected_decision_revision = serializers.IntegerField(min_value=1)


class FactualCorrectionCancelSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    expected_proposal_version = serializers.IntegerField(min_value=0)
    expected_predecessor_version = serializers.IntegerField(min_value=1)
    expected_decision_revision = serializers.IntegerField(min_value=1)
    cancellation_reason = serializers.CharField(
        max_length=2000,
        allow_blank=False,
        trim_whitespace=True,
    )


class OrganizationPublicationClaimSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    canonical_claim = serializers.CharField(allow_blank=True)


class OrganizationPublicationLineageSummarySerializer(serializers.Serializer):
    has_predecessor = serializers.BooleanField()
    previous_versions_count = serializers.IntegerField(min_value=0)


class OrganizationPublicationConcurrencySerializer(serializers.Serializer):
    predecessor_version = serializers.IntegerField(min_value=1)
    decision_revision = serializers.IntegerField(min_value=1)


class OrganizationPublicationListItemSerializer(serializers.Serializer):
    publication_id = serializers.UUIDField()
    current_publication_id = serializers.UUIDField()
    history_state = serializers.ChoiceField(choices=["CURRENT"])
    record_state = serializers.ChoiceField(
        choices=["SEALED", "LEGACY_UNSEALED", "INVALID_SEAL"]
    )
    publication_status = serializers.ChoiceField(choices=["PUBLISHED"])
    version = serializers.IntegerField(min_value=1)
    revision_kind = serializers.ChoiceField(
        choices=["INITIAL", "EDITORIAL_REVISION", "FACTUAL_CORRECTION"]
    )
    claim = OrganizationPublicationClaimSerializer()
    verdict = serializers.CharField()
    headline = serializers.CharField(allow_blank=True)
    summary = serializers.CharField(allow_blank=True)
    published_at = serializers.DateTimeField(allow_null=True)
    published_by = PublicationWorkflowActorSerializer(allow_null=True)
    lineage = OrganizationPublicationLineageSummarySerializer()
    concurrency = OrganizationPublicationConcurrencySerializer()
    allowed_actions = serializers.ListField(child=serializers.CharField())
    blockers = PublicationWorkflowBlockerSerializer(many=True)


class OrganizationPublicationPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    limit = serializers.IntegerField()
    offset = serializers.IntegerField()
    organization = PublicationWorkflowOrganizationSerializer()
    results = OrganizationPublicationListItemSerializer(many=True)


class OrganizationPublicationDecisionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    revision_number = serializers.IntegerField(min_value=1)
    canonical_claim = serializers.CharField(allow_blank=True)
    verdict = serializers.CharField()
    rationale = serializers.CharField(allow_blank=True)
    decided_by = PublicationWorkflowActorSerializer(allow_null=True)
    decided_at = serializers.DateTimeField()


class OrganizationPublicationArticleSerializer(serializers.Serializer):
    headline = serializers.CharField(allow_blank=True)
    summary = serializers.CharField(allow_blank=True)
    article_body = serializers.CharField(allow_blank=True)
    article_body_rich = serializers.JSONField(allow_null=True)
    version = serializers.IntegerField(min_value=1)
    revision_kind = serializers.ChoiceField(
        choices=["INITIAL", "EDITORIAL_REVISION", "FACTUAL_CORRECTION"]
    )
    publication_status = serializers.ChoiceField(
        choices=["PUBLISHED", "ARCHIVED"]
    )


class OrganizationPublicationLineageItemSerializer(serializers.Serializer):
    publication_id = serializers.UUIDField()
    version = serializers.IntegerField(min_value=1)
    revision_kind = serializers.ChoiceField(
        choices=["INITIAL", "EDITORIAL_REVISION", "FACTUAL_CORRECTION"]
    )
    headline = serializers.CharField(allow_blank=True)
    published_at = serializers.DateTimeField(allow_null=True)
    published_by = PublicationWorkflowActorSerializer(allow_null=True)
    history_state = serializers.ChoiceField(choices=["CURRENT", "SUPERSEDED"])
    revision_reason = serializers.CharField(allow_null=True, allow_blank=True)


class OrganizationPublicationIdentitySerializer(serializers.Serializer):
    publication_id = serializers.UUIDField()
    version = serializers.IntegerField(min_value=1)


class OrganizationPublicationRevisionSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(
        choices=["EDITORIAL_REVISION", "FACTUAL_CORRECTION"]
    )
    reason = serializers.CharField(allow_null=True, allow_blank=True)
    requested_by = PublicationWorkflowActorSerializer(allow_null=True)
    requested_at = serializers.DateTimeField(allow_null=True)
    predecessor = OrganizationPublicationIdentitySerializer(allow_null=True)


class OrganizationPublicationDetailConcurrencySerializer(serializers.Serializer):
    predecessor_version = serializers.IntegerField(min_value=1)
    article_version = serializers.IntegerField(min_value=1)
    edit_generation = serializers.IntegerField(min_value=1)
    decision_revision = serializers.IntegerField(min_value=1)


class FactualCorrectionConcurrencySerializer(serializers.Serializer):
    expected_predecessor_version = serializers.IntegerField(min_value=1)
    expected_decision_revision = serializers.IntegerField(min_value=1)
    expected_proposal_version = serializers.IntegerField(min_value=0)


class FactualCorrectionPublicationWorkflowSerializer(serializers.Serializer):
    active_request_id = serializers.UUIDField(allow_null=True)
    allowed_actions = serializers.ListField(child=serializers.CharField())
    blockers = serializers.DictField(
        child=serializers.ListField(child=PublicationWorkflowBlockerSerializer())
    )
    concurrency = FactualCorrectionConcurrencySerializer()


class OrganizationPublicationDetailSerializer(serializers.Serializer):
    selected_publication_id = serializers.UUIDField()
    current_publication_id = serializers.UUIDField()
    history_state = serializers.ChoiceField(choices=["CURRENT", "SUPERSEDED"])
    record_state = serializers.ChoiceField(
        choices=["SEALED", "LEGACY_UNSEALED", "INVALID_SEAL"]
    )
    organization = PublicationWorkflowOrganizationSerializer()
    claim = OrganizationPublicationClaimSerializer()
    decision = OrganizationPublicationDecisionSerializer()
    article = OrganizationPublicationArticleSerializer()
    source_items = PublicationWorkflowSourceSerializer(many=True)
    sealed_evidence = PublicationWorkflowSealedEvidenceSerializer(allow_null=True)
    published_by = PublicationWorkflowActorSerializer(allow_null=True)
    published_at = serializers.DateTimeField(allow_null=True)
    revision = OrganizationPublicationRevisionSerializer(allow_null=True)
    lineage = OrganizationPublicationLineageItemSerializer(many=True)
    predecessor = OrganizationPublicationIdentitySerializer(allow_null=True)
    successor = OrganizationPublicationIdentitySerializer(allow_null=True)
    concurrency = OrganizationPublicationDetailConcurrencySerializer()
    allowed_actions = serializers.ListField(child=serializers.CharField())
    blockers = PublicationWorkflowBlockerSerializer(many=True)
    factual_correction_workflow = FactualCorrectionPublicationWorkflowSerializer()


class FactualCorrectionRequestReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=["ACTIVE", "COMPLETED", "CANCELLED"])
    correction_reason = serializers.CharField()
    requested_at = serializers.DateTimeField()
    requested_by = PublicationWorkflowActorSerializer()
    updated_at = serializers.DateTimeField()


class FactualCorrectionPredecessorPublicationSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    version = serializers.IntegerField(min_value=1)
    headline = serializers.CharField(allow_blank=True)
    summary = serializers.CharField(allow_blank=True)
    publication_status = serializers.CharField()
    revision_kind = serializers.CharField(allow_null=True)
    published_at = serializers.DateTimeField(allow_null=True)


class FactualCorrectionCaseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.CharField()
    priority = serializers.CharField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
    resolved_at = serializers.DateTimeField(allow_null=True)
    resolved_by = PublicationWorkflowActorSerializer(allow_null=True)
    resolution_code = serializers.CharField(allow_blank=True, allow_null=True)
    resolution_summary = serializers.CharField(allow_blank=True, allow_null=True)


class FactualCorrectionReviewProvenanceSerializer(serializers.Serializer):
    review_event_id = serializers.UUIDField()
    evidence_case_id = serializers.UUIDField()
    reviewed_by = PublicationWorkflowActorSerializer(allow_null=True)
    reviewed_at = serializers.DateTimeField()
    previous_evidence_status = serializers.CharField(allow_null=True)
    new_evidence_status = serializers.CharField(allow_null=True)
    is_reaffirmation = serializers.BooleanField()
    moderator_notes = serializers.CharField(allow_blank=True, allow_null=True)
    rejection_reason = serializers.CharField(allow_blank=True, allow_null=True)


class FactualCorrectionEvidenceItemSerializer(serializers.Serializer):
    evidence_id = serializers.UUIDField()
    evidence_case_id = serializers.UUIDField(allow_null=True)
    evidence_caption = serializers.CharField(allow_blank=True, allow_null=True)
    evidence_url = serializers.CharField(allow_blank=True, allow_null=True)
    evidence_type = serializers.CharField(allow_blank=True, allow_null=True)
    evidence_status = serializers.CharField()
    moderator_notes = serializers.CharField(allow_blank=True, allow_null=True)
    rejection_reason = serializers.CharField(allow_blank=True, allow_null=True)
    submitted_at = serializers.DateTimeField()
    contributor = PublicationWorkflowActorSerializer()
    correction_review = FactualCorrectionReviewProvenanceSerializer(allow_null=True)
    has_qualifying_correction_review = serializers.BooleanField()
    is_reaffirmation = serializers.BooleanField()
    allowed_actions = serializers.ListField(child=serializers.CharField())


class FactualCorrectionEvidenceProjectionSerializer(serializers.Serializer):
    count = serializers.IntegerField(min_value=0)
    reviewed_count = serializers.IntegerField(min_value=0)
    is_complete = serializers.BooleanField()
    has_active_evidence_case = serializers.BooleanField()
    items = FactualCorrectionEvidenceItemSerializer(many=True)


class FactualCorrectionEligibleVerificationRunSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    pipeline_version = serializers.CharField()
    completed_at = serializers.DateTimeField()
    evidence_count = serializers.IntegerField(min_value=0)


class FactualCorrectionProposalReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=["DRAFT", "PREPARED"])
    version = serializers.IntegerField(min_value=1)
    proposed_verdict = serializers.CharField()
    proposed_canonical_claim = serializers.CharField()
    proposed_rationale = serializers.CharField()
    headline = serializers.CharField()
    summary = serializers.CharField()
    article_body = serializers.CharField()
    article_body_rich = serializers.JSONField(allow_null=True)
    source_urls = serializers.ListField(child=serializers.URLField())
    verification_run_id = serializers.UUIDField(allow_null=True)
    prepared_by = PublicationWorkflowActorSerializer(allow_null=True)
    prepared_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class FactualCorrectionDetailSerializer(serializers.Serializer):
    workflow_kind = serializers.ChoiceField(choices=["FACTUAL_CORRECTION"])
    request = FactualCorrectionRequestReadSerializer()
    organization = PublicationWorkflowOrganizationSerializer()
    claim = PublicationWorkflowClaimSerializer()
    predecessor_publication = FactualCorrectionPredecessorPublicationSerializer()
    predecessor_decision = PublicationWorkflowDecisionSerializer()
    current_decision = PublicationWorkflowDecisionSerializer(allow_null=True)
    completed_publication = FactualCorrectionPredecessorPublicationSerializer(
        allow_null=True
    )
    sealed_predecessor_evidence = PublicationWorkflowSealedEvidenceSerializer(
        allow_null=True
    )
    correction_case = FactualCorrectionCaseSerializer()
    evidence_review = FactualCorrectionEvidenceProjectionSerializer()
    proposal = FactualCorrectionProposalReadSerializer(allow_null=True)
    eligible_verification_runs = FactualCorrectionEligibleVerificationRunSerializer(
        many=True
    )
    stage = serializers.ChoiceField(
        choices=[
            "EVIDENCE_REVIEW",
            "PROPOSAL_DRAFT",
            "PREPARED",
            "COMPLETED",
            "CANCELLED",
        ]
    )
    allowed_actions = serializers.ListField(child=serializers.CharField())
    blockers = serializers.DictField(
        child=serializers.ListField(child=PublicationWorkflowBlockerSerializer())
    )
    concurrency = FactualCorrectionConcurrencySerializer()


class FactualCorrectionQueueItemSerializer(serializers.Serializer):
    request_id = serializers.UUIDField()
    request_status = serializers.ChoiceField(
        choices=["ACTIVE", "COMPLETED", "CANCELLED"]
    )
    workflow_kind = serializers.ChoiceField(choices=["FACTUAL_CORRECTION"])
    stage = serializers.ChoiceField(
        choices=[
            "EVIDENCE_REVIEW",
            "PROPOSAL_DRAFT",
            "PREPARED",
            "COMPLETED",
            "CANCELLED",
        ]
    )
    correction_reason = serializers.CharField()
    requested_at = serializers.DateTimeField()
    requested_by = PublicationWorkflowActorSerializer()
    claim = PublicationWorkflowClaimSerializer()
    predecessor_publication = FactualCorrectionPredecessorPublicationSerializer()
    predecessor_decision = PublicationWorkflowDecisionSerializer()
    current_decision = PublicationWorkflowDecisionSerializer(allow_null=True)
    completed_publication = FactualCorrectionPredecessorPublicationSerializer(
        allow_null=True
    )
    correction_case = FactualCorrectionCaseSerializer()
    proposal = FactualCorrectionProposalReadSerializer(allow_null=True)
    allowed_actions = serializers.ListField(child=serializers.CharField())
    concurrency = FactualCorrectionConcurrencySerializer()


class FactualCorrectionPageSerializer(serializers.Serializer):
    count = serializers.IntegerField(min_value=0)
    limit = serializers.IntegerField(min_value=1)
    offset = serializers.IntegerField(min_value=0)
    organization = PublicationWorkflowOrganizationSerializer()
    results = FactualCorrectionQueueItemSerializer(many=True)


class OfficialFactCheckSourceSerializer(serializers.ModelSerializer):
    added_by = UserSerializer(read_only=True)

    evidence_submission_id = serializers.SerializerMethodField()

    def get_evidence_submission_id(
        self,
        obj,
    ):
        if not obj.evidence_submission_id:
            return None

        return str(obj.evidence_submission_id)

    class Meta:
        model = OfficialFactCheckSource

        fields = [
            "id",
            "url",
            "title",
            "source_type",
            "evidence_submission_id",
            "added_by",
            "created_at",
        ]

        read_only_fields = fields


class OfficialFactCheckSerializer(serializers.ModelSerializer):
    organization = serializers.SerializerMethodField()

    claim_id = serializers.SerializerMethodField()

    adjudication_decision_id = serializers.SerializerMethodField()

    source_thread_id = serializers.SerializerMethodField()

    drafted_by = UserSerializer(read_only=True)

    reviewed_by = UserSerializer(read_only=True)

    published_by = UserSerializer(read_only=True)

    source_items = OfficialFactCheckSourceSerializer(
        many=True,
        read_only=True,
    )

    def get_claim_id(
        self,
        obj,
    ):
        return str(obj.claim_id) if obj.claim_id else None

    def get_adjudication_decision_id(
        self,
        obj,
    ):
        return (
            str(obj.adjudication_decision_id) if obj.adjudication_decision_id else None
        )

    def get_source_thread_id(
        self,
        obj,
    ):
        return str(obj.source_thread_id) if obj.source_thread_id else None

    def get_organization(
        self,
        obj,
    ):
        if not obj.organization:
            return None

        return {
            "id": str(obj.organization.id),
            "name": (obj.organization.name),
            "slug": (obj.organization.slug),
        }

    class Meta:
        model = OfficialFactCheck

        fields = [
            "id",
            "claim_id",
            "adjudication_decision_id",
            "organization",
            "canonical_claim",
            "verdict",
            "headline",
            "summary",
            "article_body",
            "publication_status",
            "version",
            "sources",
            "source_items",
            "drafted_by",
            "submitted_for_review_at",
            "reviewed_by",
            "reviewed_at",
            "published_by",
            "published_at",
            "archived_at",
            "source_thread_id",
            "created_at",
            "updated_at",
        ]

        read_only_fields = fields


class VoteSerializer(serializers.ModelSerializer):
    voter = UserSerializer(read_only=True)

    class Meta:
        model = Vote
        fields = [
            "id",
            "evidence",
            "voter",
            "vote_value",
            "vote_trust_snapshot",
            "vote_resolved_actions_snapshot",
            "vote_validated_actions_snapshot",
            "vote_reputation_weight_snapshot",
            "voted_at",
        ]
        read_only_fields = [
            "id",
            "voter",
            "vote_trust_snapshot",
            "vote_resolved_actions_snapshot",
            "vote_validated_actions_snapshot",
            "vote_reputation_weight_snapshot",
            "voted_at",
        ]

    def validate(self, attrs):
        if self.instance and "evidence" in attrs:
            raise serializers.ValidationError(
                {"evidence": "Cannot be changed after vote creation."}
            )
        return attrs


class ClaimMatchSerializer(serializers.Serializer):
    """Serializer for claim match/deduplication responses."""

    match_type = serializers.ChoiceField(
        choices=[
            "resolved",
            "has_thread",
            "has_verdict",
            "no_verdict",
        ],
        help_text=(
            "Claim-cache state: authoritative "
            "resolution, active community "
            "thread, AI-only result, or no "
            "verdict."
        ),
    )
    claim_id = serializers.CharField()
    claim_type = serializers.CharField()
    verdict = serializers.CharField(allow_null=True)
    ai_verdict = serializers.CharField(allow_null=True)
    final_verdict = serializers.CharField(allow_null=True)
    summary = serializers.CharField(allow_null=True)
    confidence_score = serializers.FloatField(allow_null=True)
    source_type = serializers.CharField(allow_null=True)
    source_url = serializers.CharField(allow_null=True)
    is_ai_generated = serializers.BooleanField()
    thread_id = serializers.CharField(allow_null=True)
    thread_status = serializers.CharField(allow_null=True)
    moderator_notes = serializers.CharField(allow_null=True)
    score_context = serializers.CharField(allow_null=True, required=False)
    confidence_explanation = serializers.JSONField(required=False, allow_null=True)
    sources = serializers.JSONField(
        required=False,
    )

    resolution_source = serializers.ChoiceField(
        choices=[
            "OFFICIAL_FACT_CHECK",
            "ADJUDICATION",
            "COMMUNITY_THREAD",
            "AI",
        ],
        required=False,
        allow_null=True,
    )

    adjudication_review = serializers.JSONField(
        required=False,
        allow_null=True,
    )

    official_fact_check = serializers.JSONField(
        required=False,
        allow_null=True,
    )

    related_fact_checks = serializers.JSONField(
        required=False,
    )


class _ExplicitTimezoneDateTimeField(serializers.DateTimeField):
    default_error_messages = {
        "invalid": "Use an ISO-8601 datetime with Z or an explicit UTC offset.",
    }

    def get_value(self, dictionary):
        # An explicitly blank query parameter is invalid, not an omitted field.
        return dictionary.get(self.field_name, serializers.empty)

    def to_internal_value(self, data):
        # Parse the supplied zone before DRF can apply Django's current timezone.
        if not isinstance(data, str):
            self.fail("invalid")
        try:
            value = parse_datetime(data)
            if value is None or value.utcoffset() is None:
                self.fail("invalid")
            return value.astimezone(datetime_timezone.utc)
        except (ValueError, OverflowError):
            self.fail("invalid")


class OrganizationVerificationMetricsQuerySerializer(serializers.Serializer):
    created_after = _ExplicitTimezoneDateTimeField(required=False)
    created_before = _ExplicitTimezoneDateTimeField(required=False)

    def to_internal_value(self, data):
        unknown = sorted(set(data.keys()) - set(self.fields))
        if unknown:
            raise serializers.ValidationError(
                {key: ["Unknown query parameter."] for key in unknown}
            )
        return super().to_internal_value(data)

    def validate(self, attrs):
        if ("created_after" in attrs) != ("created_before" in attrs):
            raise serializers.ValidationError(
                "created_after and created_before must be supplied together."
            )
        if "created_after" not in attrs:
            return attrs
        created_after = attrs["created_after"]
        created_before = attrs["created_before"]
        if created_after > created_before:
            raise serializers.ValidationError({
                "created_before": "created_before must be at or after created_after.",
            })
        if (created_before.date() - created_after.date()).days + 1 > 90:
            raise serializers.ValidationError({
                "created_before": "The time window may intersect at most 90 UTC calendar dates.",
            })
        return attrs


class _StrictAccountabilityQuerySerializer(serializers.Serializer):
    resource_id = serializers.CharField(required=False, allow_blank=True)
    actor = serializers.CharField(required=False, allow_blank=True)
    created_after = serializers.DateTimeField(required=False, allow_null=True)
    created_before = serializers.DateTimeField(required=False, allow_null=True)
    limit = serializers.IntegerField(default=25, min_value=1, max_value=100)
    offset = serializers.IntegerField(default=0, min_value=0)

    def to_internal_value(self, data):
        unknown = sorted(set(data.keys()) - set(self.fields))
        if unknown:
            raise serializers.ValidationError(
                {key: ["Unknown query parameter."] for key in unknown}
            )
        return super().to_internal_value(data)

    def validate(self, attrs):
        created_after = attrs.get("created_after")
        created_before = attrs.get("created_before")
        if created_after and created_before and created_after > created_before:
            raise serializers.ValidationError(
                {
                    "created_before": (
                        "created_before must be at or after created_after."
                    )
                }
            )
        return attrs


_ORGANIZATION_RESOURCE_CHOICES = [
    (value, label)
    for value, label in AccountabilityEvent.ResourceType.choices
    if any(
        value in ACCOUNTABILITY_DOMAIN_RESOURCES[domain]
        for domain in ORGANIZATION_DOMAINS
    )
]


class OrganizationAccountabilityQuerySerializer(
    _StrictAccountabilityQuerySerializer
):
    organization_id = serializers.UUIDField()
    domain = serializers.ChoiceField(
        choices=[(value, ACCOUNTABILITY_DOMAIN_LABELS[value]) for value in ORGANIZATION_DOMAINS],
        required=False,
        allow_blank=True,
    )
    action_type = serializers.ChoiceField(
        choices=[
            (value, dict(AccountabilityEvent.ActionType.choices)[value])
            for value in ORGANIZATION_ACTIONS
        ],
        required=False,
        allow_blank=True,
    )
    resource_type = serializers.ChoiceField(
        choices=_ORGANIZATION_RESOURCE_CHOICES,
        required=False,
        allow_blank=True,
    )


class PlatformAccountabilityQuerySerializer(_StrictAccountabilityQuerySerializer):
    domain = serializers.ChoiceField(
        choices=[
            (
                AccountabilityDomain.SAFETY,
                ACCOUNTABILITY_DOMAIN_LABELS[AccountabilityDomain.SAFETY],
            )
        ],
        required=False,
        allow_blank=True,
    )
    action_type = serializers.ChoiceField(
        choices=[
            (value, dict(AccountabilityEvent.ActionType.choices)[value])
            for value in SAFETY_ACTIONS
        ],
        required=False,
        allow_blank=True,
    )
    resource_type = serializers.ChoiceField(
        choices=[
            (value, label)
            for value, label in AccountabilityEvent.ResourceType.choices
            if value in ACCOUNTABILITY_DOMAIN_RESOURCES[AccountabilityDomain.SAFETY]
        ],
        required=False,
        allow_blank=True,
    )


class AccountabilityActorSerializer(serializers.Serializer):
    id = serializers.CharField(allow_null=True, allow_blank=False)
    username = serializers.CharField(allow_null=True, allow_blank=True)
    historical = serializers.BooleanField()


class AccountabilityOrganizationSerializer(serializers.Serializer):
    id = serializers.UUIDField(allow_null=True)
    name = serializers.CharField(allow_null=True, allow_blank=True)


class AccountabilityAuthoritySerializer(serializers.Serializer):
    scope = serializers.ChoiceField(choices=AccountabilityEvent.AuthorityScope.choices)
    capability = serializers.CharField(allow_blank=True)
    organization = AccountabilityOrganizationSerializer(allow_null=True)


class AccountabilityResourceSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=AccountabilityEvent.ResourceType.choices)
    label = serializers.CharField()
    id = serializers.CharField()


class AccountabilityEventSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    action_type = serializers.ChoiceField(choices=AccountabilityEvent.ActionType.choices)
    action_label = serializers.CharField()
    domain = serializers.ChoiceField(choices=list(ACCOUNTABILITY_DOMAIN_LABELS))
    domain_label = serializers.CharField()
    actor = AccountabilityActorSerializer(allow_null=True)
    authority = AccountabilityAuthoritySerializer()
    subject_organization = AccountabilityOrganizationSerializer(allow_null=True)
    resource = AccountabilityResourceSerializer()
    previous_state = serializers.DictField()
    new_state = serializers.DictField()
    reason_code = serializers.CharField(allow_blank=True)
    notes = serializers.CharField(allow_blank=True)
    context = serializers.DictField()
    created_at = serializers.DateTimeField()


class AccountabilityFilterOptionSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class AccountabilityActionFilterOptionSerializer(
    AccountabilityFilterOptionSerializer
):
    domain = serializers.ChoiceField(choices=list(ACCOUNTABILITY_DOMAIN_LABELS))


class AccountabilityFilterOptionsSerializer(serializers.Serializer):
    domains = AccountabilityFilterOptionSerializer(many=True)
    actions = AccountabilityActionFilterOptionSerializer(many=True)
    resources = AccountabilityFilterOptionSerializer(many=True)


class AccountabilityPageSerializer(serializers.Serializer):
    count = serializers.IntegerField(min_value=0)
    limit = serializers.IntegerField(min_value=1, max_value=100)
    offset = serializers.IntegerField(min_value=0)
    scope = serializers.ChoiceField(choices=["ORGANIZATION", "PLATFORM"])
    organization = AccountabilityOrganizationSerializer(allow_null=True)
    filter_options = AccountabilityFilterOptionsSerializer()
    results = AccountabilityEventSerializer(many=True)
