from django.db import connections, models
from django.db.models import Prefetch, Q
from django.db.models.functions import Lower
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.contrib.auth.models import User
from django.conf import settings
from django.contrib.postgres.search import SearchVectorField, SearchVector
from django.contrib.postgres.indexes import GinIndex
from pgvector.django import VectorField, HnswIndex
from django.utils import timezone
import uuid

from .evidence_snapshot_schema import (
    CURRENT_SCHEMA_VERSION as EVIDENCE_SNAPSHOT_SCHEMA_VERSION,
    EVIDENCE_RECORD_FIELDS as EVIDENCE_SNAPSHOT_RECORD_FIELDS,
    EvidenceSnapshotSchemaError,
    validate_evidence_snapshot,
)
from .publication_snapshot_schema import (
    CURRENT_SCHEMA_VERSION as PUBLICATION_SNAPSHOT_SCHEMA_VERSION,
    EDITORIAL_REVISION_SCHEMA_VERSION as PUBLICATION_SNAPSHOT_REVISION_VERSION,
    FACTUAL_CORRECTION_SCHEMA_VERSION as PUBLICATION_SNAPSHOT_CORRECTION_VERSION,
    FIRST_PUBLICATION_SCHEMA_VERSION as PUBLICATION_SNAPSHOT_INITIAL_VERSION,
    RICH_EDITORIAL_REVISION_SCHEMA_VERSION as PUBLICATION_SNAPSHOT_RICH_REVISION_VERSION,
    RICH_FACTUAL_CORRECTION_SCHEMA_VERSION as PUBLICATION_SNAPSHOT_RICH_CORRECTION_VERSION,
    RICH_FIRST_PUBLICATION_SCHEMA_VERSION as PUBLICATION_SNAPSHOT_RICH_INITIAL_VERSION,
    PublicationSnapshotSchemaError,
    validate_publication_snapshot,
)
from .factual_correction_proposal_schema import (
    CURRENT_SCHEMA_VERSION as FACTUAL_CORRECTION_PROPOSAL_SCHEMA_VERSION,
    LEGACY_SCHEMA_VERSION as FACTUAL_CORRECTION_PROPOSAL_LEGACY_SCHEMA_VERSION,
    RICH_SCHEMA_VERSION as FACTUAL_CORRECTION_PROPOSAL_RICH_SCHEMA_VERSION,
    FactualCorrectionProposalSchemaError,
    validate_factual_correction_proposal,
)
from .community_policy import community_policy_supports_account_enforcement
from .rich_text_schema import (
    PROFILE_PUBLICATION,
    RichTextSchemaError,
    normalize_rich_text_with_plain,
)


def _claim_vector_indexes():
    engine = settings.DATABASES.get("default", {}).get("ENGINE", "")
    if "postgresql" not in engine:
        return []
    return [
        HnswIndex(
            name="claim_embedding_hnsw_idx",
            fields=["claim_embedding"],
            m=16,
            ef_construction=128,
            opclasses=["vector_cosine_ops"],
        )
    ]


def _official_fact_check_indexes(database_engine=None):
    """Return indexes supported by the configured database backend.

    PostgreSQL settings are authoritative for migration-state validation.
    SQLite omits the HNSW and GIN definitions only for offline test schema
    construction; the historical production migrations remain unchanged.
    """

    engine = database_engine
    if engine is None:
        engine = settings.DATABASES.get("default", {}).get("ENGINE", "")

    indexes = []
    if "postgresql" in engine:
        indexes.extend(
            [
                HnswIndex(
                    name="official_claim_hnsw_idx",
                    fields=["embedding"],
                    m=16,
                    ef_construction=128,
                    opclasses=["vector_cosine_ops"],
                ),
                GinIndex(
                    fields=["search_vector"],
                    name="official_claim_gin_idx",
                ),
            ]
        )

    indexes.extend(
        [
            models.Index(
                fields=[
                    "publication_status",
                    "-published_at",
                ],
                name="factcheck_status_published_idx",
            ),
            models.Index(
                fields=[
                    "organization",
                    "publication_status",
                ],
                name="factcheck_org_status_idx",
            ),
        ]
    )
    return indexes


# Create your models here.
class Notification(models.Model):
    """A derived inbox event; never authoritative workflow state."""

    class NotificationType(models.TextChoices):
        AUTOMATED_VERIFICATION_COMPLETED = "AUTOMATED_VERIFICATION_COMPLETED", "Analysis completed"
        AUTOMATED_VERIFICATION_FAILED = "AUTOMATED_VERIFICATION_FAILED", "Analysis failed"
        PARTNER_FACT_CHECK_PUBLISHED = "PARTNER_FACT_CHECK_PUBLISHED", "Partner fact-check published"
        PARTNER_FACT_CHECK_CORRECTED = "PARTNER_FACT_CHECK_CORRECTED", "Partner fact-check corrected"
        ARTICLE_RETURNED_FOR_REWORK = "ARTICLE_RETURNED_FOR_REWORK", "Article returned for rework"
        FACT_CHECK_PUBLISHED = "FACT_CHECK_PUBLISHED", "Fact-check published"
        FACTUAL_CORRECTION_PUBLISHED = "FACTUAL_CORRECTION_PUBLISHED", "Factual correction published"
        ORGANIZATION_MEMBERSHIP_CHANGED = "ORGANIZATION_MEMBERSHIP_CHANGED", "Membership changed"
        ORGANIZATION_GOVERNANCE_CHANGED = (
            "ORGANIZATION_GOVERNANCE_CHANGED",
            "Organization governance changed",
        )
        THREAD_COMMENTED = "THREAD_COMMENTED", "Thread commented"
        EVIDENCE_REVIEWED = "EVIDENCE_REVIEWED", "Evidence reviewed"
        USER_FOLLOWED = "USER_FOLLOWED", "User followed"
        COMMUNITY_MODERATION_OUTCOME = (
            "COMMUNITY_MODERATION_OUTCOME",
            "Community moderation outcome",
        )
        COMMUNITY_ACCOUNT_ENFORCEMENT = (
            "COMMUNITY_ACCOUNT_ENFORCEMENT",
            "Community account enforcement",
        )

    class TargetType(models.TextChoices):
        CLAIM = "CLAIM", "Claim"
        THREAD = "THREAD", "Thread"
        OFFICIAL_FACT_CHECK = "OFFICIAL_FACT_CHECK", "Official fact-check"
        WORKSPACE = "WORKSPACE", "Workspace"
        ORGANIZATION = "ORGANIZATION", "Organization"
        GOVERNANCE_NOTICE = "GOVERNANCE_NOTICE", "Governance notice"
        USER_PROFILE = "USER_PROFILE", "User profile"
        MODERATION_OUTCOME = "MODERATION_OUTCOME", "Moderation outcome"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="acted_notifications")
    organization = models.ForeignKey("Organization", null=True, blank=True, on_delete=models.SET_NULL, related_name="notifications")
    notification_type = models.CharField(max_length=40, choices=NotificationType.choices)
    target_type = models.CharField(max_length=24, choices=TargetType.choices)
    target_id = models.UUIDField(null=True, blank=True)
    title = models.CharField(max_length=180)
    message = models.CharField(max_length=500)
    dedupe_key = models.CharField(max_length=200)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["recipient", "dedupe_key"], name="notification_recipient_event_uniq"),
            models.CheckConstraint(condition=Q(notification_type__in=[
                "AUTOMATED_VERIFICATION_COMPLETED", "AUTOMATED_VERIFICATION_FAILED",
                "PARTNER_FACT_CHECK_PUBLISHED", "PARTNER_FACT_CHECK_CORRECTED",
                "ARTICLE_RETURNED_FOR_REWORK", "FACT_CHECK_PUBLISHED",
                "FACTUAL_CORRECTION_PUBLISHED", "ORGANIZATION_MEMBERSHIP_CHANGED",
                "ORGANIZATION_GOVERNANCE_CHANGED", "THREAD_COMMENTED",
                "EVIDENCE_REVIEWED", "USER_FOLLOWED", "COMMUNITY_MODERATION_OUTCOME",
                "COMMUNITY_ACCOUNT_ENFORCEMENT",
            ]), name="notification_type_valid"),
            models.CheckConstraint(condition=Q(target_type__in=[
                "CLAIM", "THREAD", "OFFICIAL_FACT_CHECK", "WORKSPACE", "ORGANIZATION",
                "GOVERNANCE_NOTICE", "USER_PROFILE", "MODERATION_OUTCOME",
            ]), name="notification_target_valid"),
        ]
        indexes = [
            models.Index(fields=["recipient", "-created_at", "-id"], name="notification_inbox_idx"),
            models.Index(fields=["recipient", "-created_at"], condition=Q(read_at__isnull=True), name="notification_unread_idx"),
        ]

    @property
    def is_read(self):
        return self.read_at is not None


class UserProfile(models.Model):
    class Role(models.TextChoices):
        USER = "USER", "User"
        MOD = "MOD", "Moderator"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.USER)
    organization_name = models.CharField(max_length=255, blank=True, null=True)
    trust_score = models.FloatField(default=50.0)
    fact_check_points = models.PositiveIntegerField(default=0)
    bio = models.TextField(blank=True, null=True)
    avatar_url = models.URLField(max_length=500, blank=True, null=True)
    is_email_verified = models.BooleanField(default=False)
    email_verification_token = models.CharField(max_length=64, blank=True, null=True)
    email_verification_sent_at = models.DateTimeField(blank=True, null=True)
    followers = models.ManyToManyField(
        User, related_name="following_profiles", blank=True
    )
    saved_claims = models.ManyToManyField(
        "Claim", related_name="saved_by_users", blank=True
    )
    has_completed_onboarding = models.BooleanField(default=False)
    workspace_guide_version_seen = models.PositiveSmallIntegerField(default=0)

    def __str__(self):
        return f"UserProfile {self.id} - User: {self.user.username} - Trust Score: {self.trust_score}"


class Institution(models.Model):
    """Canonical institution identity used for campus-specific verification scope."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True)
    website = models.URLField(max_length=2000, blank=True, null=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="unique_institution_name_ci",
            ),
        ]

    def __str__(self):
        return self.name


class Organization(models.Model):
    class OrganizationType(models.TextChoices):
        FACT_CHECKING = (
            "FACT_CHECKING",
            "Fact-Checking Organization",
        )
        NEWS = (
            "NEWS",
            "News Organization",
        )
        UNIVERSITY = (
            "UNIVERSITY",
            "University",
        )
        RESEARCH = (
            "RESEARCH",
            "Research Organization",
        )
        NGO = (
            "NGO",
            "Non-Governmental Organization",
        )
        GOVERNMENT = (
            "GOVERNMENT",
            "Government Organization",
        )
        OTHER = (
            "OTHER",
            "Other",
        )

    class OrganizationSubtype(models.TextChoices):
        STUDENT_PUBLICATION = (
            "STUDENT_PUBLICATION",
            "Student Publication",
        )

    class VerificationStatus(models.TextChoices):
        UNVERIFIED = (
            "UNVERIFIED",
            "Unverified",
        )
        PENDING = (
            "PENDING",
            "Pending Verification",
        )
        VERIFIED = (
            "VERIFIED",
            "Verified",
        )
        REJECTED = (
            "REJECTED",
            "Rejected",
        )

    class PartnerStatus(models.TextChoices):
        NONE = (
            "NONE",
            "Not a Partner",
        )
        ACTIVE = (
            "ACTIVE",
            "Active",
        )
        SUSPENDED = (
            "SUSPENDED",
            "Suspended",
        )
        FORMER = (
            "FORMER",
            "Former Partner",
        )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    name = models.CharField(
        max_length=255,
    )

    slug = models.SlugField(
        max_length=255,
        unique=True,
    )

    description = models.TextField(
        blank=True,
        null=True,
    )

    website = models.URLField(
        max_length=2000,
        blank=True,
        null=True,
    )

    governance_contact_email = models.EmailField(
        max_length=254,
        blank=True,
        default="",
        help_text=(
            "Private fallback address for material Partner governance communication "
            "when no active Organization Admin can receive a secure notice."
        ),
    )

    logo_url = models.URLField(
        max_length=2000,
        blank=True,
        null=True,
    )

    public_profile_enabled = models.BooleanField(
        default=False,
    )

    public_logo_enabled = models.BooleanField(
        default=False,
    )

    organization_type = models.CharField(
        max_length=30,
        choices=OrganizationType.choices,
        default=OrganizationType.OTHER,
    )

    organization_subtype = models.CharField(
        max_length=32,
        choices=OrganizationSubtype.choices,
        null=True,
        blank=True,
        help_text=(
            "Platform-managed organization subtype. Student Publication is "
            "valid only for News Organizations."
        ),
    )

    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.UNVERIFIED,
        db_index=True,
    )

    partner_status = models.CharField(
        max_length=20,
        choices=PartnerStatus.choices,
        default=PartnerStatus.NONE,
        db_index=True,
    )

    approved_verification_domains = models.JSONField(
        default=list,
        blank=True,
        help_text="Platform-approved investigation domains, distinct from public expertise_areas.",
    )

    approved_verification_jurisdictions = models.JSONField(
        default=list,
        blank=True,
        help_text="Platform-approved ISO-style geographic scopes.",
    )

    requested_verification_domains = models.JSONField(default=list, blank=True)
    requested_verification_jurisdictions = models.JSONField(default=list, blank=True)
    active_verification_domains = models.JSONField(default=list, blank=True)
    active_verification_jurisdictions = models.JSONField(default=list, blank=True)
    active_scope_configured = models.BooleanField(default=False)

    verification_specializations = models.JSONField(
        default=list,
        blank=True,
        help_text="Organization Admin-managed subject specializations for new partner intake.",
    )

    expertise_areas = models.JSONField(
        default=list,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["name"]

        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="unique_organization_name_ci",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(organization_subtype__isnull=True)
                    | models.Q(
                        organization_subtype="STUDENT_PUBLICATION",
                        organization_type="NEWS",
                    )
                ),
                name="student_publication_requires_news_org",
            ),
        ]

    def clean(self):
        super().clean()
        if self.organization_subtype == "":
            self.organization_subtype = None
        if (
            self.organization_subtype == self.OrganizationSubtype.STUDENT_PUBLICATION
            and self.organization_type != self.OrganizationType.NEWS
        ):
            raise ValidationError(
                {
                    "organization_subtype": (
                        "Student Publication subtype requires News Organization type."
                    )
                }
            )

    def __str__(self):
        return self.name


class PartnershipApplication(models.Model):
    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        APPROVED = "APPROVED", "Approved for Onboarding"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.OneToOneField(
        Organization,
        on_delete=models.CASCADE,
        related_name="partnership_application",
    )
    applicant_full_name = models.CharField(max_length=255)
    applicant_position = models.CharField(max_length=255)
    applicant_email = models.EmailField(max_length=254)
    official_contact_email = models.EmailField(max_length=254)
    organization_description = models.TextField(max_length=4000)
    partnership_reason = models.TextField(max_length=4000)
    supporting_links = models.JSONField(default=list, blank=True)
    authorized_to_represent = models.BooleanField(default=False)
    agrees_to_partner_responsibilities = models.BooleanField(default=False)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.SUBMITTED,
        db_index=True,
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_partnership_applications",
    )
    review_started_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="decided_partnership_applications",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_notes = models.TextField(max_length=4000, blank=True, default="")
    approved_admin_email = models.EmailField(max_length=254, blank=True, default="")
    onboarding_completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["status", "-created_at"],
                name="partner_app_status_created_idx",
            ),
        ]

    def __str__(self):
        return f"{self.organization.name} - {self.get_status_display()}"


class OrganizationInstitutionAffiliation(models.Model):
    """Platform-reviewed affiliation between a student publication and institution."""

    class CoverageScope(models.TextChoices):
        INSTITUTION_WIDE = (
            "INSTITUTION_WIDE",
            "Institution-wide",
        )

    class VerificationStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        VERIFIED = "VERIFIED", "Verified"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.OneToOneField(
        Organization,
        on_delete=models.CASCADE,
        related_name="institution_affiliation",
    )
    institution = models.ForeignKey(
        Institution,
        on_delete=models.PROTECT,
        related_name="student_publication_affiliations",
    )
    coverage_scope = models.CharField(
        max_length=32,
        choices=CoverageScope.choices,
        default=CoverageScope.INSTITUTION_WIDE,
    )
    verification_status = models.CharField(
        max_length=16,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
        db_index=True,
    )
    rationale = models.TextField(max_length=2000, blank=True, default="")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_institution_affiliations",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["organization_id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        verification_status="PENDING",
                        reviewed_by__isnull=True,
                        reviewed_at__isnull=True,
                    )
                    | models.Q(
                        verification_status__in=["VERIFIED", "REJECTED"],
                        reviewed_by__isnull=False,
                        reviewed_at__isnull=False,
                    )
                ),
                name="institution_affiliation_review_state_valid",
            ),
        ]

    def clean(self):
        super().clean()
        if (
            self.organization.organization_type
            != Organization.OrganizationType.NEWS
            or self.organization.organization_subtype
            != Organization.OrganizationSubtype.STUDENT_PUBLICATION
        ):
            raise ValidationError(
                {
                    "organization": (
                        "Institution-wide affiliation is reserved for "
                        "Student Publication news organizations."
                    )
                }
            )
        if self.coverage_scope != self.CoverageScope.INSTITUTION_WIDE:
            raise ValidationError(
                {"coverage_scope": "Select the supported institution-wide scope."}
            )
        if self.verification_status == self.VerificationStatus.PENDING:
            if self.reviewed_by_id is not None or self.reviewed_at is not None:
                raise ValidationError(
                    {
                        "verification_status": (
                            "Pending affiliations cannot have review metadata."
                        )
                    }
                )
        elif self.reviewed_by_id is None or self.reviewed_at is None:
            raise ValidationError(
                {
                    "verification_status": (
                        "Reviewed affiliations require reviewer and review time."
                    )
                }
            )

    def __str__(self):
        return f"{self.organization.name} - {self.institution.name}"


class OrganizationMembership(models.Model):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Administrator"
        LEAD_VERIFIER = (
            "LEAD_VERIFIER",
            "Lead Verifier",
        )
        VERIFICATION_REVIEWER = (
            "VERIFICATION_REVIEWER",
            "Verification Reviewer",
        )
        RESEARCHER = (
            "RESEARCHER",
            "Researcher",
        )

    # Legacy persisted values remain addressable for historical rows and
    # migration compatibility, but they are intentionally excluded from
    # Role.choices and cannot be assigned through current workflows.
    Role.OWNER = "OWNER"
    Role.MODERATOR = "MODERATOR"
    Role.CONTRIBUTOR = "CONTRIBUTOR"

    class SafetyTargetType(models.TextChoices):
        THREAD = "THREAD", "Discussion"
        COMMENT = "COMMENT", "Comment"
        EVIDENCE = "EVIDENCE", "Evidence"

    class Status(models.TextChoices):
        PENDING = (
            "PENDING",
            "Pending",
        )
        ACTIVE = (
            "ACTIVE",
            "Active",
        )
        SUSPENDED = (
            "SUSPENDED",
            "Suspended",
        )
        LEFT = (
            "LEFT",
            "Left Organization",
        )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="memberships",
    )

    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="organization_memberships",
    )

    role = models.CharField(
        max_length=30,
        choices=Role.choices,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    joined_at = models.DateTimeField(
        auto_now_add=True,
    )

    approved_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    approved_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name=("approved_organization_memberships"),
    )

    class Meta:
        ordering = [
            "organization_id",
            "user_id",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "organization",
                    "user",
                ],
                name=("unique_user_organization_membership"),
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=~models.Q(status="LEFT"),
                name="unique_current_organization_membership_per_user",
            ),
        ]

        indexes = [
            models.Index(
                fields=[
                    "organization",
                    "status",
                ],
                name="org_member_org_status_idx",
            ),
            models.Index(
                fields=[
                    "user",
                    "status",
                ],
                name="org_member_user_status_idx",
            ),
        ]

    def __str__(self):
        return f"{self.user.username} - " f"{self.organization.name} " f"({self.role})"


class OrganizationFollow(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="followers",
    )

    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="organization_follows",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = [
            "organization_id",
            "user_id",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "organization",
                    "user",
                ],
                name="unique_user_organization_follow",
            ),
        ]

    def __str__(self):
        return f"{self.user.username} follows {self.organization.name}"


class OrganizationInvitation(models.Model):
    class InvitationPurpose(models.TextChoices):
        MEMBERSHIP = (
            "MEMBERSHIP",
            "Membership",
        )
        ORGANIZATION_ADMIN_ONBOARDING = (
            "ORGANIZATION_ADMIN_ONBOARDING",
            "Organization Admin onboarding",
        )

    # Legacy purpose remains readable for historical rows and compatibility.
    InvitationPurpose.PRIMARY_ADMIN_ONBOARDING = "PRIMARY_ADMIN_ONBOARDING"

    class Status(models.TextChoices):
        PENDING = (
            "PENDING",
            "Pending",
        )
        ACCEPTED = (
            "ACCEPTED",
            "Accepted",
        )
        CANCELLED = (
            "CANCELLED",
            "Cancelled",
        )
        EXPIRED = (
            "EXPIRED",
            "Expired",
        )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="invitations",
    )

    email = models.EmailField(
        max_length=254,
        db_index=True,
    )

    invited_role = models.CharField(
        max_length=30,
        choices=(OrganizationMembership.Role.choices),
    )

    purpose = models.CharField(
        max_length=40,
        choices=InvitationPurpose.choices,
        default=InvitationPurpose.MEMBERSHIP,
    )

    invited_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name=("sent_organization_invitations"),
    )

    # Store only the digest. The raw invitation
    # token must never be persisted.
    token_digest = models.CharField(
        max_length=64,
        unique=True,
        editable=False,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    expires_at = models.DateTimeField(
        db_index=True,
    )

    last_sent_at = models.DateTimeField()

    send_count = models.PositiveIntegerField(
        default=1,
    )

    accepted_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name=("accepted_organization_invitations"),
    )

    accepted_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    cancelled_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name=("cancelled_organization_invitations"),
    )

    cancelled_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = [
            "-created_at",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "organization",
                    "email",
                ],
                condition=Q(
                    status="PENDING",
                ),
                name=("unique_pending_org_" "invitation_email"),
            ),
            models.UniqueConstraint(
                fields=[
                    "organization",
                ],
                condition=Q(
                    purpose="ORGANIZATION_ADMIN_ONBOARDING",
                    status="PENDING",
                ),
                name=("unique_pending_org_admin_" "invite_org"),
            ),
        ]

        indexes = [
            models.Index(
                fields=[
                    "organization",
                    "status",
                ],
                name=("org_invite_org_status_idx"),
            ),
            models.Index(
                fields=[
                    "email",
                    "status",
                ],
                name=("org_invite_email_status_idx"),
            ),
        ]

    def save(
        self,
        *args,
        **kwargs,
    ):
        self.email = str(self.email or "").strip().lower()

        super().save(
            *args,
            **kwargs,
        )

    def __str__(self):
        return f"{self.email} → " f"{self.organization.name} " f"({self.invited_role})"


class PlatformStaffInvitation(models.Model):
    class PlatformRole(models.TextChoices):
        PLATFORM_SAFETY_MODERATOR = (
            "PLATFORM_SAFETY_MODERATOR",
            "Platform Safety Moderator",
        )

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        CANCELLED = "CANCELLED", "Cancelled"
        EXPIRED = "EXPIRED", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(max_length=254, db_index=True)
    platform_role = models.CharField(
        max_length=40,
        choices=PlatformRole.choices,
        default=PlatformRole.PLATFORM_SAFETY_MODERATOR,
    )
    invited_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_platform_staff_invitations",
    )
    token_digest = models.CharField(
        max_length=64,
        unique=True,
        editable=False,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    expires_at = models.DateTimeField(db_index=True)
    last_sent_at = models.DateTimeField()
    send_count = models.PositiveIntegerField(default=1)
    accepted_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accepted_platform_staff_invitations",
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cancelled_platform_staff_invitations",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["email"],
                condition=Q(status="PENDING"),
                name="unique_pending_platform_staff_invite_email",
            ),
        ]
        indexes = [
            models.Index(
                fields=["email", "status"],
                name="plat_inv_email_status_idx",
            ),
            models.Index(
                fields=["status", "expires_at"],
                name="plat_inv_status_exp_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        self.email = str(self.email or "").strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.email} → {self.get_platform_role_display()}"


class Claim(models.Model):
    class VerificationSource(models.TextChoices):
        AI_EXTENSION = "AI_EXTENSION", "AI Extension"
        COMMUNITY = "COMMUNITY", "Community Platform"
        PENDING = "PENDING", "Pending"

    class ClaimType(models.TextChoices):
        TEXT = "TEXT", "Text"
        IMAGE = "IMAGE", "Image"
        VIDEO = "VIDEO", "Video"
        URL = "URL", "URL"
        FILE = "FILE", "File"

    class ClaimabilityStatus(models.TextChoices):
        PENDING = "PENDING", "Pending claimability assessment"
        CLAIMABLE = "CLAIMABLE", "Claimable"
        INSUFFICIENT_CONTEXT = "INSUFFICIENT_CONTEXT", "Insufficient context"
        OUT_OF_SCOPE = "OUT_OF_SCOPE", "Out of scope"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    claim_type = models.CharField(
        max_length=20, choices=ClaimType.choices, default=ClaimType.TEXT
    )
    media_url = models.CharField(max_length=2000, blank=True, null=True)
    image = models.ImageField(upload_to="claims/images/", null=True, blank=True)
    media_hash = models.CharField(max_length=64, blank=True, null=True)
    url_link = models.URLField(max_length=2000, blank=True, null=True)
    context_text = models.TextField(blank=True, null=True)
    claimability_status = models.CharField(
        max_length=32,
        choices=ClaimabilityStatus.choices,
        blank=True,
        null=True,
        db_index=True,
        help_text=(
            "Input claimability state. NULL is reserved for legacy records that "
            "predate claimability assessment."
        ),
    )
    # Contextual recommendations only: never an AI evidence source or human verdict.
    # Older development rows can be NULL following the legacy 0086 repair.
    relatedness_context = models.JSONField(
        default=dict, blank=True, null=True, editable=False,
    )
    relatedness_decision = models.ForeignKey(
        "RelatedFactCheckDecision", null=True, blank=True, editable=False,
        on_delete=models.SET_NULL, related_name="bound_claims",
    )

    ai_summary = models.TextField(blank=True, null=True)
    ai_reasoning = models.TextField(blank=True, null=True)
    ai_verdict = models.CharField(max_length=20, blank=True, null=True)
    final_verdict = models.CharField(max_length=20, blank=True, null=True)
    consensus_score = models.FloatField(blank=True, null=True)
    # Internal scoring provenance; never serialize this field directly.
    confidence_breakdown = models.JSONField(null=True, blank=True, editable=False)
    score_context = models.CharField(max_length=255, null=True, blank=True)
    source_type = models.CharField(max_length=50, blank=True, null=True)
    verified_via = models.CharField(
        max_length=20,
        choices=VerificationSource.choices,
        default=VerificationSource.PENDING,
    )

    source_link = models.URLField(max_length=2000, blank=True, null=True)
    top_verdict_source = models.URLField(max_length=2000, blank=True, null=True)
    ai_sources = models.JSONField(default=list, blank=True, null=True)

    last_updated = models.DateTimeField(auto_now=True)
    is_ai_generated = models.BooleanField(default=False)

    # Deduplication fingerprint for claim matching / resolution cache
    claim_fingerprint = models.CharField(
        max_length=128,
        db_index=True,
        blank=True,
        null=True,
        help_text="Canonical fingerprint for deduplication (pHash for images, normalized URL hash, or text hash)",
    )

    # Semantic similarity embedding for paraphrase detection
    claim_embedding = VectorField(
        dimensions=384,
        null=True,
        blank=True,
        help_text="384-dim embedding vector from all-MiniLM-L6-v2 for semantic claim matching",
    )

    def __str__(self):
        return (
            f"Claim {self.id} - Type: {self.claim_type} - "
            f"Cached Final Verdict: {self.final_verdict or 'None'} - "
            f"AI Verdict: {self.ai_verdict or 'None'}"
        )

    def compute_final_verdict(self):
        """
        Legacy evidence-consensus calculation retained for compatibility.

        This result is not an authoritative claim adjudication and must not be
        written to final_verdict.  Only the adjudication service establishes a
        human claim verdict.

        Logic:
        - If all verified evidence SUPPORTS → FACT
        - If all verified evidence CONTRADICTS → FAKE
        - If mixed → MISLEADING (partially accurate)
        - If only CONTEXT/VERIFICATION → no change (keep existing)
        - If no verified evidence → no change
        """
        from django.db.models import Q

        # Get all threads for this claim
        threads = self.threads.all()

        # Get all VERIFIED evidence submissions for these threads
        verified_evidence = EvidenceSubmission.objects.filter(
            thread__in=threads, evidence_status="VERIFIED"
        ).select_related("thread")

        if not verified_evidence.exists():
            return None

        # Count evidence types
        supports_count = verified_evidence.filter(
            evidence_type="SUPPORTS CLAIM"
        ).count()
        contradicts_count = verified_evidence.filter(
            evidence_type="CONTRADICTS CLAIM"
        ).count()
        context_count = verified_evidence.filter(
            evidence_type="PROVIDES CONTEXT"
        ).count()
        verification_count = verified_evidence.filter(
            evidence_type="SOURCE VERIFICATION"
        ).count()

        # Determine verdict based on evidence
        if contradicts_count == 0 and supports_count > 0:
            return "FACT"  # All verified evidence supports the claim
        elif supports_count == 0 and contradicts_count > 0:
            return "FAKE"  # All verified evidence contradicts the claim
        elif supports_count > 0 and contradicts_count > 0:
            return "MISLEADING"  # Mixed evidence - partially accurate
        else:
            return None  # Not enough decisive evidence

    class Meta:
        indexes = _claim_vector_indexes()


class VerificationAssignment(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Available"
        ACTIVE = "ACTIVE", "Active"
        RELEASED = "RELEASED", "Released"
        COMPLETED = "COMPLETED", "Completed"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    claim = models.ForeignKey(
        Claim,
        on_delete=models.CASCADE,
        related_name="verification_assignments",
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verification_assignments",
    )

    claimed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="claimed_verification_assignments",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.AVAILABLE,
        db_index=True,
    )

    claimed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    released_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["-created_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["claim"],
                condition=Q(
                    status__in=[
                        "AVAILABLE",
                        "ACTIVE",
                    ]
                ),
                name=("unique_open_verification_" "assignment_per_claim"),
            ),
        ]

        indexes = [
            models.Index(
                fields=[
                    "status",
                    "-created_at",
                ],
                name="verify_assign_status_idx",
            ),
            models.Index(
                fields=[
                    "organization",
                    "status",
                ],
                name="verify_assign_org_idx",
            ),
        ]

    def clean(self):
        super().clean()

        if self.status == self.Status.AVAILABLE and self.organization_id is not None:
            raise ValidationError(
                {
                    "organization": "Available verification work "
                    "must not already belong to an "
                    "organization."
                }
            )

        if self.status == self.Status.ACTIVE and self.organization_id is None:
            raise ValidationError(
                {
                    "organization": "Active verification work must "
                    "belong to an organization."
                }
            )

        if self.status == self.Status.ACTIVE and self.claimed_by_id is None:
            raise ValidationError(
                {
                    "claimed_by": "Active verification work must "
                    "record who claimed it."
                }
            )

    def __str__(self):
        organization_name = (
            self.organization.name if self.organization else "Unassigned"
        )

        return f"{self.claim_id} - " f"{organization_name} " f"({self.status})"


class CanonicalSource(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    name = models.CharField(max_length=255)

    domain = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )

    source_type = models.CharField(
        max_length=50,
        blank=True,
        null=True,
    )

    canonical_url = models.URLField(
        max_length=2000,
        blank=True,
        null=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class EvidenceSource(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    canonical_source = models.ForeignKey(
        CanonicalSource,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="evidence_sources",
    )

    provider = models.CharField(max_length=50)

    url = models.URLField(
        max_length=2000,
        blank=True,
        null=True,
    )

    canonical_url = models.URLField(
        max_length=2000,
        blank=True,
        null=True,
    )

    title = models.TextField(
        blank=True,
        null=True,
    )

    publisher = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )

    source_type = models.CharField(
        max_length=50,
        blank=True,
        null=True,
    )

    authority_score = models.FloatField(
        null=True,
        blank=True,
    )

    content = models.TextField(
        blank=True,
        null=True,
    )

    content_hash = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        db_index=True,
    )

    published_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    retrieved_at = models.DateTimeField(
        auto_now_add=True,
    )

    raw_reference = models.JSONField(
        null=True,
        blank=True,
        help_text=(
            "Provider-specific identifiers only. "
            "Not for general content storage."
            "Example: {'gfc_claim_id': '...', 'tavily_result_index': 2}"
        ),
    )

    class Meta:
        indexes = [
            models.Index(
                fields=["provider"],
                name="evidence_provider_idx",
            ),
            models.Index(
                fields=["publisher"],
                name="evidence_publisher_idx",
            ),
        ]
        ordering = ["-retrieved_at"]

    def __str__(self):
        return self.title or self.url or str(self.id)


class VerificationRun(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        RUNNING = "RUNNING", "Running"
        COMPLETED = "COMPLETED", "Completed"
        ABSTAINED = "ABSTAINED", "Abstained"
        FAILED = "FAILED", "Failed"
        CANCELLED = "CANCELLED", "Cancelled"

    class ProgressStage(models.TextChoices):
        QUEUED = "QUEUED", "Queued"
        UNDERSTANDING_CLAIM = "UNDERSTANDING_CLAIM", "Understanding claim"
        CHECKING_FACT_CHECKS = "CHECKING_FACT_CHECKS", "Checking fact-checks"
        SEARCHING_SOURCES = "SEARCHING_SOURCES", "Searching sources"
        REVIEWING_EVIDENCE = "REVIEWING_EVIDENCE", "Reviewing evidence"
        FINALIZING_RESULT = "FINALIZING_RESULT", "Finalizing result"

    class AbstentionReason(models.TextChoices):
        OUT_OF_SCOPE = "OUT_OF_SCOPE", "Out of scope"
        INSUFFICIENT_CONTEXT = (
            "INSUFFICIENT_CONTEXT",
            "Insufficient context",
        )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    claim = models.ForeignKey(
        Claim,
        on_delete=models.CASCADE,
        related_name="verification_runs",
    )

    triggered_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verification_runs",
        help_text="User who triggered this verification run, if authenticated.",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )

    pipeline_version = models.CharField(
        max_length=32,
        default="1.0.0",
        help_text=("Version of the verification pipeline used for this run."),
    )

    progress_stage = models.CharField(
        max_length=32,
        choices=ProgressStage.choices,
        default=ProgressStage.QUEUED,
    )

    cancel_requested_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    started_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    failure_stage = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    failure_code = models.CharField(
        max_length=100,
        blank=True,
        null=True,
    )

    failure_message = models.TextField(
        blank=True,
        null=True,
    )

    abstention_reason = models.CharField(
        max_length=50,
        choices=AbstentionReason.choices,
        blank=True,
        null=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"VerificationRun {self.id} - {self.status}"


class VerificationTelemetryEvent(models.Model):
    class EventType(models.TextChoices):
        PIPELINE_STAGE = "PIPELINE_STAGE", "Pipeline stage"
        LLM_PROVIDER_CALL = "LLM_PROVIDER_CALL", "LLM provider call"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    verification_run = models.ForeignKey(
        VerificationRun,
        on_delete=models.CASCADE,
        related_name="telemetry_events",
    )
    sequence = models.PositiveIntegerField()
    event_type = models.CharField(max_length=32, choices=EventType.choices)
    name = models.CharField(max_length=128)
    provider = models.CharField(max_length=32, blank=True)
    provider_call_id = models.UUIDField(null=True, blank=True)
    duration_ms = models.PositiveIntegerField()
    outcome = models.CharField(max_length=64, blank=True)
    error_label = models.CharField(max_length=128, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField()

    class Meta:
        ordering = ["verification_run_id", "sequence"]
        constraints = [
            models.UniqueConstraint(
                fields=["verification_run", "sequence"],
                name="uniq_vte_run_seq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["event_type", "name", "occurred_at"],
                name="vte_type_name_time",
            ),
            models.Index(
                fields=["event_type", "provider", "occurred_at"],
                name="vte_type_prov_time",
            ),
            models.Index(
                fields=["verification_run", "event_type", "sequence"],
                name="vte_run_type_seq",
            ),
        ]


class VerificationEvidence(models.Model):
    class Stance(models.TextChoices):
        SUPPORTS = "SUPPORTS", "Supports"
        REFUTES = "REFUTES", "Refutes"
        CONTEXT = "CONTEXT", "Context"
        UNKNOWN = "UNKNOWN", "Unknown"

    class EvidenceRole(models.TextChoices):
        PRIMARY = "PRIMARY", "Primary Source"
        SECONDARY = "SECONDARY", "Secondary Source"
        FACT_CHECK = "FACT_CHECK", "Fact Check"
        CONTEXTUAL = "CONTEXTUAL", "Contextual"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    verification_run = models.ForeignKey(
        VerificationRun,
        on_delete=models.CASCADE,
        related_name="evidence",
    )

    evidence_source = models.ForeignKey(
        EvidenceSource,
        on_delete=models.CASCADE,
        related_name="verification_evidence",
    )

    relevance_score = models.FloatField(
        null=True,
        blank=True,
    )

    directness_score = models.FloatField(
        null=True,
        blank=True,
    )

    recency_score = models.FloatField(
        null=True,
        blank=True,
    )

    stance = models.CharField(
        max_length=20,
        choices=Stance.choices,
        default=Stance.UNKNOWN,
    )

    evidence_role = models.CharField(
        max_length=20,
        choices=EvidenceRole.choices,
        blank=True,
        null=True,
    )

    retrieval_provenance = models.JSONField(
        default=list,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["verification_run", "evidence_source"],
                name="unique_evidence_per_verification_run",
            )
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"VerificationEvidence {self.id} " f"- {self.stance}"


class Thread(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        OPEN = "OPEN", "Open"
        CLOSED = "CLOSED", "Closed"
        REJECTED = "REJECTED", "Rejected"

    class EscalationReason(models.TextChoices):
        INCORRECT_VERDICT = (
            "INCORRECT_VERDICT",
            "AI assessment may be incorrect",
        )
        LOW_CONFIDENCE = "LOW_CONFIDENCE", "AI confidence score is too low"
        UNVERIFIED_RESULT = "UNVERIFIED_RESULT", "Claim remains unverified"
        MISSING_CONTEXT = (
            "MISSING_CONTEXT",
            "The context provided is incomplete or missing",
        )
        OUTDATED_INFO = "OUTDATED_INFO", "The AI relied on outdated information or news"
        OTHER = "OTHER", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    display_id = models.PositiveIntegerField(unique=True, editable=False, null=True)
    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="threads")
    author = models.ForeignKey(
        "auth.User", on_delete=models.CASCADE, related_name="authored_threads"
    )
    caption = models.TextField(blank=True, null=True)
    caption_rich = models.JSONField(blank=True, null=True)
    status = models.CharField(max_length=20, blank=True, null=True, default="OPEN")
    # flag_reason = models.CharField(max_length=20, choices=FlagReason.choices, blank=True, null=True)
    escalation_reason = models.CharField(
        max_length=20, choices=EscalationReason.choices, blank=True, null=True
    )
    other_concern = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    moderator_verdict = models.CharField(max_length=20, blank=True, null=True)
    moderator_notes = models.TextField(blank=True, null=True)
    moderated_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderated_threads",
    )
    moderated_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Thread {self.id} - Claim ID: {self.claim.id} - Author: {self.author.username}"


class ClaimCheckHistory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        "auth.User", on_delete=models.CASCADE, related_name="claim_check_history"
    )
    claim = models.ForeignKey(
        Claim, on_delete=models.CASCADE, related_name="check_history"
    )
    checked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-checked_at"]

    def __str__(self):
        return f"ClaimCheckHistory {self.id} - User: {self.user.username} - Claim ID: {self.claim.id}"


class CommunityReport(models.Model):
    class TargetType(models.TextChoices):
        THREAD = "THREAD", "Discussion"
        COMMENT = "COMMENT", "Comment"
        EVIDENCE = "EVIDENCE", "Evidence"
        PARTNER_POST = "PARTNER_POST", "Partner post or article"
        PARTNER_COMMENT = "PARTNER_COMMENT", "Partner post comment"

    class Reason(models.TextChoices):
        # INAPPROPRIATE is retained only so historical report snapshots remain
        # readable. New report intake rejects it in CommunityReportSerializer.
        INAPPROPRIATE = "INAPPROPRIATE", "Inappropriate Content"
        SPAM = "SPAM", "Spam or unwanted promotion"
        HARASSMENT = "HARASSMENT", "Harassment or bullying"
        HATE = "HATE", "Hate or discrimination"
        VIOLENCE_DANGEROUS = (
            "VIOLENCE_DANGEROUS",
            "Violence, threats, or dangerous content",
        )
        PRIVACY = "PRIVACY", "Sharing private information"
        SEXUAL_EXPLOITATIVE = (
            "SEXUAL_EXPLOITATIVE",
            "Sexual or exploitative content",
        )
        IMPERSONATION_FRAUD = (
            "IMPERSONATION_FRAUD",
            "Impersonation, scam, or fraud",
        )
        OTHER = "OTHER", "Others"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    target_type = models.CharField(
        max_length=16,
        choices=TargetType.choices,
        default=TargetType.THREAD,
        db_index=True,
    )
    thread = models.ForeignKey(
        Thread,
        on_delete=models.CASCADE,
        related_name="community_reports",
        null=True,
        blank=True,
    )
    organization_post = models.ForeignKey("OrganizationPost", on_delete=models.PROTECT, null=True, blank=True, related_name="community_reports")
    organization_post_comment = models.ForeignKey("OrganizationPostComment", on_delete=models.PROTECT, null=True, blank=True, related_name="community_reports")
    reputation_eligible = models.BooleanField(default=True)
    comment = models.ForeignKey(
        "ThreadComment",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="community_reports",
    )
    evidence_submission = models.ForeignKey(
        "EvidenceSubmission",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="community_reports",
    )
    reporter = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="community_reports",
    )
    reason = models.CharField(max_length=32, choices=Reason.choices)
    notes = models.TextField(blank=True, null=True)
    reported_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_case = models.ForeignKey(
        "ModerationCase",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reports",
    )

    def clean(self):
        super().clean()
        if self.target_type in {self.TargetType.PARTNER_POST, self.TargetType.PARTNER_COMMENT}:
            valid_shape = (
                self.thread_id is None and self.comment_id is None and self.evidence_submission_id is None
                and self.organization_post_id is not None
                and ((self.target_type == self.TargetType.PARTNER_POST and self.organization_post_comment_id is None)
                     or (self.target_type == self.TargetType.PARTNER_COMMENT and self.organization_post_comment_id is not None
                         and self.organization_post_comment.post_id == self.organization_post_id))
            )
        elif self.organization_post_id or self.organization_post_comment_id:
            valid_shape = False
        elif self.target_type == self.TargetType.THREAD:
            valid_shape = (
                self.thread_id is not None
                and self.comment_id is None
                and self.evidence_submission_id is None
            )
        elif self.target_type == self.TargetType.COMMENT:
            valid_shape = (
                self.thread_id is not None
                and self.comment_id is not None
                and self.evidence_submission_id is None
                and (
                    not self.comment_id
                    or not self.thread_id
                    or self.comment.thread_id == self.thread_id
                )
            )
        elif self.target_type == self.TargetType.EVIDENCE:
            valid_shape = (
                self.thread_id is not None
                and self.comment_id is None
                and self.evidence_submission_id is not None
                and (
                    not self.evidence_submission_id
                    or not self.thread_id
                    or self.evidence_submission.thread_id == self.thread_id
                )
            )
        else:
            valid_shape = False

        if not valid_shape:
            raise ValidationError(
                {"target_type": "Report target does not match the selected Community content type."}
            )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization_post", "reporter"], condition=Q(target_type="PARTNER_POST", resolved_at__isnull=True), name="uniq_active_report_partner_post"),
            models.UniqueConstraint(fields=["organization_post_comment", "reporter"], condition=Q(target_type="PARTNER_COMMENT", resolved_at__isnull=True), name="uniq_active_report_partner_comment"),
            models.CheckConstraint(condition=(Q(thread__isnull=False, organization_post__isnull=True, organization_post_comment__isnull=True) & (Q(target_type="THREAD", comment__isnull=True, evidence_submission__isnull=True) | Q(target_type="COMMENT", comment__isnull=False, evidence_submission__isnull=True) | Q(target_type="EVIDENCE", comment__isnull=True, evidence_submission__isnull=False))) | (Q(target_type="PARTNER_POST", thread__isnull=True, comment__isnull=True, evidence_submission__isnull=True, organization_post__isnull=False, organization_post_comment__isnull=True) | Q(target_type="PARTNER_COMMENT", thread__isnull=True, comment__isnull=True, evidence_submission__isnull=True, organization_post__isnull=False, organization_post_comment__isnull=False)), name="community_report_target_shape_ck"),
            models.UniqueConstraint(
                fields=["thread", "reporter"],
                condition=models.Q(
                    target_type="THREAD",
                    resolved_at__isnull=True,
                ),
                name="uniq_active_report_thread_user",
            ),
            models.UniqueConstraint(
                fields=["comment", "reporter"],
                condition=models.Q(
                    target_type="COMMENT",
                    resolved_at__isnull=True,
                ),
                name="uniq_active_report_comment_user",
            ),
            models.UniqueConstraint(
                fields=["evidence_submission", "reporter"],
                condition=models.Q(
                    target_type="EVIDENCE",
                    resolved_at__isnull=True,
                ),
                name="uniq_active_report_evidence_user",
            ),
        ]


class CommunityReportOutcome(models.Model):
    class ResolutionAction(models.TextChoices):
        DISMISS = "DISMISS", "Dismiss"
        REMOVE = "REMOVE", "Remove"
        ESCALATE = "ESCALATE", "Escalate"

    class ReportOutcome(models.TextChoices):
        CONFIRMED = "CONFIRMED", "Confirmed"
        NOT_CONFIRMED = "NOT_CONFIRMED", "Not confirmed"
        NO_VIOLATION = "NO_VIOLATION", "No violation found"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    target_type = models.CharField(
        max_length=16,
        choices=CommunityReport.TargetType.choices,
        default=CommunityReport.TargetType.THREAD,
        db_index=True,
    )
    target_id_snapshot = models.UUIDField()
    organization_post = models.ForeignKey("OrganizationPost", on_delete=models.PROTECT, null=True, blank=True, related_name="community_report_outcomes")
    organization_post_comment = models.ForeignKey("OrganizationPostComment", on_delete=models.PROTECT, null=True, blank=True, related_name="community_report_outcomes")
    reputation_eligible = models.BooleanField(default=True)
    thread = models.ForeignKey(
        Thread,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_report_outcomes",
    )
    comment = models.ForeignKey(
        "ThreadComment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_report_outcomes",
    )
    evidence_submission = models.ForeignKey(
        "EvidenceSubmission",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_report_outcomes",
    )
    reporter = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="resolved_community_reports",
    )
    reason = models.CharField(max_length=32, choices=CommunityReport.Reason.choices)
    notes = models.TextField(blank=True, null=True)
    reported_at = models.DateTimeField()
    resolved_action = models.CharField(max_length=20, choices=ResolutionAction.choices)
    is_valid_report = models.BooleanField(default=False)
    report_outcome = models.CharField(
        max_length=20,
        choices=ReportOutcome.choices,
        null=True,
        blank=True,
    )
    safety_decision = models.ForeignKey(
        "CommunitySafetyDecision",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="report_outcomes",
    )
    resolved_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolved_community_reports_moderated",
    )
    resolved_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.target_id_snapshot:
            if self.target_type == CommunityReport.TargetType.THREAD:
                self.target_id_snapshot = self.thread_id
            elif self.target_type == CommunityReport.TargetType.COMMENT:
                self.target_id_snapshot = self.comment_id
            elif self.target_type == CommunityReport.TargetType.EVIDENCE:
                self.target_id_snapshot = self.evidence_submission_id
            elif self.target_type == CommunityReport.TargetType.PARTNER_POST:
                self.target_id_snapshot = self.organization_post_id
            elif self.target_type == CommunityReport.TargetType.PARTNER_COMMENT:
                self.target_id_snapshot = self.organization_post_comment_id
        return super().save(*args, **kwargs)

    class Meta:
        ordering = ["-resolved_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(report_outcome__isnull=True, safety_decision__isnull=True)
                    | models.Q(report_outcome__isnull=False, safety_decision__isnull=False)
                ),
                name="community_report_decision_pair_ck",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(report_outcome__isnull=True)
                    | models.Q(
                        report_outcome="CONFIRMED",
                        is_valid_report=True,
                    )
                    | models.Q(
                        report_outcome__in=["NOT_CONFIRMED", "NO_VIOLATION"],
                        is_valid_report=False,
                    )
                ),
                name="community_report_outcome_valid_ck",
            ),
            models.CheckConstraint(condition=(Q(organization_post__isnull=True, organization_post_comment__isnull=True) & (Q(target_type="THREAD", comment__isnull=True, evidence_submission__isnull=True) | Q(target_type="COMMENT", evidence_submission__isnull=True) | Q(target_type="EVIDENCE", comment__isnull=True))) | (Q(target_type="PARTNER_POST", thread__isnull=True, comment__isnull=True, evidence_submission__isnull=True, organization_post__isnull=False, organization_post_comment__isnull=True) | Q(target_type="PARTNER_COMMENT", thread__isnull=True, comment__isnull=True, evidence_submission__isnull=True, organization_post__isnull=False, organization_post_comment__isnull=False)), name="community_report_outcome_target_ck"),
        ]


class EvidenceSubmission(models.Model):
    class EvidenceType(models.TextChoices):
        CONTRADICTS = "CONTRADICTS CLAIM", "Contradicts Claim"
        SUPPORTS = "SUPPORTS CLAIM", "Supports Claim"
        PROVIDES_CONTEXT = "PROVIDES CONTEXT", "Provides Context"
        SOURCE_VERIFICATION = "SOURCE VERIFICATION", "Source Verification"

    class EvidenceStatus(models.TextChoices):
        UNVERIFIED = "UNVERIFIED", "Unverified"
        VERIFIED = "VERIFIED", "Verified"
        REJECTED = "REJECTED", "Rejected"

    class UrlSafetyStatus(models.TextChoices):
        NOT_CHECKED = "NOT_CHECKED", "Not checked"
        NO_KNOWN_THREATS = "NO_KNOWN_THREATS", "No known threats detected"
        KNOWN_THREAT = "KNOWN_THREAT", "Known threat"
        CHECK_UNAVAILABLE = "CHECK_UNAVAILABLE", "Safety check unavailable"

    class UrlPreviewStatus(models.TextChoices):
        NOT_REQUESTED = "NOT_REQUESTED", "Not requested"
        PENDING = "PENDING", "Pending"
        READY = "READY", "Ready"
        UNAVAILABLE = "UNAVAILABLE", "Unavailable"
        BLOCKED = "BLOCKED", "Blocked"

    class RejectionReason(models.TextChoices):
        IRRELEVANT = (
            "IRRELEVANT",
            "Irrelevant",
        )
        UNRELIABLE_SOURCE = (
            "UNRELIABLE_SOURCE",
            "Unreliable Source",
        )
        INACCESSIBLE_SOURCE = (
            "INACCESSIBLE_SOURCE",
            "Inaccessible Source",
        )
        DUPLICATE = (
            "DUPLICATE",
            "Duplicate",
        )
        OUTDATED = (
            "OUTDATED",
            "Outdated",
        )
        MISREPRESENTS_SOURCE = (
            "MISREPRESENTS_SOURCE",
            "Misrepresents Source",
        )
        INSUFFICIENT_CONTEXT = (
            "INSUFFICIENT_CONTEXT",
            "Insufficient Context",
        )
        FABRICATED = (
            "FABRICATED",
            "Fabricated",
        )
        OTHER = (
            "OTHER",
            "Other",
        )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    thread = models.ForeignKey(
        Thread, on_delete=models.CASCADE, related_name="evidence_submissions"
    )
    contributor = models.ForeignKey(
        "auth.User", on_delete=models.CASCADE, related_name="contributed_evidence"
    )
    evidence_caption = models.TextField(blank=True, null=True)
    evidence_caption_rich = models.JSONField(blank=True, null=True)
    evidence_url = models.URLField(max_length=500, blank=True, null=True)
    evidence_type = models.CharField(
        max_length=20, choices=EvidenceType.choices, blank=True, null=True
    )
    evidence_verdict = models.CharField(max_length=20, blank=True, null=True)
    evidence_status = models.CharField(
        max_length=20, choices=EvidenceStatus.choices, default=EvidenceStatus.UNVERIFIED
    )
    contributor_trust_snapshot = models.FloatField(blank=True, null=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    verified_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_evidence",
        help_text="Moderator who verified this evidence",
    )
    verified_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp when evidence was verified by moderator",
    )
    moderator_notes = models.TextField(
        blank=True,
        null=True,
        help_text="Notes from moderator why evidence was verified/rejected",
    )
    rejection_reason = models.CharField(
        max_length=30,
        choices=RejectionReason.choices,
        null=True,
        blank=True,
    )
    url_safety_status = models.CharField(
        max_length=32,
        choices=UrlSafetyStatus.choices,
        default=UrlSafetyStatus.NOT_CHECKED,
    )
    url_safety_provider = models.CharField(max_length=64, blank=True, default="")
    url_safety_checked_at = models.DateTimeField(null=True, blank=True)
    url_safety_threat_types = models.JSONField(default=list, blank=True)
    url_safety_reason = models.CharField(max_length=100, blank=True, default="")
    url_preview_status = models.CharField(
        max_length=20,
        choices=UrlPreviewStatus.choices,
        default=UrlPreviewStatus.NOT_REQUESTED,
    )
    url_preview_title = models.CharField(max_length=300, blank=True, default="")
    url_preview_description = models.TextField(blank=True, default="")
    url_preview_site_name = models.CharField(max_length=120, blank=True, default="")
    url_preview_final_url = models.URLField(max_length=2000, blank=True, null=True)
    url_preview_checked_at = models.DateTimeField(null=True, blank=True)
    url_preview_failure_reason = models.CharField(max_length=100, blank=True, default="")
    safety_removed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    safety_removed_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="safety_removed_evidence_submissions",
    )

    def __str__(self):
        return f"EvidenceSubmission {self.id} - Thread ID: {self.thread.id} - Contributor: {self.contributor.username}"


class ModerationCase(models.Model):
    class CaseType(models.TextChoices):
        SAFETY = "SAFETY", "Safety Review"
        EVIDENCE = "EVIDENCE", "Evidence Review"
        ADJUDICATION = "ADJUDICATION", "Verdict Adjudication"

    class SafetyTargetType(models.TextChoices):
        THREAD = "THREAD", "Discussion"
        COMMENT = "COMMENT", "Comment"
        EVIDENCE = "EVIDENCE", "Evidence"
        PARTNER_POST = "PARTNER_POST", "Partner post or article"
        PARTNER_COMMENT = "PARTNER_COMMENT", "Partner post comment"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        IN_REVIEW = "IN_REVIEW", "In Review"
        ESCALATED = "ESCALATED", "Escalated"
        RESOLVED = "RESOLVED", "Resolved"
        REOPENED = "REOPENED", "Reopened"
        CANCELLED = "CANCELLED", "Cancelled"

    class Priority(models.TextChoices):
        LOW = "LOW", "Low"
        NORMAL = "NORMAL", "Normal"
        HIGH = "HIGH", "High"
        URGENT = "URGENT", "Urgent"

    class Source(models.TextChoices):
        USER_REPORT = "USER_REPORT", "User Report"
        EVIDENCE_SUBMISSION = "EVIDENCE_SUBMISSION", "Evidence Submission"
        COMMUNITY_ESCALATION = "COMMUNITY_ESCALATION", "Community Escalation"
        SYSTEM = "SYSTEM", "System Generated"
        MODERATOR = "MODERATOR", "Moderator Created"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    case_type = models.CharField(
        max_length=20,
        choices=CaseType.choices,
        db_index=True,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )

    priority = models.CharField(
        max_length=20,
        choices=Priority.choices,
        default=Priority.NORMAL,
        db_index=True,
    )

    source = models.CharField(
        max_length=30,
        choices=Source.choices,
        default=Source.SYSTEM,
    )

    safety_target_type = models.CharField(
        max_length=16,
        choices=SafetyTargetType.choices,
        null=True,
        blank=True,
        db_index=True,
    )

    organization_post = models.ForeignKey("OrganizationPost", on_delete=models.PROTECT, null=True, blank=True, related_name="moderation_cases")
    organization_post_comment = models.ForeignKey("OrganizationPostComment", on_delete=models.PROTECT, null=True, blank=True, related_name="moderation_cases")
    thread = models.ForeignKey(
        Thread,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderation_cases",
    )

    thread_comment = models.ForeignKey(
        "ThreadComment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderation_cases",
    )

    claim = models.ForeignKey(
        Claim,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderation_cases",
    )

    evidence_submission = models.ForeignKey(
        EvidenceSubmission,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderation_cases",
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderation_cases",
    )

    assigned_to = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_moderation_cases",
    )

    assigned_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    resolution_code = models.CharField(
        max_length=50,
        blank=True,
        null=True,
    )

    resolution_summary = models.TextField(
        blank=True,
        null=True,
    )

    resolved_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="resolved_moderation_cases",
    )

    resolved_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    def _infer_legacy_thread_safety_target(self):
        if (
            self.case_type == self.CaseType.SAFETY
            and self.safety_target_type is None
            and self.organization_post_id is None
            and self.organization_post_comment_id is None
            and self.thread_id is not None
            and self.thread_comment_id is None
            and self.evidence_submission_id is None
            and self.claim_id is None
        ):
            self.safety_target_type = self.SafetyTargetType.THREAD

    def clean(self):
        self._infer_legacy_thread_safety_target()
        super().clean()

        if self.safety_target_type in {self.SafetyTargetType.PARTNER_POST, self.SafetyTargetType.PARTNER_COMMENT}:
            valid_shape = (
                self.case_type == self.CaseType.SAFETY and self.organization_post_id is not None
                and not any((self.thread_id, self.thread_comment_id, self.claim_id, self.evidence_submission_id, self.organization_id))
                and ((self.safety_target_type == self.SafetyTargetType.PARTNER_POST and self.organization_post_comment_id is None)
                     or (self.safety_target_type == self.SafetyTargetType.PARTNER_COMMENT and self.organization_post_comment_id is not None
                         and self.organization_post_comment.post_id == self.organization_post_id))
            )
        elif self.organization_post_id or self.organization_post_comment_id:
            valid_shape = False
        elif self.case_type == self.CaseType.SAFETY:
            if not self.thread_id or not self.safety_target_type:
                raise ValidationError(
                    {"case_type": "Safety cases require a Community content target."}
                )

            if self.claim_id is not None:
                raise ValidationError(
                    {"case_type": "Safety cases cannot target a claim directly."}
                )

            if self.safety_target_type == self.SafetyTargetType.THREAD:
                valid_shape = (
                    self.thread_comment_id is None
                    and self.evidence_submission_id is None
                )
            elif self.safety_target_type == self.SafetyTargetType.COMMENT:
                valid_shape = (
                    self.thread_comment_id is not None
                    and self.evidence_submission_id is None
                    and (
                        not self.thread_comment_id
                        or self.thread_comment.thread_id == self.thread_id
                    )
                )
            elif self.safety_target_type == self.SafetyTargetType.EVIDENCE:
                valid_shape = (
                    self.thread_comment_id is None
                    and self.evidence_submission_id is not None
                    and (
                        not self.evidence_submission_id
                        or self.evidence_submission.thread_id == self.thread_id
                    )
                )
            else:
                valid_shape = False

        elif self.case_type == self.CaseType.EVIDENCE:
            valid_shape = (
                self.evidence_submission_id is not None
                and self.thread_id is None
                and self.thread_comment_id is None
                and self.claim_id is None
                and self.safety_target_type is None
            )

        elif self.case_type == self.CaseType.ADJUDICATION:
            valid_shape = (
                self.claim_id is not None
                and self.thread_id is None
                and self.thread_comment_id is None
                and self.evidence_submission_id is None
                and self.safety_target_type is None
            )
        else:
            valid_shape = False

        if not valid_shape:
            raise ValidationError(
                {
                    "case_type": (
                        "A moderation case must use only the target "
                        "appropriate for its case type."
                    )
                }
            )

    def save(self, *args, **kwargs):
        self._infer_legacy_thread_safety_target()
        return super().save(*args, **kwargs)

    class Meta:
        ordering = ["-created_at"]

        indexes = [
            models.Index(
                fields=["case_type", "status", "-created_at"],
                name="mod_case_type_status_idx",
            ),
            models.Index(
                fields=["assigned_to", "status"],
                name="mod_case_assignee_idx",
            ),
            models.Index(
                fields=["priority", "status", "-created_at"],
                name="mod_case_priority_idx",
            ),
            models.Index(
                fields=["organization", "status"],
                name="mod_case_org_status_idx",
            ),
        ]

        constraints = [
            models.CheckConstraint(condition=(Q(organization_post__isnull=True, organization_post_comment__isnull=True) & ~Q(safety_target_type__in=["PARTNER_POST", "PARTNER_COMMENT"])) | Q(case_type="SAFETY", safety_target_type="PARTNER_POST", thread__isnull=True, thread_comment__isnull=True, evidence_submission__isnull=True, claim__isnull=True, organization__isnull=True, organization_post__isnull=False, organization_post_comment__isnull=True) | Q(case_type="SAFETY", safety_target_type="PARTNER_COMMENT", thread__isnull=True, thread_comment__isnull=True, evidence_submission__isnull=True, claim__isnull=True, organization__isnull=True, organization_post__isnull=False, organization_post_comment__isnull=False), name="mod_case_partner_target_ck"),
            models.UniqueConstraint(fields=["organization_post"], condition=Q(case_type="SAFETY", safety_target_type="PARTNER_POST", status__in=["OPEN", "IN_REVIEW", "ESCALATED", "REOPENED"]), name="uniq_active_safety_partner_post"),
            models.UniqueConstraint(fields=["organization_post_comment"], condition=Q(case_type="SAFETY", safety_target_type="PARTNER_COMMENT", status__in=["OPEN", "IN_REVIEW", "ESCALATED", "REOPENED"]), name="uniq_active_safety_partner_comment"),
            models.UniqueConstraint(
                fields=["thread"],
                condition=Q(
                    case_type="SAFETY",
                    safety_target_type="THREAD",
                    status__in=[
                        "OPEN",
                        "IN_REVIEW",
                        "ESCALATED",
                        "REOPENED",
                    ],
                ),
                name="uniq_active_safety_case_thread",
            ),
            models.UniqueConstraint(
                fields=["thread_comment"],
                condition=Q(
                    case_type="SAFETY",
                    safety_target_type="COMMENT",
                    status__in=[
                        "OPEN",
                        "IN_REVIEW",
                        "ESCALATED",
                        "REOPENED",
                    ],
                ),
                name="uniq_active_safety_case_comment",
            ),
            models.UniqueConstraint(
                fields=["evidence_submission"],
                condition=Q(
                    case_type="SAFETY",
                    safety_target_type="EVIDENCE",
                    status__in=[
                        "OPEN",
                        "IN_REVIEW",
                        "ESCALATED",
                        "REOPENED",
                    ],
                ),
                name="uniq_active_safety_case_evidence",
            ),
            models.UniqueConstraint(
                fields=["evidence_submission"],
                condition=Q(
                    case_type="EVIDENCE",
                    status__in=[
                        "OPEN",
                        "IN_REVIEW",
                        "ESCALATED",
                        "REOPENED",
                    ],
                ),
                name="uniq_active_evidence_case",
            ),
            models.UniqueConstraint(
                fields=["claim"],
                condition=Q(
                    case_type="ADJUDICATION",
                    status__in=[
                        "OPEN",
                        "IN_REVIEW",
                        "ESCALATED",
                        "REOPENED",
                    ],
                ),
                name="uniq_active_adjudication_case",
            ),
        ]

    def __str__(self):
        return f"{self.get_case_type_display()} " f"{self.id} - {self.status}"


class CommunitySafetyDecision(models.Model):
    """Immutable authoritative outcome for one Platform Safety case."""

    class Action(models.TextChoices):
        DISMISS = "DISMISS", "Dismiss"
        REMOVE = "REMOVE", "Remove"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    moderation_case = models.OneToOneField(
        ModerationCase,
        on_delete=models.PROTECT,
        related_name="community_safety_decision",
    )
    class TargetType(models.TextChoices):
        THREAD = "THREAD", "Discussion"
        COMMENT = "COMMENT", "Comment"
        EVIDENCE = "EVIDENCE", "Evidence"
        PARTNER_POST = "PARTNER_POST", "Partner post or article"
        PARTNER_COMMENT = "PARTNER_COMMENT", "Partner post comment"

    action = models.CharField(max_length=20, choices=Action.choices)
    target_type = models.CharField(
        max_length=16,
        choices=TargetType.choices,
        default=TargetType.THREAD,
        db_index=True,
    )
    violation_code = models.CharField(max_length=64, blank=True, default="")
    policy_title_snapshot = models.CharField(max_length=160)
    policy_version = models.CharField(max_length=20)
    violation_label_snapshot = models.CharField(max_length=160, blank=True, default="")
    pre_removal_thread_status = models.CharField(
        max_length=20,
        choices=Thread.Status.choices,
        null=True,
        blank=True,
    )
    pre_removal_moderated_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    pre_removal_moderated_at = models.DateTimeField(null=True, blank=True)
    pre_removal_moderator_notes = models.TextField(null=True, blank=True)
    restoration_snapshot_complete = models.BooleanField(default=False)
    thread_id_snapshot = models.UUIDField(null=True, blank=True)
    post_id_snapshot = models.UUIDField(null=True, blank=True)
    content_organization = models.ForeignKey("Organization", on_delete=models.PROTECT, null=True, blank=True, related_name="community_safety_decisions")
    owner_organization_name_snapshot = models.CharField(max_length=255, blank=True, default="")
    target_id_snapshot = models.UUIDField()
    content_owner = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_safety_decisions",
    )
    owner_username_snapshot = models.CharField(max_length=150, blank=True, default="")
    content_excerpt_snapshot = models.TextField(blank=True, default="")
    rationale = models.TextField()
    decided_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_safety_decisions_made",
    )
    decided_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["-decided_at"]
        indexes = [
            models.Index(
                fields=["violation_code", "-decided_at"],
                name="community_safety_violation_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(condition=(Q(target_type__in=["THREAD", "COMMENT", "EVIDENCE"], thread_id_snapshot__isnull=False, post_id_snapshot__isnull=True, content_organization__isnull=True, owner_organization_name_snapshot="")) | (Q(target_type="PARTNER_POST", thread_id_snapshot__isnull=True, post_id_snapshot__isnull=False, content_organization__isnull=False, content_owner__isnull=True, owner_username_snapshot="") & ~Q(owner_organization_name_snapshot="")) | Q(target_type="PARTNER_COMMENT", thread_id_snapshot__isnull=True, post_id_snapshot__isnull=False, content_organization__isnull=True, owner_organization_name_snapshot=""), name="comm_safety_owner_context_ck"),
            models.CheckConstraint(
                condition=(
                    models.Q(action="DISMISS", violation_code="")
                    | (
                        models.Q(action="REMOVE")
                        & ~models.Q(violation_code="")
                    )
                ),
                name="comm_safety_action_violation",
            ),
        ]

    def clean(self):
        super().clean()
        if self.moderation_case_id:
            case = self.moderation_case
            if case.case_type != ModerationCase.CaseType.SAFETY:
                raise ValidationError(
                    {"moderation_case": "Community Safety decisions require a Safety case."}
                )

            if case.safety_target_type != self.target_type:
                raise ValidationError(
                    {
                        "target_type": (
                            "The Safety decision target type must match its moderation case."
                        )
                    }
                )

            expected_target_id = {
                ModerationCase.SafetyTargetType.THREAD: case.thread_id,
                ModerationCase.SafetyTargetType.COMMENT: case.thread_comment_id,
                ModerationCase.SafetyTargetType.EVIDENCE: case.evidence_submission_id,
                ModerationCase.SafetyTargetType.PARTNER_POST: case.organization_post_id,
                ModerationCase.SafetyTargetType.PARTNER_COMMENT: case.organization_post_comment_id,
            }.get(case.safety_target_type)

            if expected_target_id is None or self.target_id_snapshot != expected_target_id:
                raise ValidationError(
                    {
                        "target_id_snapshot": (
                            "The Safety decision target must match its moderation case."
                        )
                    }
                )

            if self.target_type in {self.TargetType.PARTNER_POST, self.TargetType.PARTNER_COMMENT}:
                if self.thread_id_snapshot is not None or self.post_id_snapshot != case.organization_post_id:
                    raise ValidationError({"post_id_snapshot": "Decision must match its institutional publication context."})
                if self.target_type == self.TargetType.PARTNER_POST:
                    if self.content_owner_id is not None or self.content_organization_id != case.organization_post.organization_id:
                        raise ValidationError({"content_organization": "Institutional content must have organizational ownership only."})
                elif self.content_organization_id is not None or self.content_owner_id != case.organization_post_comment.commenter_id:
                    raise ValidationError({"content_owner": "A personal comment must match its individual owner."})
            elif case.thread_id is None or self.thread_id_snapshot != case.thread_id:
                raise ValidationError(
                    {
                        "thread_id_snapshot": (
                            "The Safety decision discussion context must match its moderation case."
                        )
                    }
                )
        if self.action == self.Action.REMOVE and not self.violation_code:
            raise ValidationError(
                {"violation_code": "A removed-content decision requires a violation."}
            )
        if self.action == self.Action.DISMISS and self.violation_code:
            raise ValidationError(
                {"violation_code": "A dismissed Safety case cannot record a violation."}
            )
        if self.action == self.Action.REMOVE:
            if not self.restoration_snapshot_complete:
                raise ValidationError(
                    {
                        "restoration_snapshot_complete": (
                            "Removed Community content requires a complete restoration snapshot."
                        )
                    }
                )
            if self.target_type == self.TargetType.THREAD:
                if self.pre_removal_thread_status not in {
                    Thread.Status.PENDING,
                    Thread.Status.OPEN,
                    Thread.Status.CLOSED,
                }:
                    raise ValidationError(
                        {
                            "pre_removal_thread_status": (
                                "A removed discussion must preserve its prior thread status."
                            )
                        }
                    )
            elif self.pre_removal_thread_status is not None:
                raise ValidationError(
                    {
                        "pre_removal_thread_status": (
                            "Only discussion removals preserve a thread status."
                        )
                    }
                )
        else:
            if self.pre_removal_thread_status is not None:
                raise ValidationError(
                    {
                        "pre_removal_thread_status": (
                            "Dismissed Safety decisions cannot preserve a removal state."
                        )
                    }
                )
            if self.restoration_snapshot_complete:
                raise ValidationError(
                    {
                        "restoration_snapshot_complete": (
                            "Dismissed Safety decisions cannot carry a restoration snapshot."
                        )
                    }
                )

        if self.target_id_snapshot is None:
            raise ValidationError(
                {"target_id_snapshot": "Community Safety decisions require a target snapshot."}
            )

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Community Safety decisions are immutable and cannot be modified."
            )
        if (
            not self.target_id_snapshot
            and self.target_type == self.TargetType.THREAD
            and self.thread_id_snapshot
        ):
            self.target_id_snapshot = self.thread_id_snapshot
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Community Safety decisions are immutable and cannot be deleted directly."
        )

    def __str__(self):
        return f"{self.action} - Safety case {self.moderation_case_id}"


class CommunitySafetyReconsideration(models.Model):
    """One user-requested reconsideration of removed Community content."""

    class Outcome(models.TextChoices):
        UPHELD = "UPHELD", "Removal upheld"
        REVERSED = "REVERSED", "Removal reversed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    safety_decision = models.OneToOneField(
        CommunitySafetyDecision,
        on_delete=models.PROTECT,
        related_name="reconsideration",
    )
    requested_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_safety_reconsideration_requests",
    )
    request_statement = models.TextField()
    outcome = models.CharField(
        max_length=20,
        choices=Outcome.choices,
        blank=True,
        default="",
    )
    resolution_rationale = models.TextField(blank=True, default="")
    reviewed_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_safety_reconsiderations_reviewed",
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        outcome="",
                        reviewed_by__isnull=True,
                        resolved_at__isnull=True,
                        resolution_rationale="",
                    )
                    | (
                        models.Q(outcome__in=["UPHELD", "REVERSED"])
                        & models.Q(reviewed_by__isnull=False)
                        & models.Q(resolved_at__isnull=False)
                        & ~models.Q(resolution_rationale="")
                    )
                ),
                name="comm_safety_reconsideration_state_ck",
            ),
        ]

    def clean(self):
        super().clean()
        if (
            self.safety_decision_id
            and self.safety_decision.action != CommunitySafetyDecision.Action.REMOVE
        ):
            raise ValidationError(
                {"safety_decision": "Only removed content can be reconsidered."}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        state = self.outcome or "PENDING"
        return f"{state} - Safety decision {self.safety_decision_id}"


class CommunityAccountEnforcement(models.Model):
    """Human-issued Community account action derived from one Safety removal."""

    class Action(models.TextChoices):
        WARNING = "WARNING", "Warning"
        TEMPORARY_RESTRICTION = (
            "TEMPORARY_RESTRICTION",
            "Temporary Community restriction",
        )
        INDEFINITE_RESTRICTION = (
            "INDEFINITE_RESTRICTION",
            "Indefinite Community restriction",
        )

    class RevocationReason(models.TextChoices):
        REVIEW_REVERSED = "REVIEW_REVERSED", "Review reversed"
        BASIS_REVERSED = "BASIS_REVERSED", "Underlying content decision reversed"
        LIFTED_EARLY = "LIFTED_EARLY", "Restriction lifted early"
        SUPERSEDED = "SUPERSEDED", "Superseded by stronger restriction"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_account_enforcements",
    )
    username_snapshot = models.CharField(max_length=150)
    safety_decision = models.OneToOneField(
        CommunitySafetyDecision,
        on_delete=models.PROTECT,
        related_name="account_enforcement",
    )
    action = models.CharField(max_length=32, choices=Action.choices)
    user_rationale = models.TextField()
    internal_note = models.TextField(blank=True, default="")
    policy_title_snapshot = models.CharField(max_length=160)
    policy_version = models.CharField(max_length=20)
    violation_code_snapshot = models.CharField(max_length=64)
    violation_label_snapshot = models.CharField(max_length=160)
    restriction_ends_at = models.DateTimeField(null=True, blank=True)
    issued_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_account_enforcements_issued",
    )
    issued_at = models.DateTimeField(default=timezone.now, editable=False)
    user_seen_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_account_enforcements_revoked",
    )
    revocation_reason = models.CharField(
        max_length=32,
        choices=RevocationReason.choices,
        blank=True,
        default="",
    )
    revocation_rationale = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-issued_at", "-id"]
        indexes = [
            models.Index(
                fields=["user", "-issued_at"],
                name="comm_enforce_user_time_idx",
            ),
            models.Index(
                fields=["user", "restriction_ends_at"],
                name="comm_enforce_user_end_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        action="TEMPORARY_RESTRICTION",
                        restriction_ends_at__isnull=False,
                    )
                    | models.Q(
                        action__in=["WARNING", "INDEFINITE_RESTRICTION"],
                        restriction_ends_at__isnull=True,
                    )
                ),
                name="comm_enforce_action_expiry_ck",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        revoked_at__isnull=True,
                        revoked_by__isnull=True,
                        revocation_reason="",
                        revocation_rationale="",
                    )
                    | (
                        models.Q(revoked_at__isnull=False)
                        & ~models.Q(revocation_reason="")
                        & ~models.Q(revocation_rationale="")
                    )
                ),
                name="comm_enforce_revocation_state_ck",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(
                    action="INDEFINITE_RESTRICTION",
                    revoked_at__isnull=True,
                    user__isnull=False,
                ),
                name="comm_enforce_one_active_indef",
            ),
        ]

    def clean(self):
        super().clean()
        if self.safety_decision_id:
            decision = self.safety_decision
            if decision.action != CommunitySafetyDecision.Action.REMOVE:
                raise ValidationError(
                    {"safety_decision": "Account enforcement requires a removed-content Safety decision."}
                )
            if self.user_id is not None and decision.content_owner_id != self.user_id:
                raise ValidationError(
                    {"user": "Account enforcement must target the content owner from the Safety decision."}
                )
            if self.violation_code_snapshot != decision.violation_code:
                raise ValidationError(
                    {"violation_code_snapshot": "The enforcement violation must match its Safety decision."}
                )
            if self.policy_version != decision.policy_version:
                raise ValidationError(
                    {"policy_version": "The enforcement policy version must match its Safety decision."}
                )
        if not community_policy_supports_account_enforcement(
            self.policy_version
        ):
            raise ValidationError(
                {
                    "policy_version": (
                        "Account enforcement requires a Community Guidelines "
                        "version that authorizes account-level actions."
                    )
                }
            )
        if self._state.adding and self.user_id is None:
            raise ValidationError({"user": "A new account enforcement action requires a user."})
        if self.action == self.Action.TEMPORARY_RESTRICTION:
            if self.restriction_ends_at is None:
                raise ValidationError(
                    {"restriction_ends_at": "Temporary restrictions require an end time."}
                )
        elif self.restriction_ends_at is not None:
            raise ValidationError(
                {"restriction_ends_at": "Only temporary restrictions can have an automatic end time."}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.action} - {self.username_snapshot}"


class CommunityAccountEnforcementReview(models.Model):
    """One user-requested review of one Community account action."""

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        UNDER_REVIEW = "UNDER_REVIEW", "Under review"
        RESOLVED = "RESOLVED", "Resolved"
        MOOT = "MOOT", "Moot"

    class Outcome(models.TextChoices):
        UPHELD = "UPHELD", "Account action upheld"
        REVERSED = "REVERSED", "Account action reversed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    enforcement = models.OneToOneField(
        CommunityAccountEnforcement,
        on_delete=models.PROTECT,
        related_name="review",
    )
    requested_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_account_enforcement_reviews_requested",
    )
    request_statement = models.TextField()
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.SUBMITTED,
    )
    reviewer = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="community_account_enforcement_reviews",
    )
    reviewer_independence_note = models.TextField(blank=True, default="")
    independence_override_rationale = models.TextField(blank=True, default="")
    review_started_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(
        max_length=20,
        choices=Outcome.choices,
        blank=True,
        default="",
    )
    resolution_rationale = models.TextField(blank=True, default="")
    internal_note = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-submitted_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="SUBMITTED",
                        reviewer__isnull=True,
                        review_started_at__isnull=True,
                        outcome="",
                        resolved_at__isnull=True,
                    )
                    | models.Q(
                        status="UNDER_REVIEW",
                        reviewer__isnull=False,
                        review_started_at__isnull=False,
                        outcome="",
                        resolved_at__isnull=True,
                    )
                    | (
                        models.Q(
                            status="RESOLVED",
                            reviewer__isnull=False,
                            review_started_at__isnull=False,
                            outcome__in=["UPHELD", "REVERSED"],
                            resolved_at__isnull=False,
                        )
                        & ~models.Q(resolution_rationale="")
                    )
                    | (
                        models.Q(
                            status="MOOT",
                            outcome="",
                            resolved_at__isnull=False,
                        )
                        & ~models.Q(resolution_rationale="")
                    )
                ),
                name="comm_enforce_review_state_ck",
            ),
        ]

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.status} - enforcement {self.enforcement_id}"


class EvidenceReviewDecision(models.Model):
    class DecisionType(models.TextChoices):
        INDEPENDENT_REVIEW = "INDEPENDENT_REVIEW", "Independent Review"
        PRIOR_REVIEW_ACCEPTED = (
            "PRIOR_REVIEW_ACCEPTED",
            "Prior Review Accepted",
        )

    class Disposition(models.TextChoices):
        VERIFIED = "VERIFIED", "Verified"
        REJECTED = "REJECTED", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    evidence_submission = models.ForeignKey(
        EvidenceSubmission,
        on_delete=models.PROTECT,
        related_name="review_decisions",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="evidence_review_decisions",
    )
    moderation_case = models.ForeignKey(
        ModerationCase,
        on_delete=models.PROTECT,
        related_name="evidence_review_decisions",
    )
    reviewed_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="institutional_evidence_review_decisions",
    )
    decision_type = models.CharField(
        max_length=32,
        choices=DecisionType.choices,
        default=DecisionType.INDEPENDENT_REVIEW,
    )
    disposition = models.CharField(
        max_length=20,
        choices=Disposition.choices,
    )
    source_review = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="accepted_by_decisions",
    )
    notes = models.TextField(blank=True, default="")
    rejection_reason = models.CharField(
        max_length=30,
        choices=EvidenceSubmission.RejectionReason.choices,
        null=True,
        blank=True,
    )
    organization_name_snapshot = models.CharField(
        max_length=255,
        editable=False,
    )
    reviewer_username_snapshot = models.CharField(
        max_length=150,
        blank=True,
        editable=False,
    )
    reviewed_at = models.DateTimeField(
        default=timezone.now,
        editable=False,
    )
    created_at = models.DateTimeField(auto_now_add=True, editable=False)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(
                fields=["evidence_submission", "organization", "-reviewed_at"],
                name="evrev_evid_org_time_idx",
            ),
            models.Index(
                fields=["organization", "-reviewed_at"],
                name="evrev_org_time_idx",
            ),
        ]

    def clean(self):
        super().clean()
        if self.moderation_case_id is not None:
            if self.moderation_case.case_type != ModerationCase.CaseType.EVIDENCE:
                raise ValidationError(
                    {"moderation_case": "Evidence review decisions require an Evidence case."}
                )
            if (
                self.moderation_case.evidence_submission_id
                != self.evidence_submission_id
            ):
                raise ValidationError(
                    {"moderation_case": "The Evidence case must target the same evidence."}
                )
            if self.moderation_case.organization_id != self.organization_id:
                raise ValidationError(
                    {"moderation_case": "The Evidence case must belong to the reviewing organization."}
                )
        if (
            self.decision_type == self.DecisionType.PRIOR_REVIEW_ACCEPTED
            and self.source_review_id is None
        ):
            raise ValidationError(
                {"source_review": "Accepting a prior review requires its source review."}
            )
        if (
            self.decision_type == self.DecisionType.INDEPENDENT_REVIEW
            and self.source_review_id is not None
        ):
            raise ValidationError(
                {"source_review": "Independent reviews cannot reference a prior review."}
            )
        if self.source_review_id is not None:
            if (
                self.source_review.evidence_submission_id
                != self.evidence_submission_id
            ):
                raise ValidationError(
                    {"source_review": "The source review must concern the same evidence."}
                )
            if self.source_review.organization_id == self.organization_id:
                raise ValidationError(
                    {"source_review": "A prior review must come from another organization."}
                )
        if (
            self.decision_type == self.DecisionType.INDEPENDENT_REVIEW
            and self.disposition == self.Disposition.REJECTED
            and not self.rejection_reason
        ):
            raise ValidationError(
                {"rejection_reason": "Rejected evidence requires a rejection reason."}
            )
        if self.disposition == self.Disposition.VERIFIED and self.rejection_reason:
            raise ValidationError(
                {"rejection_reason": "Verified evidence cannot have a rejection reason."}
            )

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Evidence review decisions are immutable and cannot be modified."
            )
        self.organization_name_snapshot = self.organization.name
        self.reviewer_username_snapshot = (
            self.reviewed_by.username if self.reviewed_by_id else ""
        )
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Evidence review decisions cannot be deleted directly."
        )

    def __str__(self):
        return (
            f"{self.disposition} - Evidence {self.evidence_submission_id} "
            f"by {self.organization_name_snapshot}"
        )


class ModerationEvent(models.Model):
    class EventType(models.TextChoices):
        CASE_CREATED = "CASE_CREATED", "Case Created"
        CASE_CLAIMED = "CASE_CLAIMED", "Case Claimed"
        CASE_ASSIGNED = "CASE_ASSIGNED", "Case Assigned"
        CASE_UNASSIGNED = "CASE_UNASSIGNED", "Case Unassigned"

        REVIEW_STARTED = "REVIEW_STARTED", "Review Started"

        CASE_ESCALATED = "CASE_ESCALATED", "Case Escalated"
        CASE_RESOLVED = "CASE_RESOLVED", "Case Resolved"
        CASE_REOPENED = "CASE_REOPENED", "Case Reopened"
        CASE_CANCELLED = "CASE_CANCELLED", "Case Cancelled"

        SAFETY_DISMISSED = (
            "SAFETY_DISMISSED",
            "Safety Report Dismissed",
        )
        SAFETY_VIOLATION_CONFIRMED = (
            "SAFETY_VIOLATION_CONFIRMED",
            "Safety Violation Confirmed",
        )
        CONTENT_REMOVED = (
            "CONTENT_REMOVED",
            "Content Removed",
        )

        EVIDENCE_VERIFIED = (
            "EVIDENCE_VERIFIED",
            "Evidence Verified",
        )
        EVIDENCE_REJECTED = (
            "EVIDENCE_REJECTED",
            "Evidence Rejected",
        )
        EVIDENCE_REOPENED = (
            "EVIDENCE_REOPENED",
            "Evidence Review Reopened",
        )

        ADJUDICATION_STARTED = (
            "ADJUDICATION_STARTED",
            "Adjudication Started",
        )
        VERDICT_ISSUED = (
            "VERDICT_ISSUED",
            "Verdict Issued",
        )
        VERDICT_REOPENED = (
            "VERDICT_REOPENED",
            "Verdict Reopened",
        )
        VERDICT_REVISED = (
            "VERDICT_REVISED",
            "Verdict Revised",
        )

        ARTICLE_DRAFT_CREATED = (
            "ARTICLE_DRAFT_CREATED",
            "Article Draft Created",
        )
        ARTICLE_SUBMITTED = (
            "ARTICLE_SUBMITTED",
            "Article Submitted for Review",
        )
        ARTICLE_RETURNED_FOR_REWORK = (
            "ARTICLE_RETURNED_FOR_REWORK",
            "Article Returned for Rework",
        )
        ARTICLE_ABANDONED = (
            "ARTICLE_ABANDONED",
            "Article Abandoned",
        )
        ARTICLE_PUBLISHED = (
            "ARTICLE_PUBLISHED",
            "Article Published",
        )
        ARTICLE_REVISED = (
            "ARTICLE_REVISED",
            "Article Revised",
        )
        FACTUAL_CORRECTION_REQUESTED = (
            "FACTUAL_CORRECTION_REQUESTED",
            "Factual Correction Requested",
        )
        FACTUAL_CORRECTION_PROPOSAL_PREPARED = (
            "FACTUAL_CORRECTION_PROPOSAL_PREPARED",
            "Factual Correction Proposal Prepared",
        )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    case = models.ForeignKey(
        ModerationCase,
        on_delete=models.CASCADE,
        related_name="events",
    )

    actor = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moderation_events",
    )

    event_type = models.CharField(
        max_length=50,
        choices=EventType.choices,
        db_index=True,
    )

    from_status = models.CharField(
        max_length=20,
        blank=True,
        null=True,
    )

    to_status = models.CharField(
        max_length=20,
        blank=True,
        null=True,
    )

    reason_code = models.CharField(
        max_length=50,
        blank=True,
        null=True,
    )

    notes = models.TextField(
        blank=True,
        null=True,
    )

    metadata = models.JSONField(
        default=dict,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["created_at"]

        indexes = [
            models.Index(
                fields=["case", "created_at"],
                name="mod_event_case_time_idx",
            ),
            models.Index(
                fields=["event_type", "-created_at"],
                name="mod_event_type_time_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Moderation events are append-only and cannot be modified."
            )

        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Moderation events are append-only and cannot be deleted directly."
        )

    def __str__(self):
        return f"{self.event_type} - " f"Case {self.case_id}"


class AccountabilityEvent(models.Model):
    class AuthorityScope(models.TextChoices):
        PERSONAL = "PERSONAL", "Personal"
        ORGANIZATION = "ORGANIZATION", "Organization"
        PLATFORM = "PLATFORM", "Platform"
        SYSTEM = "SYSTEM", "System"

    class ActionType(models.TextChoices):
        PARTNERSHIP_APPLICATION_SUBMITTED = (
            "PARTNERSHIP_APPLICATION_SUBMITTED",
            "Partnership Application Submitted",
        )
        PARTNERSHIP_APPLICATION_REVIEW_STARTED = (
            "PARTNERSHIP_APPLICATION_REVIEW_STARTED",
            "Partnership Application Review Started",
        )
        PARTNERSHIP_APPLICATION_APPROVED = (
            "PARTNERSHIP_APPLICATION_APPROVED",
            "Partnership Application Approved",
        )
        PARTNERSHIP_APPLICATION_REJECTED = (
            "PARTNERSHIP_APPLICATION_REJECTED",
            "Partnership Application Rejected",
        )
        PARTNERSHIP_APPLICATION_ONBOARDING_COMPLETED = (
            "PARTNERSHIP_APPLICATION_ONBOARDING_COMPLETED",
            "Partnership Application Onboarding Completed",
        )
        ORGANIZATION_CREATED = (
            "ORGANIZATION_CREATED",
            "Organization Created",
        )
        ORGANIZATION_PLATFORM_TRUST_UPDATED = (
            "ORGANIZATION_PLATFORM_TRUST_UPDATED",
            "Organization Platform Trust Updated",
        )
        INSTITUTION_CREATED = (
            "INSTITUTION_CREATED",
            "Institution Created",
        )
        ORGANIZATION_INSTITUTION_AFFILIATION_UPDATED = (
            "ORGANIZATION_INSTITUTION_AFFILIATION_UPDATED",
            "Organization Institution Affiliation Updated",
        )
        ORGANIZATION_VERIFICATION_SCOPE_APPROVED = (
            "ORGANIZATION_VERIFICATION_SCOPE_APPROVED",
            "Organization Verification Scope Approved",
        )
        ORGANIZATION_VERIFICATION_SCOPE_REQUESTED = (
            "ORGANIZATION_VERIFICATION_SCOPE_REQUESTED",
            "Organization Verification Scope Requested",
        )
        ORGANIZATION_VERIFICATION_SCOPE_ACTIVATED = (
            "ORGANIZATION_VERIFICATION_SCOPE_ACTIVATED",
            "Organization Verification Scope Activated",
        )
        ORGANIZATION_VERIFICATION_SPECIALIZATIONS_UPDATED = (
            "ORGANIZATION_VERIFICATION_SPECIALIZATIONS_UPDATED",
            "Organization Verification Specializations Updated",
        )
        CLAIM_INVESTIGATION_CLASSIFIED = (
            "CLAIM_INVESTIGATION_CLASSIFIED",
            "Claim Investigation Classified",
        )
        CLAIM_INSTITUTION_CONTEXT_UPDATED = (
            "CLAIM_INSTITUTION_CONTEXT_UPDATED",
            "Claim Institution Context Updated",
        )
        VERIFICATION_ASSIGNMENT_CREATED = (
            "VERIFICATION_ASSIGNMENT_CREATED",
            "Verification Assignment Created",
        )
        VERIFICATION_ASSIGNMENT_CLAIMED = (
            "VERIFICATION_ASSIGNMENT_CLAIMED",
            "Verification Assignment Claimed",
        )
        VERIFICATION_ASSIGNMENT_RELEASED = (
            "VERIFICATION_ASSIGNMENT_RELEASED",
            "Verification Assignment Released",
        )
        VERIFICATION_ASSIGNMENT_COMPLETED = (
            "VERIFICATION_ASSIGNMENT_COMPLETED",
            "Verification Assignment Completed",
        )
        ORGANIZATION_MEMBERSHIP_ROLE_CHANGED = (
            "ORGANIZATION_MEMBERSHIP_ROLE_CHANGED",
            "Organization Membership Role Changed",
        )
        ORGANIZATION_MEMBERSHIP_SUSPENDED = (
            "ORGANIZATION_MEMBERSHIP_SUSPENDED",
            "Organization Membership Suspended",
        )
        ORGANIZATION_MEMBERSHIP_RESTORED = (
            "ORGANIZATION_MEMBERSHIP_RESTORED",
            "Organization Membership Restored",
        )
        ORGANIZATION_MEMBERSHIP_REMOVED = (
            "ORGANIZATION_MEMBERSHIP_REMOVED",
            "Organization Membership Removed",
        )
        ORGANIZATION_INVITATION_CREATED = (
            "ORGANIZATION_INVITATION_CREATED",
            "Organization Invitation Created",
        )
        ORGANIZATION_INVITATION_RESENT = (
            "ORGANIZATION_INVITATION_RESENT",
            "Organization Invitation Resent",
        )
        ORGANIZATION_INVITATION_CANCELLED = (
            "ORGANIZATION_INVITATION_CANCELLED",
            "Organization Invitation Cancelled",
        )
        ORGANIZATION_INVITATION_ACCEPTED = (
            "ORGANIZATION_INVITATION_ACCEPTED",
            "Organization Invitation Accepted",
        )
        ORGANIZATION_INVITATION_EXPIRED = (
            "ORGANIZATION_INVITATION_EXPIRED",
            "Organization Invitation Expired",
        )
        ORGANIZATION_PUBLIC_PROFILE_UPDATED = (
            "ORGANIZATION_PUBLIC_PROFILE_UPDATED",
            "Organization Public Profile Updated",
        )
        ORGANIZATION_LOGO_UPDATED = (
            "ORGANIZATION_LOGO_UPDATED",
            "Organization Logo Updated",
        )
        ORGANIZATION_LOGO_REMOVED = (
            "ORGANIZATION_LOGO_REMOVED",
            "Organization Logo Removed",
        )
        PARTNER_POST_CHANGED = "PARTNER_POST_CHANGED", "Partner Publication Changed"
        LANDING_PAGE_DRAFT_UPDATED = "LANDING_PAGE_DRAFT_UPDATED", "Landing Page Draft Updated"
        LANDING_PAGE_PUBLISHED = "LANDING_PAGE_PUBLISHED", "Landing Page Published"
        SAFETY_CASE_CLAIMED = "SAFETY_CASE_CLAIMED", "Safety Case Claimed"
        SAFETY_CASE_RELEASED = "SAFETY_CASE_RELEASED", "Safety Case Released"
        SAFETY_CASE_ESCALATED = "SAFETY_CASE_ESCALATED", "Safety Case Escalated"
        SAFETY_DISMISSED = "SAFETY_DISMISSED", "Safety Dismissed"
        SAFETY_CONTENT_REMOVED = (
            "SAFETY_CONTENT_REMOVED",
            "Safety Content Removed",
        )
        COMMUNITY_WARNING_ISSUED = (
            "COMMUNITY_WARNING_ISSUED",
            "Community Warning Issued",
        )
        COMMUNITY_RESTRICTION_ISSUED = (
            "COMMUNITY_RESTRICTION_ISSUED",
            "Community Restriction Issued",
        )
        COMMUNITY_ENFORCEMENT_REVIEW_SUBMITTED = (
            "COMMUNITY_ENFORCEMENT_REVIEW_SUBMITTED",
            "Community Enforcement Review Submitted",
        )
        COMMUNITY_ENFORCEMENT_REVIEW_STARTED = (
            "COMMUNITY_ENFORCEMENT_REVIEW_STARTED",
            "Community Enforcement Review Started",
        )
        COMMUNITY_ENFORCEMENT_UPHELD = (
            "COMMUNITY_ENFORCEMENT_UPHELD",
            "Community Enforcement Upheld",
        )
        COMMUNITY_ENFORCEMENT_REVERSED = (
            "COMMUNITY_ENFORCEMENT_REVERSED",
            "Community Enforcement Reversed",
        )
        COMMUNITY_ENFORCEMENT_BASIS_REVERSED = (
            "COMMUNITY_ENFORCEMENT_BASIS_REVERSED",
            "Community Enforcement Basis Reversed",
        )
        COMMUNITY_RESTRICTION_LIFTED = (
            "COMMUNITY_RESTRICTION_LIFTED",
            "Community Restriction Lifted",
        )
        COMMUNITY_RESTRICTION_SUPERSEDED = (
            "COMMUNITY_RESTRICTION_SUPERSEDED",
            "Community Restriction Superseded",
        )
        PLATFORM_SAFETY_MODERATOR_REVOKED = (
            "PLATFORM_SAFETY_MODERATOR_REVOKED",
            "Platform Safety Moderator Revoked",
        )
        PLATFORM_STAFF_INVITATION_CREATED = (
            "PLATFORM_STAFF_INVITATION_CREATED",
            "Platform Staff Invitation Created",
        )
        PLATFORM_STAFF_INVITATION_RESENT = (
            "PLATFORM_STAFF_INVITATION_RESENT",
            "Platform Staff Invitation Resent",
        )
        PLATFORM_STAFF_INVITATION_CANCELLED = (
            "PLATFORM_STAFF_INVITATION_CANCELLED",
            "Platform Staff Invitation Cancelled",
        )
        PLATFORM_STAFF_INVITATION_ACCEPTED = (
            "PLATFORM_STAFF_INVITATION_ACCEPTED",
            "Platform Staff Invitation Accepted",
        )
        PLATFORM_STAFF_INVITATION_EXPIRED = (
            "PLATFORM_STAFF_INVITATION_EXPIRED",
            "Platform Staff Invitation Expired",
        )
        EVIDENCE_REOPENED = "EVIDENCE_REOPENED", "Evidence Reopened"
        EVIDENCE_PRIOR_REVIEW_ACCEPTED = (
            "EVIDENCE_PRIOR_REVIEW_ACCEPTED",
            "Prior Evidence Review Accepted",
        )
        EVIDENCE_VERIFIED = "EVIDENCE_VERIFIED", "Evidence Verified"
        EVIDENCE_REJECTED = "EVIDENCE_REJECTED", "Evidence Rejected"
        ADJUDICATION_STARTED = "ADJUDICATION_STARTED", "Adjudication Started"
        VERDICT_ISSUED = "VERDICT_ISSUED", "Verdict Issued"
        VERDICT_REVISED = "VERDICT_REVISED", "Verdict Revised"
        ARTICLE_DRAFT_CREATED = "ARTICLE_DRAFT_CREATED", "Article Draft Created"
        ARTICLE_DRAFT_SAVED = "ARTICLE_DRAFT_SAVED", "Article Draft Saved"
        ARTICLE_SUBMITTED = "ARTICLE_SUBMITTED", "Article Submitted"
        ARTICLE_RETURNED_FOR_REWORK = (
            "ARTICLE_RETURNED_FOR_REWORK",
            "Article Returned For Rework",
        )
        ARTICLE_ABANDONED = "ARTICLE_ABANDONED", "Article Abandoned"
        ARTICLE_PUBLISHED = "ARTICLE_PUBLISHED", "Article Published"
        ARTICLE_REVISION_DRAFTED = (
            "ARTICLE_REVISION_DRAFTED",
            "Article Revision Drafted",
        )
        ARTICLE_REVISED = "ARTICLE_REVISED", "Article Revised"
        FACTUAL_CORRECTION_REQUESTED = (
            "FACTUAL_CORRECTION_REQUESTED",
            "Factual Correction Requested",
        )
        FACTUAL_CORRECTION_PROPOSAL_SAVED = (
            "FACTUAL_CORRECTION_PROPOSAL_SAVED",
            "Factual Correction Proposal Saved",
        )
        FACTUAL_CORRECTION_PROPOSAL_PREPARED = (
            "FACTUAL_CORRECTION_PROPOSAL_PREPARED",
            "Factual Correction Proposal Prepared",
        )
        FACTUAL_CORRECTION_CANCELLED = (
            "FACTUAL_CORRECTION_CANCELLED",
            "Factual Correction Cancelled",
        )
        FACTUAL_CORRECTION_PUBLISHED = (
            "FACTUAL_CORRECTION_PUBLISHED",
            "Factual Correction Published",
        )

    class ResourceType(models.TextChoices):
        VERIFICATION_ASSIGNMENT = (
            "VERIFICATION_ASSIGNMENT",
            "Verification Assignment",
        )
        ORGANIZATION_MEMBERSHIP = (
            "ORGANIZATION_MEMBERSHIP",
            "Organization Membership",
        )
        ORGANIZATION_INVITATION = (
            "ORGANIZATION_INVITATION",
            "Organization Invitation",
        )
        ORGANIZATION = "ORGANIZATION", "Organization"
        PARTNERSHIP_APPLICATION = (
            "PARTNERSHIP_APPLICATION",
            "Partnership Application",
        )
        INSTITUTION = "INSTITUTION", "Institution"
        ORGANIZATION_INSTITUTION_AFFILIATION = (
            "ORGANIZATION_INSTITUTION_AFFILIATION",
            "Organization Institution Affiliation",
        )
        CLAIM = "CLAIM", "Claim"
        MODERATION_CASE = "MODERATION_CASE", "Moderation Case"
        THREAD = "THREAD", "Thread"
        PARTNER_POST = "PARTNER_POST", "Partner Publication"
        LANDING_PAGE = "LANDING_PAGE", "Landing Page"
        USER_ACCOUNT = "USER_ACCOUNT", "User Account"
        PLATFORM_STAFF_INVITATION = (
            "PLATFORM_STAFF_INVITATION",
            "Platform Staff Invitation",
        )
        EVIDENCE_SUBMISSION = "EVIDENCE_SUBMISSION", "Evidence Submission"
        ADJUDICATION_DECISION = (
            "ADJUDICATION_DECISION",
            "Adjudication Decision",
        )
        OFFICIAL_FACT_CHECK = "OFFICIAL_FACT_CHECK", "Official Fact Check"
        FACTUAL_CORRECTION_REQUEST = (
            "FACTUAL_CORRECTION_REQUEST",
            "Factual Correction Request",
        )
        FACTUAL_CORRECTION_PROPOSAL = (
            "FACTUAL_CORRECTION_PROPOSAL",
            "Factual Correction Proposal",
        )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accountability_events",
    )
    actor_id_snapshot = models.CharField(max_length=255, blank=True)
    actor_username_snapshot = models.CharField(max_length=150, blank=True)
    authority_scope = models.CharField(
        max_length=20,
        choices=AuthorityScope.choices,
    )
    authority_organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="authority_accountability_events",
    )
    authority_organization_name_snapshot = models.CharField(
        max_length=255,
        blank=True,
    )
    subject_organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="subject_accountability_events",
    )
    subject_organization_name_snapshot = models.CharField(
        max_length=255,
        blank=True,
    )
    capability = models.CharField(max_length=64, blank=True)
    action_type = models.CharField(max_length=64, choices=ActionType.choices)
    resource_type = models.CharField(max_length=64, choices=ResourceType.choices)
    resource_id = models.CharField(max_length=255)
    previous_state = models.JSONField(default=dict, blank=True)
    new_state = models.JSONField(default=dict, blank=True)
    reason_code = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    context = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["authority_scope", "-created_at"],
                name="acct_scope_time_idx",
            ),
            models.Index(
                fields=["authority_organization", "-created_at"],
                name="acct_auth_org_time_idx",
            ),
            models.Index(
                fields=["subject_organization", "-created_at"],
                name="acct_subject_org_time_idx",
            ),
            models.Index(
                fields=["actor", "-created_at"],
                name="acct_actor_time_idx",
            ),
            models.Index(
                fields=["action_type", "-created_at"],
                name="acct_action_time_idx",
            ),
            models.Index(
                fields=["resource_type", "resource_id", "-created_at"],
                name="acct_resource_time_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Accountability events are append-only and cannot be modified."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Accountability events are append-only and cannot be deleted directly."
        )

    def __str__(self):
        return f"{self.action_type} - {self.resource_type} {self.resource_id}"


class OrganizationGovernanceSupportingBasis(models.Model):
    """
    Restricted supporting material for a formal Partner Organization governance
    decision.

    AccountabilityEvent remains the immutable audit record. This related row is
    deliberately separate so sensitive internal basis can be redacted later
    without rewriting the historical fact that a supporting basis existed.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    governance_event = models.OneToOneField(
        AccountabilityEvent,
        on_delete=models.PROTECT,
        related_name="governance_supporting_basis",
    )
    summary = models.TextField()
    references = models.JSONField(default=list, blank=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_organization_governance_supporting_bases",
    )
    redacted_at = models.DateTimeField(null=True, blank=True)
    redacted_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="redacted_organization_governance_supporting_bases",
    )
    redaction_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"Supporting basis for accountability event {self.governance_event_id}"


class OrganizationGovernanceNoticeRecipient(models.Model):
    """Durable recipient/access record for a Partner governance notice.

    The linked AccountabilityEvent remains the authoritative governance
    decision. This row records who was entitled to receive/read the notice at
    decision time and tracks delivery/view state without duplicating the
    governance rationale or internal supporting basis.
    """

    class Audience(models.TextChoices):
        ADMIN = "ADMIN", "Organization Admin"
        MEMBER = "MEMBER", "Organization Member"

    class DeliveryStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"
        SKIPPED = "SKIPPED", "Skipped"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    governance_event = models.ForeignKey(
        AccountabilityEvent,
        on_delete=models.PROTECT,
        related_name="governance_notice_recipients",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="organization_governance_notice_recipients",
    )
    audience = models.CharField(max_length=16, choices=Audience.choices)
    can_read_notice = models.BooleanField(default=True)
    in_app_status = models.CharField(
        max_length=16,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
    )
    email_status = models.CharField(
        max_length=16,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
    )
    in_app_attempts = models.PositiveSmallIntegerField(default=0)
    email_attempts = models.PositiveSmallIntegerField(default=0)
    last_delivery_error = models.TextField(blank=True, default="")
    last_delivery_attempt_at = models.DateTimeField(null=True, blank=True)
    viewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["governance_event", "user"],
                name="org_gov_notice_event_user_uniq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["user", "-created_at"],
                name="org_gov_notice_user_idx",
            ),
            models.Index(
                fields=["governance_event", "audience"],
                name="org_gov_notice_event_aud_idx",
            ),
        ]

    def __str__(self):
        return f"Governance notice recipient {self.pk}"


class OrganizationGovernanceFallbackDelivery(models.Model):
    """Durable no-Admin fallback communication record for a governance event."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"
        NOT_DELIVERABLE = "NOT_DELIVERABLE", "Not deliverable"
        OUT_OF_BAND_RECORDED = "OUT_OF_BAND_RECORDED", "Out-of-band notice recorded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    governance_event = models.OneToOneField(
        AccountabilityEvent,
        on_delete=models.PROTECT,
        related_name="governance_fallback_delivery",
    )
    contact_email = models.EmailField(max_length=254, blank=True, default="")
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.PENDING,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.TextField(blank=True, default="")
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    out_of_band_method = models.CharField(max_length=80, blank=True, default="")
    out_of_band_details = models.TextField(blank=True, default="")
    recorded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recorded_organization_governance_fallback_deliveries",
    )
    recorded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(
                fields=["status", "-created_at"],
                name="org_gov_fallback_status_idx",
            ),
        ]

    def __str__(self):
        return f"Governance fallback delivery {self.pk}"


class OrganizationGovernanceReconsideration(models.Model):
    """Organization-requested review of a specific Partner suspension."""

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        UNDER_REVIEW = "UNDER_REVIEW", "Under review"
        RESOLVED = "RESOLVED", "Resolved"
        MOOT = "MOOT", "Moot"

    class Outcome(models.TextChoices):
        UPHELD = "UPHELD", "Upheld"
        REVOKED = "REVOKED", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="governance_reconsiderations",
    )
    suspension_event = models.ForeignKey(
        AccountabilityEvent,
        on_delete=models.PROTECT,
        related_name="governance_reconsiderations",
    )
    notice_recipient = models.ForeignKey(
        OrganizationGovernanceNoticeRecipient,
        on_delete=models.PROTECT,
        related_name="reconsiderations",
    )
    requested_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="requested_governance_reconsiderations",
    )
    grounds = models.JSONField(default=list)
    request_statement = models.TextField()
    supporting_references = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.SUBMITTED,
        db_index=True,
    )
    reviewer = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_governance_reconsiderations",
    )
    reviewer_independence_note = models.TextField(blank=True, default="")
    independence_override_rationale = models.TextField(blank=True, default="")
    outcome = models.CharField(
        max_length=16,
        choices=Outcome.choices,
        blank=True,
        default="",
    )
    resolution_rationale = models.TextField(blank=True, default="")
    internal_supporting_basis = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(auto_now_add=True)
    review_started_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-submitted_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["suspension_event"],
                condition=Q(status__in=["SUBMITTED", "UNDER_REVIEW"]),
                name="org_gov_reconsideration_one_open",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status", "-submitted_at"],
                name="org_gov_reconsider_org_idx",
            ),
        ]

    def __str__(self):
        return f"Governance reconsideration {self.pk}"


class AdjudicationDecision(models.Model):
    class Verdict(models.TextChoices):
        FACT = "FACT", "Fact"
        FAKE = "FAKE", "Fake"
        MISLEADING = "MISLEADING", "Misleading"
        SATIRE = "SATIRE", "Satire"
        UNVERIFIED = "UNVERIFIED", "Unverified"

    class DecisionSource(models.TextChoices):
        HUMAN_REVIEW = (
            "HUMAN_REVIEW",
            "Human Review",
        )
        LEGACY_MIGRATION = (
            "LEGACY_MIGRATION",
            "Legacy Migration",
        )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    claim = models.ForeignKey(
        Claim,
        on_delete=models.PROTECT,
        related_name="adjudication_decisions",
    )

    moderation_case = models.ForeignKey(
        ModerationCase,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="adjudication_decisions",
    )

    verdict = models.CharField(
        max_length=20,
        choices=Verdict.choices,
    )

    canonical_claim = models.TextField(
        blank=True,
    )

    rationale = models.TextField(
        blank=True,
    )

    decided_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="adjudication_decisions",
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="adjudication_decisions",
    )

    verification_run = models.ForeignKey(
        VerificationRun,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="adjudication_decisions",
    )

    ai_verdict_snapshot = models.CharField(
        max_length=20,
        null=True,
        blank=True,
    )

    ai_confidence_snapshot = models.FloatField(
        null=True,
        blank=True,
    )

    ai_summary_snapshot = models.TextField(
        null=True,
        blank=True,
    )

    ai_pipeline_version_snapshot = models.CharField(
        max_length=32,
        null=True,
        blank=True,
    )

    decision_source = models.CharField(
        max_length=30,
        choices=DecisionSource.choices,
        default=DecisionSource.HUMAN_REVIEW,
    )

    revision_number = models.PositiveIntegerField(
        default=1,
    )

    supersedes = models.OneToOneField(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="superseded_by",
    )

    is_current = models.BooleanField(
        default=True,
        db_index=True,
    )

    decided_at = models.DateTimeField(
        default=timezone.now,
    )

    class Meta:
        ordering = [
            "-decided_at",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=["claim"],
                condition=Q(is_current=True),
                name=("uniq_current_adjudication_" "decision_claim"),
            ),
            models.UniqueConstraint(
                fields=[
                    "claim",
                    "revision_number",
                ],
                name=("uniq_adjudication_" "claim_revision"),
            ),
        ]

        indexes = [
            models.Index(
                fields=[
                    "claim",
                    "is_current",
                ],
                name="adj_dec_claim_current_idx",
            ),
            models.Index(
                fields=[
                    "organization",
                    "-decided_at",
                ],
                name="adj_dec_org_time_idx",
            ),
        ]

    def clean(self):
        super().clean()

        if self.supersedes_id and self.supersedes.claim_id != self.claim_id:
            raise ValidationError(
                {
                    "supersedes": "An adjudication decision "
                    "may only supersede a "
                    "decision for the same claim."
                }
            )

    @property
    def ai_agrees(self):
        if not self.ai_verdict_snapshot:
            return None

        return self.ai_verdict_snapshot == self.verdict

    def __str__(self):
        return (
            f"{self.verdict} - "
            f"Claim {self.claim_id} "
            f"(revision {self.revision_number})"
        )


class AdjudicationDecisionEvidenceReviewBasis(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    decision = models.ForeignKey(
        AdjudicationDecision,
        on_delete=models.PROTECT,
        related_name="evidence_review_basis",
    )
    evidence_submission = models.ForeignKey(
        EvidenceSubmission,
        on_delete=models.PROTECT,
        related_name="adjudication_review_basis",
    )
    review_decision = models.ForeignKey(
        EvidenceReviewDecision,
        on_delete=models.PROTECT,
        related_name="adjudication_basis_records",
    )
    captured_at = models.DateTimeField(auto_now_add=True, editable=False)

    class Meta:
        ordering = ["captured_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["decision", "evidence_submission"],
                name="uniq_adj_dec_evidence_review_basis",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Adjudication evidence review basis records are immutable."
            )
        if (
            self.review_decision.evidence_submission_id
            != self.evidence_submission_id
        ):
            raise ValidationError(
                "The evidence review basis must match its evidence submission."
            )
        if (
            self.evidence_submission.thread.claim_id
            != self.decision.claim_id
        ):
            raise ValidationError(
                "The evidence review basis must belong to the adjudicated claim."
            )
        if self.review_decision.organization_id != self.decision.organization_id:
            raise ValidationError(
                "The adjudication must rely on a review basis adopted by its organization."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Adjudication evidence review basis records cannot be deleted directly."
        )


class AdjudicationDecisionEvidenceSnapshot(models.Model):
    CURRENT_SCHEMA_VERSION = EVIDENCE_SNAPSHOT_SCHEMA_VERSION
    EVIDENCE_RECORD_FIELDS = EVIDENCE_SNAPSHOT_RECORD_FIELDS

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    decision = models.OneToOneField(
        AdjudicationDecision,
        on_delete=models.PROTECT,
        related_name="evidence_snapshot",
    )
    claim_id = models.UUIDField(
        editable=False,
    )
    schema_version = models.PositiveSmallIntegerField(
        default=CURRENT_SCHEMA_VERSION,
        editable=False,
    )
    captured_at = models.DateTimeField(
        auto_now_add=True,
        editable=False,
    )
    evidence_records = models.JSONField(
        default=list,
        editable=False,
    )

    class Meta:
        ordering = ["-captured_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Decision evidence snapshots are immutable and cannot be modified."
            )
        if str(self.claim_id) != str(self.decision.claim_id):
            raise ValidationError(
                "Snapshot claim identity must match its adjudication decision."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Decision evidence snapshots cannot be deleted directly.")

    def __str__(self):
        return f"Evidence snapshot for decision {self.decision_id}"


class Vote(models.Model):
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["evidence", "voter"], name="unique_vote_per_evidence_per_user"
            )
        ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    evidence = models.ForeignKey(
        EvidenceSubmission, on_delete=models.CASCADE, related_name="votes"
    )
    voter = models.ForeignKey(
        "auth.User", on_delete=models.CASCADE, related_name="user_votes"
    )
    vote_value = models.BooleanField()  # True for upvote, False for downvote
    vote_trust_snapshot = models.FloatField(blank=True, null=True)
    vote_resolved_actions_snapshot = models.PositiveIntegerField(
        blank=True,
        null=True,
    )
    vote_validated_actions_snapshot = models.PositiveIntegerField(
        blank=True,
        null=True,
    )
    vote_reputation_weight_snapshot = models.FloatField(
        blank=True,
        null=True,
    )
    voted_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Vote {self.id} - Evidence ID: {self.evidence.id} - Voter: {self.voter.username} - Vote: {'Upvote' if self.vote_value else 'Downvote'}"


class ThreadComment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    thread = models.ForeignKey(
        Thread, on_delete=models.CASCADE, related_name="comments"
    )
    commenter = models.ForeignKey(
        "auth.User", on_delete=models.CASCADE, related_name="user_comments"
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="replies",
    )
    comment_text = models.TextField(blank=True, null=True)
    comment_rich = models.JSONField(blank=True, null=True)
    commented_at = models.DateTimeField(auto_now_add=True)
    safety_removed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    safety_removed_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="safety_removed_comments",
    )

    def clean(self):
        super().clean()
        if self.parent_id and self.thread_id and self.parent.thread_id != self.thread_id:
            raise ValidationError(
                {"parent": "Parent comment must belong to the same thread."}
            )

    def save(self, *args, **kwargs):
        if not self._state.adding:
            original_parent_id = type(self).objects.only("parent_id").get(
                pk=self.pk
            ).parent_id
            if original_parent_id != self.parent_id:
                raise ValidationError(
                    {"parent": "Cannot be changed after comment creation."}
                )
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"ThreadComment {self.id} - Thread ID: {self.thread.id} - Commenter: {self.commenter.username}"


class ThreadCommentLike(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    comment = models.ForeignKey(
        ThreadComment,
        on_delete=models.CASCADE,
        related_name="likes",
    )
    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="thread_comment_likes",
    )
    liked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["comment", "user"],
                name="unique_thread_comment_like",
            )
        ]

    def __str__(self):
        return f"ThreadCommentLike {self.id} - Comment ID: {self.comment_id} - User: {self.user.username}"


class OfficialFactCheck(models.Model):
    class PublicationStatus(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        IN_REVIEW = "IN_REVIEW", "In Review"
        PUBLISHED = "PUBLISHED", "Published"
        ARCHIVED = "ARCHIVED", "Archived"

    class RevisionKind(models.TextChoices):
        INITIAL = "INITIAL", "Initial"
        EDITORIAL_REVISION = "EDITORIAL_REVISION", "Editorial revision"
        FACTUAL_CORRECTION = "FACTUAL_CORRECTION", "Factual correction"

    @classmethod
    def initial_workflow_queryset(cls):
        """Return rows compatible with the INITIAL publication workflow."""
        return cls.objects.filter(
            Q(revision_kind=cls.RevisionKind.INITIAL)
            | Q(revision_kind__isnull=True),
            supersedes__isnull=True,
            claim__isnull=False,
            adjudication_decision__isnull=False,
            organization__isnull=False,
        )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    # ---------------------------------
    # Authoritative provenance
    # ---------------------------------

    claim = models.ForeignKey(
        Claim,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="official_fact_checks",
    )

    adjudication_decision = models.ForeignKey(
        AdjudicationDecision,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="official_fact_checks",
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="official_fact_checks",
    )

    # ---------------------------------
    # Fact-check content
    # ---------------------------------

    canonical_claim = models.TextField(
        help_text=(
            "The authoritative canonical claim " "from the adjudication decision."
        )
    )

    verdict = models.CharField(
        max_length=20,
        choices=AdjudicationDecision.Verdict.choices,
    )

    headline = models.CharField(
        max_length=300,
        blank=True,
    )

    summary = models.TextField(
        help_text=("Concise public-facing summary of " "the fact-check.")
    )

    article_body = models.TextField(
        blank=True,
        help_text=("Full public-facing fact-check " "analysis."),
    )
    article_body_rich = models.JSONField(
        blank=True,
        null=True,
        help_text=("Versioned rich-text document for the public-facing analysis."),
    )

    # Temporary compatibility cache.
    #
    # OfficialFactCheckSource becomes the
    # normalized source of truth.
    sources = models.JSONField(
        default=list,
        blank=True,
    )

    # ---------------------------------
    # Search / knowledge reuse
    # ---------------------------------

    embedding = VectorField(
        dimensions=384,
        null=True,
        blank=True,
        help_text=("Sentence-transformer embedding " "for semantic search."),
    )

    search_vector = SearchVectorField(
        null=True,
        blank=True,
        help_text=("PostgreSQL full-text search vector."),
    )

    # ---------------------------------
    # Publication lifecycle
    # ---------------------------------

    publication_status = models.CharField(
        max_length=20,
        choices=PublicationStatus.choices,
        default=PublicationStatus.DRAFT,
        db_index=True,
    )

    version = models.PositiveIntegerField(
        default=1,
    )

    edit_generation = models.PositiveIntegerField(
        default=1,
        help_text=(
            "Optimistic concurrency generation for mutable unpublished article work."
        ),
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    drafted_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafted_fact_checks",
    )

    submitted_for_review_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    reviewed_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_fact_checks",
    )

    reviewed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    published_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="published_fact_checks",
    )

    published_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    archived_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # ---------------------------------
    # Explicit revision provenance
    # ---------------------------------

    supersedes = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="successors",
    )

    revision_kind = models.CharField(
        max_length=24,
        choices=RevisionKind.choices,
        null=True,
        blank=True,
    )

    revision_reason = models.TextField(
        max_length=2000,
        null=True,
        blank=True,
    )

    revision_requested_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="requested_fact_check_revisions",
    )

    revision_requested_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # ---------------------------------
    # Legacy compatibility
    # ---------------------------------

    source_thread = models.ForeignKey(
        "Thread",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text=(
            "Legacy link to the community " "thread that produced this fact-check."
        ),
    )

    class Meta:
        ordering = [
            "-published_at",
            "-created_at",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "claim",
                    "version",
                ],
                condition=Q(claim__isnull=False),
                name=("uniq_fact_check_" "claim_version"),
            ),
            models.UniqueConstraint(
                fields=["claim"],
                condition=Q(
                    publication_status=("PUBLISHED"),
                    claim__isnull=False,
                ),
                name=("uniq_published_" "fact_check_claim"),
            ),
            models.UniqueConstraint(
                fields=["supersedes"],
                condition=Q(supersedes__isnull=False)
                & (
                    Q(
                        publication_status__in=(
                            "DRAFT",
                            "IN_REVIEW",
                            "PUBLISHED",
                        )
                    )
                    | Q(published_at__isnull=False)
                ),
                name="uniq_reserved_fact_check_successor",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        revision_kind__isnull=True,
                        supersedes__isnull=True,
                        revision_reason__isnull=True,
                        revision_requested_by__isnull=True,
                        revision_requested_at__isnull=True,
                    )
                    | Q(
                        revision_kind="INITIAL",
                        supersedes__isnull=True,
                        revision_reason__isnull=True,
                        revision_requested_by__isnull=True,
                        revision_requested_at__isnull=True,
                    )
                    | Q(
                        revision_kind__in=(
                            "EDITORIAL_REVISION",
                            "FACTUAL_CORRECTION",
                        ),
                        supersedes__isnull=False,
                        revision_reason__isnull=False,
                        revision_requested_at__isnull=False,
                    )
                ),
                name="fact_check_revision_metadata_shape",
            ),
        ]

        indexes = _official_fact_check_indexes()

    SEALED_CONTENT_FIELDS = (
        "claim_id",
        "adjudication_decision_id",
        "organization_id",
        "canonical_claim",
        "verdict",
        "headline",
        "summary",
        "article_body",
        "article_body_rich",
        "sources",
        "version",
        "edit_generation",
        "created_at",
        "drafted_by_id",
        "submitted_for_review_at",
        "reviewed_by_id",
        "reviewed_at",
        "published_by_id",
        "published_at",
        "source_thread_id",
        "supersedes_id",
        "revision_kind",
        "revision_reason",
        "revision_requested_by_id",
        "revision_requested_at",
    )

    REVISION_METADATA_FIELDS = (
        "supersedes_id",
        "revision_kind",
        "revision_reason",
        "revision_requested_by_id",
        "revision_requested_at",
    )

    def _validate_revision_metadata_update(self):
        if self._state.adding or not self.pk:
            return
        stored = (
            OfficialFactCheck.objects.filter(pk=self.pk)
            .values(*self.REVISION_METADATA_FIELDS)
            .first()
        )
        if stored is None:
            return
        if any(
            getattr(self, field) != stored[field]
            for field in self.REVISION_METADATA_FIELDS
        ):
            raise ValidationError(
                "Fact-check revision provenance cannot be modified after creation."
            )

    def _validate_sealed_update(self):
        if self._state.adding or not self.pk:
            return
        if not OfficialFactCheckPublicationSnapshot.objects.filter(
            fact_check_id=self.pk
        ).exists():
            return

        stored = (
            OfficialFactCheck.objects.filter(pk=self.pk)
            .values(
                *self.SEALED_CONTENT_FIELDS,
                "publication_status",
            )
            .first()
        )
        if stored is None:
            return
        for field in self.SEALED_CONTENT_FIELDS:
            if getattr(self, field) != stored[field]:
                raise ValidationError(
                    "Sealed fact-check publication content cannot be modified."
                )
        if self.publication_status != stored["publication_status"] and not (
            stored["publication_status"] == self.PublicationStatus.PUBLISHED
            and self.publication_status == self.PublicationStatus.ARCHIVED
        ):
            raise ValidationError(
                "A sealed fact-check only permits the archival lifecycle transition."
            )

    def clean(self):
        super().clean()

        revision_errors = {}
        reason = self.revision_reason
        normalized_reason = reason.strip() if isinstance(reason, str) else reason

        if self.revision_kind is None:
            if any(
                value is not None
                for value in (
                    self.supersedes_id,
                    self.revision_reason,
                    self.revision_requested_by_id,
                    self.revision_requested_at,
                )
            ):
                revision_errors["revision_kind"] = (
                    "Historical unknown revision metadata must remain empty."
                )
        elif self.revision_kind == self.RevisionKind.INITIAL:
            if self.supersedes_id is not None:
                revision_errors["supersedes"] = (
                    "An initial fact-check cannot supersede another fact-check."
                )
            if reason is not None:
                revision_errors["revision_reason"] = (
                    "An initial fact-check cannot have a revision reason."
                )
            if (
                self.revision_requested_by_id is not None
                or self.revision_requested_at is not None
            ):
                revision_errors["revision_requested_by"] = (
                    "An initial fact-check cannot have revision-request metadata."
                )
        elif self.revision_kind in {
            self.RevisionKind.EDITORIAL_REVISION,
            self.RevisionKind.FACTUAL_CORRECTION,
        }:
            if self.supersedes_id is None:
                revision_errors["supersedes"] = (
                    "A revision must identify the fact-check it supersedes."
                )
            if not isinstance(reason, str) or not normalized_reason:
                revision_errors["revision_reason"] = (
                    "A nonblank revision reason is required."
                )
            elif len(normalized_reason) > 2000:
                revision_errors["revision_reason"] = (
                    "Revision reason must be 2000 characters or fewer."
                )
            if (
                self._state.adding
                and self.revision_requested_by_id is None
                and self.revision_kind == self.RevisionKind.EDITORIAL_REVISION
            ):
                revision_errors["revision_requested_by"] = (
                    "An editorial revision must record its initiating actor."
                )
            if self.revision_requested_at is None:
                revision_errors["revision_requested_at"] = (
                    "A revision must record when it was requested."
                )

        if self.supersedes_id is not None:
            try:
                predecessor = self.supersedes
            except OfficialFactCheck.DoesNotExist:
                revision_errors["supersedes"] = (
                    "The revision predecessor does not exist."
                )
            else:
                if self.pk is not None and predecessor.pk == self.pk:
                    revision_errors["supersedes"] = (
                        "A fact-check cannot supersede itself."
                    )
                if self.claim_id != predecessor.claim_id:
                    revision_errors["supersedes"] = (
                        "A predecessor must belong to the same claim."
                    )
                if (
                    isinstance(self.version, bool)
                    or not isinstance(self.version, int)
                    or self.version <= predecessor.version
                ):
                    revision_errors["supersedes"] = (
                        "A successor must have a higher claim-wide version."
                    )
                if self.revision_kind == self.RevisionKind.EDITORIAL_REVISION:
                    if self.adjudication_decision_id != (
                        predecessor.adjudication_decision_id
                    ):
                        revision_errors["adjudication_decision"] = (
                            "An editorial revision must retain its predecessor's "
                            "adjudication decision."
                        )
                    if self.organization_id != predecessor.organization_id:
                        revision_errors["organization"] = (
                            "An editorial revision must retain its predecessor's "
                            "organization."
                        )

        if revision_errors:
            raise ValidationError(revision_errors)

        if self.adjudication_decision_id:
            decision = self.adjudication_decision

            if self.claim_id and decision.claim_id != self.claim_id:
                raise ValidationError(
                    {
                        "adjudication_decision": "The adjudication "
                        "decision belongs to "
                        "a different claim."
                    }
                )

            if self.organization_id != decision.organization_id:
                raise ValidationError(
                    {
                        "organization": "The publication "
                        "organization must "
                        "match the "
                        "adjudication "
                        "decision."
                    }
                )

            if self.verdict != decision.verdict:
                raise ValidationError(
                    {
                        "verdict": "The publication "
                        "verdict must match "
                        "the adjudication "
                        "decision."
                    }
                )

        if (
            self.source_thread_id
            and self.claim_id
            and self.source_thread.claim_id != self.claim_id
        ):
            raise ValidationError(
                {
                    "source_thread": "The source thread "
                    "belongs to a different "
                    "claim."
                }
            )

    def save(self, *args, **kwargs):
        self._validate_revision_metadata_update()
        self._validate_sealed_update()
        super().save(*args, **kwargs)

        database_alias = self._state.db or kwargs.get("using") or "default"
        if (
            self.canonical_claim
            and connections[database_alias].vendor == "postgresql"
        ):
            OfficialFactCheck.objects.using(database_alias).filter(
                pk=self.pk
            ).update(
                search_vector=(
                    SearchVector(
                        "canonical_claim",
                        weight="A",
                    )
                    + SearchVector(
                        "headline",
                        weight="A",
                    )
                    + SearchVector(
                        "summary",
                        weight="B",
                    )
                    + SearchVector(
                        "article_body",
                        weight="C",
                    )
                )
            )

    def __str__(self):
        return f"[{self.verdict}] " f"{self.canonical_claim[:50]}..."


class OfficialFactCheckSource(models.Model):
    class SourceType(models.TextChoices):
        VERIFIED_EVIDENCE = (
            "VERIFIED_EVIDENCE",
            "Verified Community Evidence",
        )

        MODERATOR_ADDED = (
            "MODERATOR_ADDED",
            "Moderator Added",
        )

        LEGACY_IMPORT = (
            "LEGACY_IMPORT",
            "Legacy Import",
        )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    fact_check = models.ForeignKey(
        OfficialFactCheck,
        on_delete=models.CASCADE,
        related_name="source_items",
    )

    url = models.URLField(
        max_length=2000,
    )

    title = models.TextField(
        blank=True,
        null=True,
    )

    evidence_submission = models.ForeignKey(
        EvidenceSubmission,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name=("official_fact_check_sources"),
    )

    added_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name=("added_fact_check_sources"),
    )

    source_type = models.CharField(
        max_length=30,
        choices=SourceType.choices,
        default=SourceType.MODERATOR_ADDED,
    )

    is_editorially_selected = models.BooleanField(
        null=True,
        blank=True,
        default=None,
        help_text=(
            "Whether an editor explicitly selected this source. Null preserves "
            "unknown provenance for records created before this field existed."
        ),
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["created_at"]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "fact_check",
                    "url",
                ],
                name=("unique_fact_check_" "source_url"),
            ),
        ]

        indexes = [
            models.Index(
                fields=[
                    "fact_check",
                    "source_type",
                ],
                name=("factcheck_source_" "type_idx"),
            ),
        ]

    SEALED_CONTENT_FIELDS = (
        "fact_check_id",
        "url",
        "title",
        "evidence_submission_id",
        "added_by_id",
        "source_type",
        "is_editorially_selected",
        "created_at",
    )

    def _fact_check_is_sealed(self, fact_check_id=None):
        fact_check_id = self.fact_check_id if fact_check_id is None else fact_check_id
        return bool(
            fact_check_id
            and OfficialFactCheckPublicationSnapshot.objects.filter(
                fact_check_id=fact_check_id
            ).exists()
        )

    def _validate_sealed_write(self):
        stored = (
            OfficialFactCheckSource.objects.filter(pk=self.pk)
            .values(*self.SEALED_CONTENT_FIELDS)
            .first()
            if self.pk is not None
            else None
        )

        previous_sealed = bool(
            stored and self._fact_check_is_sealed(stored["fact_check_id"])
        )
        target_sealed = self._fact_check_is_sealed()

        if not previous_sealed and not target_sealed:
            return

        if stored is None:
            raise ValidationError(
                "Sources cannot be added to a sealed fact-check publication."
            )

        if any(
            getattr(self, field) != stored[field]
            for field in self.SEALED_CONTENT_FIELDS
        ):
            raise ValidationError(
                "Sealed fact-check publication sources cannot be modified."
            )

    def delete(self, *args, **kwargs):
        stored_fact_check_id = (
            OfficialFactCheckSource.objects.filter(pk=self.pk)
            .values_list("fact_check_id", flat=True)
            .first()
        )

        if stored_fact_check_id and self._fact_check_is_sealed(stored_fact_check_id):
            raise ValidationError(
                "Sealed fact-check publication sources cannot be deleted."
            )

        return super().delete(*args, **kwargs)

    def clean(self):
        super().clean()

        if (
            self.evidence_submission_id
            and self.fact_check.claim_id
            and (self.evidence_submission.thread.claim_id != self.fact_check.claim_id)
        ):
            raise ValidationError(
                {
                    "evidence_submission": "The evidence source "
                    "belongs to a different "
                    "claim."
                }
            )

    def save(self, *args, **kwargs):
        self._validate_sealed_write()
        return super().save(*args, **kwargs)

    def __str__(self):
        return self.url


class OfficialFactCheckSourceEvidenceLink(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    source = models.ForeignKey(
        OfficialFactCheckSource,
        on_delete=models.CASCADE,
        related_name="evidence_links",
        editable=False,
    )
    snapshot = models.ForeignKey(
        AdjudicationDecisionEvidenceSnapshot,
        on_delete=models.PROTECT,
        related_name="source_links",
        editable=False,
    )
    captured_evidence_id = models.UUIDField(
        editable=False,
    )

    class Meta:
        ordering = ["source_id", "captured_evidence_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "captured_evidence_id"],
                name="unique_source_captured_evidence",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}

        source_fact_check = self.source.fact_check
        snapshot = self.snapshot
        if OfficialFactCheckPublicationSnapshot.objects.filter(
            fact_check_id=source_fact_check.id
        ).exists():
            errors["source"] = (
                "Evidence lineage cannot be added to a sealed publication."
            )
        if source_fact_check.adjudication_decision_id != snapshot.decision_id:
            errors["snapshot"] = (
                "Source and snapshot must belong to the same adjudication decision."
            )
        if str(source_fact_check.claim_id) != str(snapshot.claim_id):
            errors["snapshot"] = (
                "Snapshot claim identity must match the fact-check claim."
            )
        record = None
        try:
            evidence_records = validate_evidence_snapshot(
                schema_version=snapshot.schema_version,
                evidence_records=snapshot.evidence_records,
            )
        except EvidenceSnapshotSchemaError as error:
            errors["snapshot"] = str(error)
        else:
            record = next(
                (
                    item
                    for item in evidence_records
                    if item["id"] == str(self.captured_evidence_id)
                ),
                None,
            )
        if record is None:
            errors["captured_evidence_id"] = (
                "The captured evidence record is not present in the snapshot."
            )
        else:
            if record.get("evidence_status") != (
                EvidenceSubmission.EvidenceStatus.VERIFIED
            ):
                errors["captured_evidence_id"] = (
                    "Only captured VERIFIED evidence may be linked as a source."
                )
            captured_url = record.get("evidence_url")
            captured_url = captured_url.strip() if isinstance(captured_url, str) else ""
            source_url = (self.source.url or "").strip()
            validator = URLValidator(schemes=["http", "https"])
            try:
                if len(captured_url) > 2000:
                    raise ValidationError("The captured URL is too long.")
                validator(captured_url)
            except ValidationError:
                captured_url = ""
            if not captured_url or captured_url != source_url:
                errors["captured_evidence_id"] = (
                    "The captured evidence URL must match the source URL."
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Evidence source lineage links are immutable and cannot be modified."
            )
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Evidence source lineage links cannot be deleted directly."
        )

    def __str__(self):
        return f"{self.source_id}: evidence {self.captured_evidence_id}"


def _publication_snapshot_timestamp(value):
    return value.isoformat() if value is not None else None


def _publication_snapshot_user(user):
    if user is None:
        return None
    return {
        "id": str(user.pk),
        "username": user.username,
    }


class OfficialFactCheckPublicationSnapshot(models.Model):
    CURRENT_SCHEMA_VERSION = PUBLICATION_SNAPSHOT_SCHEMA_VERSION
    FIRST_PUBLICATION_SCHEMA_VERSION = PUBLICATION_SNAPSHOT_INITIAL_VERSION
    EDITORIAL_REVISION_SCHEMA_VERSION = PUBLICATION_SNAPSHOT_REVISION_VERSION
    FACTUAL_CORRECTION_SCHEMA_VERSION = PUBLICATION_SNAPSHOT_CORRECTION_VERSION
    RICH_FIRST_PUBLICATION_SCHEMA_VERSION = PUBLICATION_SNAPSHOT_RICH_INITIAL_VERSION
    RICH_EDITORIAL_REVISION_SCHEMA_VERSION = PUBLICATION_SNAPSHOT_RICH_REVISION_VERSION
    RICH_FACTUAL_CORRECTION_SCHEMA_VERSION = PUBLICATION_SNAPSHOT_RICH_CORRECTION_VERSION

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    fact_check = models.OneToOneField(
        OfficialFactCheck,
        on_delete=models.PROTECT,
        related_name="publication_snapshot",
    )
    decision_snapshot = models.ForeignKey(
        AdjudicationDecisionEvidenceSnapshot,
        on_delete=models.PROTECT,
        related_name="publication_snapshots",
    )
    schema_version = models.PositiveSmallIntegerField(
        default=FIRST_PUBLICATION_SCHEMA_VERSION,
        editable=False,
    )
    captured_at = models.DateTimeField(
        editable=False,
    )
    payload = models.JSONField(
        default=dict,
        editable=False,
    )

    class Meta:
        ordering = ["-captured_at", "id"]

    @classmethod
    def build_payload(
        cls,
        *,
        fact_check,
        decision_snapshot,
        schema_version=PUBLICATION_SNAPSHOT_INITIAL_VERSION,
        predecessor_snapshot=None,
        correction_request=None,
        prepared_proposal=None,
    ):
        if schema_version in {
            cls.FIRST_PUBLICATION_SCHEMA_VERSION,
            cls.RICH_FIRST_PUBLICATION_SCHEMA_VERSION,
        }:
            if (
                fact_check.supersedes_id is not None
                or fact_check.revision_kind
                in {
                    OfficialFactCheck.RevisionKind.EDITORIAL_REVISION,
                    OfficialFactCheck.RevisionKind.FACTUAL_CORRECTION,
                }
            ):
                raise ValidationError(
                    "Only an initial publication may use snapshot schema v1."
                )
        elif schema_version in {
            cls.EDITORIAL_REVISION_SCHEMA_VERSION,
            cls.RICH_EDITORIAL_REVISION_SCHEMA_VERSION,
        }:
            if (
                fact_check.revision_kind
                != OfficialFactCheck.RevisionKind.EDITORIAL_REVISION
            ):
                raise ValidationError(
                    "Snapshot schema v2 requires an editorial revision."
                )
        elif schema_version in {
            cls.FACTUAL_CORRECTION_SCHEMA_VERSION,
            cls.RICH_FACTUAL_CORRECTION_SCHEMA_VERSION,
        }:
            if (
                fact_check.revision_kind
                != OfficialFactCheck.RevisionKind.FACTUAL_CORRECTION
            ):
                raise ValidationError(
                    "Snapshot schema v3 requires a factual correction."
                )
        if (
            fact_check.adjudication_decision_id != decision_snapshot.decision_id
            or str(fact_check.claim_id) != str(decision_snapshot.claim_id)
            or fact_check.organization_id is None
            or fact_check.published_at is None
        ):
            raise ValidationError(
                "The publication and decision evidence snapshot identities differ."
            )
        try:
            evidence_records = validate_evidence_snapshot(
                schema_version=decision_snapshot.schema_version,
                evidence_records=decision_snapshot.evidence_records,
            )
        except EvidenceSnapshotSchemaError as error:
            raise ValidationError(
                "The decision evidence snapshot is malformed."
            ) from error
        evidence_by_id = {record["id"]: record for record in evidence_records}

        source_queryset = (
            OfficialFactCheckSource.objects.filter(fact_check=fact_check)
            .select_related("added_by")
            .prefetch_related(
                Prefetch(
                    "evidence_links",
                    queryset=OfficialFactCheckSourceEvidenceLink.objects.order_by(
                        "captured_evidence_id",
                        "id",
                    ),
                )
            )
            .order_by("created_at", "id")
        )
        sources = []
        validator = URLValidator(schemes=["http", "https"])
        for source in source_queryset:
            lineage = []
            for link in source.evidence_links.all():
                record = evidence_by_id.get(str(link.captured_evidence_id))
                captured_url = record.get("evidence_url") if record else None
                captured_url = (
                    captured_url.strip() if isinstance(captured_url, str) else ""
                )
                try:
                    if len(captured_url) > 2000:
                        raise ValidationError("The captured URL is too long.")
                    validator(captured_url)
                except ValidationError:
                    captured_url = ""
                if (
                    link.snapshot_id != decision_snapshot.id
                    or record is None
                    or record["evidence_status"]
                    != EvidenceSubmission.EvidenceStatus.VERIFIED
                    or not captured_url
                    or captured_url != source.url
                ):
                    raise ValidationError(
                        "Publication source lineage is malformed or inconsistent."
                    )
                lineage.append(
                    {
                        "id": str(link.id),
                        "decision_evidence_snapshot_id": str(link.snapshot_id),
                        "captured_evidence_id": str(link.captured_evidence_id),
                    }
                )
            sources.append(
                {
                    "id": str(source.id),
                    "url": source.url,
                    "title": source.title,
                    "source_type": source.source_type,
                    "is_editorially_selected": source.is_editorially_selected,
                    "added_by": _publication_snapshot_user(source.added_by),
                    "created_at": _publication_snapshot_timestamp(source.created_at),
                    "legacy_evidence_submission_id": (
                        str(source.evidence_submission_id)
                        if source.evidence_submission_id is not None
                        else None
                    ),
                    "lineage": lineage,
                }
            )

        organization = fact_check.organization
        payload = {
            "claim_id": str(fact_check.claim_id),
            "fact_check_id": str(fact_check.id),
            "decision_id": str(fact_check.adjudication_decision_id),
            "decision_evidence_snapshot_id": str(decision_snapshot.id),
            "organization": {
                "id": str(organization.id),
                "name": organization.name,
                "slug": organization.slug,
            },
            "article_version": fact_check.version,
            "published_at": _publication_snapshot_timestamp(fact_check.published_at),
            "canonical_claim": fact_check.canonical_claim,
            "verdict": fact_check.verdict,
            "headline": fact_check.headline,
            "summary": fact_check.summary,
            "article_body": fact_check.article_body,
            "drafted_by": _publication_snapshot_user(fact_check.drafted_by),
            "drafted_at": _publication_snapshot_timestamp(fact_check.created_at),
            "submitted_for_review_at": _publication_snapshot_timestamp(
                fact_check.submitted_for_review_at
            ),
            "reviewed_by": _publication_snapshot_user(fact_check.reviewed_by),
            "reviewed_at": _publication_snapshot_timestamp(fact_check.reviewed_at),
            "published_by": _publication_snapshot_user(fact_check.published_by),
            "sources": sources,
        }
        if schema_version in {
            cls.RICH_FIRST_PUBLICATION_SCHEMA_VERSION,
            cls.RICH_EDITORIAL_REVISION_SCHEMA_VERSION,
            cls.RICH_FACTUAL_CORRECTION_SCHEMA_VERSION,
        }:
            payload["article_body_rich"] = fact_check.article_body_rich

        if schema_version in {
            cls.EDITORIAL_REVISION_SCHEMA_VERSION,
            cls.RICH_EDITORIAL_REVISION_SCHEMA_VERSION,
        }:
            predecessor = fact_check.supersedes
            if (
                fact_check.revision_kind
                != OfficialFactCheck.RevisionKind.EDITORIAL_REVISION
                or predecessor is None
                or fact_check.revision_requested_by is None
                or fact_check.revision_requested_at is None
                or not isinstance(fact_check.revision_reason, str)
                or not fact_check.revision_reason.strip()
                or fact_check.revision_reason != fact_check.revision_reason.strip()
            ):
                raise ValidationError(
                    "The editorial revision provenance is incomplete."
                )
            if predecessor_snapshot is None:
                predecessor_snapshot = (
                    OfficialFactCheckPublicationSnapshot.objects.filter(
                        fact_check=predecessor
                    ).first()
                )
            if (
                predecessor_snapshot is None
                or predecessor_snapshot.fact_check_id != predecessor.id
                or predecessor_snapshot.decision_snapshot_id != decision_snapshot.id
            ):
                raise ValidationError(
                    "The editorial revision predecessor seal is inconsistent."
                )
            try:
                predecessor_payload = validate_publication_snapshot(
                    schema_version=predecessor_snapshot.schema_version,
                    payload=predecessor_snapshot.payload,
                )
            except PublicationSnapshotSchemaError as error:
                raise ValidationError(
                    "The editorial revision predecessor seal is malformed."
                ) from error
            if (
                predecessor_payload["fact_check_id"] != str(predecessor.id)
                or predecessor_payload["claim_id"] != str(fact_check.claim_id)
                or predecessor_payload["decision_id"]
                != str(fact_check.adjudication_decision_id)
                or predecessor_payload["decision_evidence_snapshot_id"]
                != str(decision_snapshot.id)
                or predecessor_payload["organization"]["id"]
                != str(fact_check.organization_id)
                or predecessor_payload["article_version"] != predecessor.version
                or predecessor_payload["published_at"]
                != predecessor_snapshot.captured_at.isoformat()
            ):
                raise ValidationError(
                    "The editorial revision predecessor seal identities differ."
                )
            payload["revision"] = {
                "revision_kind": fact_check.revision_kind,
                "supersedes_fact_check_id": str(predecessor.id),
                "supersedes_publication_snapshot_id": str(
                    predecessor_snapshot.id
                ),
                "predecessor_article_version": predecessor.version,
                "predecessor_published_at": predecessor_payload["published_at"],
                "revision_reason": fact_check.revision_reason,
                "revision_requested_by": _publication_snapshot_user(
                    fact_check.revision_requested_by
                ),
                "revision_requested_at": _publication_snapshot_timestamp(
                    fact_check.revision_requested_at
                ),
            }
        elif schema_version in {
            cls.FACTUAL_CORRECTION_SCHEMA_VERSION,
            cls.RICH_FACTUAL_CORRECTION_SCHEMA_VERSION,
        }:
            predecessor = fact_check.supersedes
            new_decision = fact_check.adjudication_decision
            if (
                predecessor is None
                or not isinstance(predecessor_snapshot, cls)
                or not isinstance(correction_request, FactualCorrectionRequest)
                or not isinstance(prepared_proposal, FactualCorrectionProposal)
                or predecessor_snapshot._state.adding
                or correction_request._state.adding
                or prepared_proposal._state.adding
                or fact_check.revision_requested_at is None
                or not isinstance(fact_check.revision_reason, str)
                or not fact_check.revision_reason.strip()
                or fact_check.revision_reason != fact_check.revision_reason.strip()
            ):
                raise ValidationError(
                    "The factual correction provenance is incomplete."
                )
            predecessor_decision = predecessor.adjudication_decision
            predecessor_decision_snapshot = predecessor_snapshot.decision_snapshot
            try:
                validate_evidence_snapshot(
                    schema_version=predecessor_decision_snapshot.schema_version,
                    evidence_records=predecessor_decision_snapshot.evidence_records,
                )
            except EvidenceSnapshotSchemaError as error:
                raise ValidationError(
                    "The factual correction predecessor evidence seal is malformed."
                ) from error
            if (
                predecessor_snapshot.fact_check_id != predecessor.id
                or predecessor_decision_snapshot.decision_id
                != predecessor_decision.id
                or str(predecessor_decision_snapshot.claim_id)
                != str(predecessor.claim_id)
                or new_decision.supersedes_id != predecessor_decision.id
                or new_decision.revision_number
                != predecessor_decision.revision_number + 1
                or new_decision.claim_id != predecessor_decision.claim_id
                or new_decision.organization_id
                != predecessor_decision.organization_id
                or not new_decision.is_current
                or predecessor_decision.is_current
                or fact_check.claim_id != predecessor.claim_id
                or fact_check.organization_id != predecessor.organization_id
                or fact_check.canonical_claim != new_decision.canonical_claim
                or fact_check.verdict != new_decision.verdict
                or fact_check.version <= predecessor.version
                or fact_check.publication_status
                != OfficialFactCheck.PublicationStatus.PUBLISHED
                or predecessor.publication_status
                not in {
                    OfficialFactCheck.PublicationStatus.PUBLISHED,
                    OfficialFactCheck.PublicationStatus.ARCHIVED,
                }
                or predecessor.published_at != predecessor_snapshot.captured_at
            ):
                raise ValidationError(
                    "The factual correction decision transition is inconsistent."
                )
            try:
                predecessor_payload = validate_publication_snapshot(
                    schema_version=predecessor_snapshot.schema_version,
                    payload=predecessor_snapshot.payload,
                )
            except PublicationSnapshotSchemaError as error:
                raise ValidationError(
                    "The factual correction predecessor seal is malformed."
                ) from error
            if (
                predecessor_payload["claim_id"] != str(predecessor.claim_id)
                or predecessor_payload["fact_check_id"] != str(predecessor.id)
                or predecessor_payload["decision_id"]
                != str(predecessor_decision.id)
                or predecessor_payload["decision_evidence_snapshot_id"]
                != str(predecessor_decision_snapshot.id)
                or predecessor_payload["organization"]["id"]
                != str(predecessor.organization_id)
                or predecessor_payload["article_version"] != predecessor.version
                or predecessor_payload["published_at"]
                != predecessor_snapshot.captured_at.isoformat()
            ):
                raise ValidationError(
                    "The factual correction predecessor seal identities differ."
                )

            if (
                correction_request.id != prepared_proposal.correction_request_id
                or correction_request.status
                != FactualCorrectionRequest.Status.ACTIVE
                or correction_request.claim_id != fact_check.claim_id
                or correction_request.organization_id != fact_check.organization_id
                or correction_request.predecessor_decision_id
                != predecessor_decision.id
                or correction_request.predecessor_fact_check_id != predecessor.id
                or correction_request.predecessor_publication_snapshot_id
                != predecessor_snapshot.id
                or correction_request.moderation_case.claim_id
                != fact_check.claim_id
                or correction_request.moderation_case.organization_id
                != fact_check.organization_id
                or correction_request.moderation_case.case_type
                != ModerationCase.CaseType.ADJUDICATION
                or correction_request.moderation_case.status
                not in {
                    ModerationCase.Status.OPEN,
                    ModerationCase.Status.IN_REVIEW,
                    ModerationCase.Status.ESCALATED,
                    ModerationCase.Status.REOPENED,
                }
                or new_decision.moderation_case_id
                != correction_request.moderation_case_id
                or new_decision.decision_source
                != AdjudicationDecision.DecisionSource.HUMAN_REVIEW
                or new_decision.verification_run_id
                != prepared_proposal.verification_run_id
                or prepared_proposal.status
                != FactualCorrectionProposal.Status.PREPARED
                or prepared_proposal.prepared_payload_schema_version
                not in {
                    FACTUAL_CORRECTION_PROPOSAL_LEGACY_SCHEMA_VERSION,
                    FACTUAL_CORRECTION_PROPOSAL_RICH_SCHEMA_VERSION,
                }
                or prepared_proposal.prepared_payload is None
                or prepared_proposal.prepared_at is None
            ):
                raise ValidationError(
                    "The factual correction request or prepared proposal is "
                    "inconsistent."
                )
            try:
                proposal_payload = validate_factual_correction_proposal(
                    schema_version=prepared_proposal.prepared_payload_schema_version,
                    payload=prepared_proposal.prepared_payload,
                )
            except FactualCorrectionProposalSchemaError as error:
                raise ValidationError(
                    "The prepared factual correction proposal is malformed."
                ) from error

            expected_proposal_predecessor = {
                "decision_id": str(predecessor_decision.id),
                "decision_revision": predecessor_decision.revision_number,
                "fact_check_id": str(predecessor.id),
                "fact_check_version": predecessor.version,
                "publication_snapshot_id": str(predecessor_snapshot.id),
                "publication_snapshot_schema_version": (
                    predecessor_snapshot.schema_version
                ),
                "published_at": predecessor_snapshot.captured_at.isoformat(),
            }
            proposed_evidence_records = [
                item["record"]
                for item in proposal_payload["evidence_basis"]["items"]
            ]
            if (
                proposal_payload["proposal_id"] != str(prepared_proposal.id)
                or proposal_payload["proposal_version"] != prepared_proposal.version
                or proposal_payload["correction_request_id"]
                != str(correction_request.id)
                or proposal_payload["claim_id"] != str(fact_check.claim_id)
                or proposal_payload["correction_case_id"]
                != str(correction_request.moderation_case_id)
                or proposal_payload["organization"]["id"]
                != str(fact_check.organization_id)
                or proposal_payload["organization"]
                != prepared_proposal.organization_snapshot
                or proposal_payload["predecessor"]
                != expected_proposal_predecessor
                or proposal_payload["decision"]
                != {
                    "verdict": new_decision.verdict,
                    "canonical_claim": new_decision.canonical_claim,
                    "rationale": new_decision.rationale,
                }
                or proposal_payload["decision"]
                != {
                    "verdict": prepared_proposal.verdict,
                    "canonical_claim": prepared_proposal.canonical_claim,
                    "rationale": prepared_proposal.rationale,
                }
                or proposal_payload["article"]
                != {
                    "headline": fact_check.headline,
                    "summary": fact_check.summary,
                    "article_body": fact_check.article_body,
                    **(
                        {"article_body_rich": fact_check.article_body_rich}
                        if fact_check.article_body_rich is not None
                        else {}
                    ),
                }
                or proposal_payload["article"]
                != {
                    "headline": prepared_proposal.headline,
                    "summary": prepared_proposal.summary,
                    "article_body": prepared_proposal.article_body,
                    **(
                        {
                            "article_body_rich": (
                                prepared_proposal.article_body_rich
                            )
                        }
                        if prepared_proposal.article_body_rich is not None
                        else {}
                    ),
                }
                or [source["url"] for source in proposal_payload["sources"]]
                != prepared_proposal.source_urls
                or proposal_payload["approval"]["actor"]
                != prepared_proposal.prepared_by_snapshot
                or (
                    new_decision.decided_by_id is not None
                    and proposal_payload["approval"]["actor"]["id"]
                    != str(new_decision.decided_by_id)
                )
                or proposal_payload["approval"]["prepared_at"]
                != prepared_proposal.prepared_at.isoformat()
                or proposal_payload["evidence_basis"]["schema_version"]
                != decision_snapshot.schema_version
                or proposed_evidence_records != evidence_records
                or (
                    proposal_payload["verification_run"] is None
                    and new_decision.verification_run_id is not None
                )
                or (
                    proposal_payload["verification_run"] is not None
                    and proposal_payload["verification_run"]["id"]
                    != str(new_decision.verification_run_id)
                )
            ):
                raise ValidationError(
                    "The prepared proposal does not match the factual correction."
                )

            # The proposal approval snapshot is the accountable source-selection
            # approval. Existing source.added_by identities remain as recorded;
            # they are never backfilled or presented as source discovery.
            payload_sources_by_url = {source["url"]: source for source in sources}
            proposal_sources_by_url = {
                source["url"]: source for source in proposal_payload["sources"]
            }
            if set(payload_sources_by_url) != set(proposal_sources_by_url):
                raise ValidationError(
                    "The corrected publication sources do not match the prepared "
                    "proposal."
                )
            for source_url, proposal_source in proposal_sources_by_url.items():
                publication_source = payload_sources_by_url[source_url]
                captured_ids = {
                    link["captured_evidence_id"]
                    for link in publication_source["lineage"]
                }
                prepared_ids = {
                    link["evidence_id"] for link in proposal_source["evidence"]
                }
                if (
                    publication_source["is_editorially_selected"] is not True
                    or captured_ids != prepared_ids
                    or (
                        proposal_source["provenance"] == "EDITORIAL"
                        and publication_source["lineage"]
                    )
                ):
                    raise ValidationError(
                        "The corrected publication source provenance is inconsistent."
                    )

            if (
                fact_check.revision_reason != correction_request.correction_reason
                or fact_check.revision_requested_at != correction_request.requested_at
                or (
                    fact_check.revision_requested_by_id is not None
                    and correction_request.requested_by_snapshot.get("id")
                    != str(fact_check.revision_requested_by_id)
                )
            ):
                raise ValidationError(
                    "The factual correction request attribution is inconsistent."
                )

            payload["correction"] = {
                "revision_kind": fact_check.revision_kind,
                "correction_request_id": str(correction_request.id),
                "prepared_proposal_id": str(prepared_proposal.id),
                "prepared_proposal_version": prepared_proposal.version,
                "prepared_payload_schema_version": (
                    prepared_proposal.prepared_payload_schema_version
                ),
                "predecessor_decision_id": str(predecessor_decision.id),
                "predecessor_decision_revision": (
                    predecessor_decision.revision_number
                ),
                "predecessor_decision_evidence_snapshot_id": str(
                    predecessor_decision_snapshot.id
                ),
                "predecessor_fact_check_id": str(predecessor.id),
                "predecessor_fact_check_version": predecessor.version,
                "predecessor_publication_snapshot_id": str(
                    predecessor_snapshot.id
                ),
                "predecessor_published_at": (
                    predecessor_snapshot.captured_at.isoformat()
                ),
                "new_decision_id": str(new_decision.id),
                "new_decision_revision": new_decision.revision_number,
                "new_decision_evidence_snapshot_id": str(decision_snapshot.id),
                "correction_reason": correction_request.correction_reason,
                "correction_requested_by": correction_request.requested_by_snapshot,
                "correction_requested_at": correction_request.requested_at.isoformat(),
                "approved_by": prepared_proposal.prepared_by_snapshot,
                "approved_at": prepared_proposal.prepared_at.isoformat(),
            }

        try:
            validate_publication_snapshot(
                schema_version=schema_version,
                payload=payload,
            )
        except PublicationSnapshotSchemaError as error:
            raise ValidationError("The publication snapshot is malformed.") from error
        return payload

    def clean(self):
        super().clean()
        try:
            payload = validate_publication_snapshot(
                schema_version=self.schema_version,
                payload=self.payload,
            )
        except PublicationSnapshotSchemaError as error:
            raise ValidationError({"payload": str(error)}) from error

        fact_check = self.fact_check
        allowed_statuses = {OfficialFactCheck.PublicationStatus.PUBLISHED}
        if not self._state.adding:
            allowed_statuses.add(OfficialFactCheck.PublicationStatus.ARCHIVED)
        if fact_check.publication_status not in allowed_statuses:
            raise ValidationError(
                {
                    "fact_check": (
                        "A new seal requires a published fact-check; an existing "
                        "seal may also validate after archival."
                    )
                }
            )
        if fact_check.published_at != self.captured_at:
            raise ValidationError(
                {"captured_at": "The seal must use the publication timestamp."}
            )

        identity_mismatch = (
            payload["fact_check_id"] != str(fact_check.id)
            or payload["claim_id"] != str(fact_check.claim_id)
            or payload["decision_id"] != str(fact_check.adjudication_decision_id)
            or payload["decision_evidence_snapshot_id"]
            != str(self.decision_snapshot_id)
            or (
                fact_check.organization_id is not None
                and payload["organization"]["id"]
                != str(fact_check.organization_id)
            )
            or payload["article_version"] != fact_check.version
            or payload["published_at"] != self.captured_at.isoformat()
            or self.decision_snapshot.decision_id
            != fact_check.adjudication_decision_id
            or str(self.decision_snapshot.claim_id) != str(fact_check.claim_id)
        )
        if identity_mismatch:
            raise ValidationError(
                {"payload": "The sealed payload identities are inconsistent."}
            )

        if self.schema_version in {
            self.EDITORIAL_REVISION_SCHEMA_VERSION,
            self.RICH_EDITORIAL_REVISION_SCHEMA_VERSION,
        }:
            predecessor_snapshot = (
                OfficialFactCheckPublicationSnapshot.objects.filter(
                    fact_check_id=fact_check.supersedes_id
                ).first()
            )
            revision = payload["revision"]
            predecessor_payload = None
            if predecessor_snapshot is not None:
                try:
                    predecessor_payload = validate_publication_snapshot(
                        schema_version=predecessor_snapshot.schema_version,
                        payload=predecessor_snapshot.payload,
                    )
                except PublicationSnapshotSchemaError:
                    predecessor_payload = None
            if (
                fact_check.revision_kind
                != OfficialFactCheck.RevisionKind.EDITORIAL_REVISION
                or predecessor_snapshot is None
                or predecessor_payload is None
                or predecessor_snapshot.decision_snapshot_id
                != self.decision_snapshot_id
                or predecessor_payload["fact_check_id"]
                != str(fact_check.supersedes_id)
                or predecessor_payload["claim_id"] != payload["claim_id"]
                or predecessor_payload["decision_id"] != payload["decision_id"]
                or predecessor_payload["decision_evidence_snapshot_id"]
                != payload["decision_evidence_snapshot_id"]
                or predecessor_payload["organization"]["id"]
                != payload["organization"]["id"]
                or revision["supersedes_fact_check_id"]
                != str(fact_check.supersedes_id)
                or revision["supersedes_publication_snapshot_id"]
                != str(predecessor_snapshot.id)
                or revision["predecessor_article_version"]
                != fact_check.supersedes.version
                or revision["predecessor_published_at"]
                != predecessor_snapshot.captured_at.isoformat()
                or revision["revision_reason"] != fact_check.revision_reason
                or fact_check.revision_requested_at is None
                or revision["revision_requested_at"]
                != fact_check.revision_requested_at.isoformat()
                or (
                    fact_check.revision_requested_by_id is not None
                    and revision["revision_requested_by"]["id"]
                    != str(fact_check.revision_requested_by_id)
                )
            ):
                raise ValidationError(
                    {"payload": "The sealed revision provenance is inconsistent."}
                )

        correction_request = None
        prepared_proposal = None
        predecessor_snapshot = None
        if self.schema_version in {
            self.FACTUAL_CORRECTION_SCHEMA_VERSION,
            self.RICH_FACTUAL_CORRECTION_SCHEMA_VERSION,
        }:
            correction = payload["correction"]
            predecessor_snapshot = (
                OfficialFactCheckPublicationSnapshot.objects.filter(
                    pk=correction["predecessor_publication_snapshot_id"]
                ).first()
            )
            correction_request = FactualCorrectionRequest.objects.filter(
                pk=correction["correction_request_id"]
            ).first()
            prepared_proposal = FactualCorrectionProposal.objects.filter(
                pk=correction["prepared_proposal_id"]
            ).first()
            if (
                predecessor_snapshot is None
                or correction_request is None
                or prepared_proposal is None
            ):
                raise ValidationError(
                    {"payload": "The sealed correction provenance is unavailable."}
                )

        if self._state.adding:
            expected_payload = self.build_payload(
                fact_check=fact_check,
                decision_snapshot=self.decision_snapshot,
                schema_version=self.schema_version,
                predecessor_snapshot=predecessor_snapshot,
                correction_request=correction_request,
                prepared_proposal=prepared_proposal,
            )
            if self.payload != expected_payload:
                raise ValidationError(
                    {"payload": "The sealed payload does not match publication state."}
                )

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Publication snapshots are immutable and cannot be modified."
            )
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Publication snapshots cannot be deleted directly.")

    def __str__(self):
        return f"Publication snapshot for fact-check {self.fact_check_id}"


class FactualCorrectionRequest(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )
    claim = models.ForeignKey(
        Claim,
        on_delete=models.PROTECT,
        related_name="factual_correction_requests",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="factual_correction_requests",
    )
    predecessor_decision = models.ForeignKey(
        AdjudicationDecision,
        on_delete=models.PROTECT,
        related_name="factual_correction_requests",
    )
    predecessor_fact_check = models.ForeignKey(
        OfficialFactCheck,
        on_delete=models.PROTECT,
        related_name="factual_correction_requests",
    )
    predecessor_publication_snapshot = models.ForeignKey(
        OfficialFactCheckPublicationSnapshot,
        on_delete=models.PROTECT,
        related_name="factual_correction_requests",
    )
    moderation_case = models.OneToOneField(
        ModerationCase,
        on_delete=models.PROTECT,
        related_name="factual_correction_request",
    )
    requested_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="factual_correction_requests",
    )
    requested_by_snapshot = models.JSONField(
        editable=False,
    )
    organization_snapshot = models.JSONField(
        editable=False,
    )
    correction_reason = models.TextField(
        max_length=2000,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    requested_at = models.DateTimeField(
        default=timezone.now,
        editable=False,
    )
    updated_at = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["-requested_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["claim"],
                condition=Q(status="ACTIVE"),
                name="uniq_active_factual_correction_request",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "status"],
                name="fact_correction_org_status_idx",
            ),
        ]

    IMMUTABLE_FIELDS = (
        "claim_id",
        "organization_id",
        "predecessor_decision_id",
        "predecessor_fact_check_id",
        "predecessor_publication_snapshot_id",
        "moderation_case_id",
        "requested_by_id",
        "requested_by_snapshot",
        "organization_snapshot",
        "correction_reason",
        "requested_at",
    )

    def _validate_immutable_update(self):
        if self._state.adding or not self.pk:
            return
        stored = (
            FactualCorrectionRequest.objects.filter(pk=self.pk)
            .values(*self.IMMUTABLE_FIELDS, "status")
            .first()
        )
        if stored is None:
            return
        if any(
            getattr(self, field) != stored[field] for field in self.IMMUTABLE_FIELDS
        ):
            raise ValidationError(
                "Factual correction request provenance cannot be modified."
            )
        if self.status != stored["status"] and (
            stored["status"] != self.Status.ACTIVE
            or self.status not in {self.Status.COMPLETED, self.Status.CANCELLED}
        ):
            raise ValidationError(
                "A terminal factual correction request cannot be reused."
            )

    @staticmethod
    def _validate_identity_snapshot(value, *, expected_fields):
        return (
            isinstance(value, dict)
            and set(value) == expected_fields
            and all(isinstance(item, str) for item in value.values())
            and bool(value["id"].strip())
        )

    def clean(self):
        super().clean()
        errors = {}
        reason = self.correction_reason
        if (
            not isinstance(reason, str)
            or not reason.strip()
            or reason != reason.strip()
            or len(reason) > 2000
        ):
            errors["correction_reason"] = (
                "A trimmed correction reason of 2000 characters or fewer is required."
            )

        actor_fields = {"id", "username"}
        organization_fields = {"id", "name", "slug"}
        if not self._validate_identity_snapshot(
            self.requested_by_snapshot,
            expected_fields=actor_fields,
        ):
            errors["requested_by_snapshot"] = (
                "The recorded initiating actor identity is invalid."
            )
        if not self._validate_identity_snapshot(
            self.organization_snapshot,
            expected_fields=organization_fields,
        ):
            errors["organization_snapshot"] = (
                "The recorded organization identity is invalid."
            )

        if self._state.adding and self.requested_by_id is None:
            errors["requested_by"] = "An initiating actor is required."
        if self.requested_by_id is not None and isinstance(
            self.requested_by_snapshot,
            dict,
        ):
            if self.requested_by_snapshot.get("id") != str(self.requested_by_id):
                errors["requested_by_snapshot"] = (
                    "The recorded actor identity does not match the initiator."
                )
            elif self._state.adding and self.requested_by_snapshot.get(
                "username"
            ) != self.requested_by.username:
                errors["requested_by_snapshot"] = (
                    "The recorded actor name does not match the initiator."
                )

        if isinstance(self.organization_snapshot, dict):
            if self.organization_snapshot.get("id") != str(self.organization_id):
                errors["organization_snapshot"] = (
                    "The recorded organization identity does not match the request."
                )
            elif self._state.adding and (
                self.organization_snapshot.get("name") != self.organization.name
                or self.organization_snapshot.get("slug") != self.organization.slug
            ):
                errors["organization_snapshot"] = (
                    "The recorded organization identity does not match the request."
                )

        decision = self.predecessor_decision
        fact_check = self.predecessor_fact_check
        publication_snapshot = self.predecessor_publication_snapshot
        moderation_case = self.moderation_case
        if (
            decision.claim_id != self.claim_id
            or decision.organization_id != self.organization_id
        ):
            errors["predecessor_decision"] = (
                "The predecessor decision does not match the request authority."
            )
        if (
            fact_check.claim_id != self.claim_id
            or fact_check.organization_id != self.organization_id
            or fact_check.adjudication_decision_id != decision.id
        ):
            errors["predecessor_fact_check"] = (
                "The predecessor publication does not match the request authority."
            )
        if (
            publication_snapshot.fact_check_id != fact_check.id
            or publication_snapshot.decision_snapshot.decision_id != decision.id
            or str(publication_snapshot.decision_snapshot.claim_id)
            != str(self.claim_id)
        ):
            errors["predecessor_publication_snapshot"] = (
                "The predecessor seal does not match the requested correction."
            )
        if (
            moderation_case.case_type != ModerationCase.CaseType.ADJUDICATION
            or moderation_case.claim_id != self.claim_id
            or moderation_case.organization_id != self.organization_id
        ):
            errors["moderation_case"] = (
                "The correction case does not match the request authority."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self._validate_immutable_update()
        self.full_clean(
            validate_unique=False,
            validate_constraints=False,
        )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Factual correction requests are durable and cannot be deleted directly."
        )

    def __str__(self):
        return f"Factual correction request {self.id} for claim {self.claim_id}"


class FactualCorrectionProposal(models.Model):
    """Durable non-authoritative replacement proposal for one correction."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PREPARED = "PREPARED", "Prepared"

    CURRENT_SCHEMA_VERSION = FACTUAL_CORRECTION_PROPOSAL_SCHEMA_VERSION

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    correction_request = models.OneToOneField(
        FactualCorrectionRequest,
        on_delete=models.PROTECT,
        related_name="proposal",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    version = models.PositiveIntegerField(default=1)
    verdict = models.CharField(
        max_length=20,
        choices=AdjudicationDecision.Verdict.choices,
    )
    canonical_claim = models.TextField()
    rationale = models.TextField()
    headline = models.CharField(max_length=300)
    summary = models.TextField()
    article_body = models.TextField()
    article_body_rich = models.JSONField(blank=True, null=True)
    source_urls = models.JSONField(default=list)
    verification_run = models.ForeignKey(
        VerificationRun,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="factual_correction_proposals",
    )
    prepared_payload_schema_version = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        editable=False,
    )
    prepared_payload = models.JSONField(null=True, blank=True, editable=False)
    prepared_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="prepared_factual_correction_proposals",
    )
    prepared_by_snapshot = models.JSONField(null=True, blank=True, editable=False)
    organization_snapshot = models.JSONField(null=True, blank=True, editable=False)
    prepared_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="fact_correction_proposal_version_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status="DRAFT",
                        prepared_payload_schema_version__isnull=True,
                        prepared_payload__isnull=True,
                        prepared_by__isnull=True,
                        prepared_by_snapshot__isnull=True,
                        organization_snapshot__isnull=True,
                        prepared_at__isnull=True,
                    )
                    | Q(
                        status="PREPARED",
                        prepared_payload_schema_version__isnull=False,
                        prepared_payload__isnull=False,
                        prepared_by_snapshot__isnull=False,
                        organization_snapshot__isnull=False,
                        prepared_at__isnull=False,
                    )
                ),
                name="fact_correction_proposal_lifecycle_payload",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "-created_at"],
                name="fact_corr_proposal_status_idx",
            ),
        ]

    CONTENT_FIELDS = (
        "verdict",
        "canonical_claim",
        "rationale",
        "headline",
        "summary",
        "article_body",
        "article_body_rich",
        "source_urls",
        "verification_run_id",
    )
    PREPARED_FIELDS = (
        "prepared_payload_schema_version",
        "prepared_payload",
        "prepared_by_id",
        "prepared_by_snapshot",
        "organization_snapshot",
        "prepared_at",
    )

    def _stored_state(self):
        if self._state.adding or not self.pk:
            return None
        return FactualCorrectionProposal.objects.filter(pk=self.pk).values(
            "correction_request_id",
            "status",
            "version",
            *self.CONTENT_FIELDS,
            *self.PREPARED_FIELDS,
        ).first()

    def _validate_immutable_update(self):
        stored = self._stored_state()
        if stored is None:
            return
        if self.correction_request_id != stored["correction_request_id"]:
            raise ValidationError("A correction proposal cannot change requests.")
        if stored["status"] == self.Status.PREPARED:
            fields = (
                "status",
                "version",
                *self.CONTENT_FIELDS,
                *self.PREPARED_FIELDS,
            )
            if any(getattr(self, field) != stored[field] for field in fields):
                raise ValidationError(
                    "A prepared factual correction proposal is immutable."
                )
        elif self.status not in {self.Status.DRAFT, self.Status.PREPARED}:
            raise ValidationError("A correction proposal cannot be reused.")

    @staticmethod
    def _valid_snapshot(value, fields):
        return (
            isinstance(value, dict)
            and set(value) == fields
            and all(isinstance(item, str) and item.strip() for item in value.values())
        )

    def clean(self):
        super().clean()
        errors = {}
        if (
            isinstance(self.version, bool)
            or not isinstance(self.version, int)
            or self.version < 1
        ):
            errors["version"] = "Proposal version must be a positive integer."
        for field in (
            "canonical_claim",
            "rationale",
            "headline",
            "summary",
            "article_body",
        ):
            value = getattr(self, field)
            if (
                not isinstance(value, str)
                or not value.strip()
                or value != value.strip()
            ):
                errors[field] = f"{field} must be a trimmed nonblank string."
        if isinstance(self.headline, str) and len(self.headline) > 300:
            errors["headline"] = "Headline must be 300 characters or fewer."
        if self.article_body_rich is not None:
            try:
                normalized_rich, plain_projection = normalize_rich_text_with_plain(
                    self.article_body_rich,
                    profile=PROFILE_PUBLICATION,
                )
            except RichTextSchemaError as error:
                errors["article_body_rich"] = str(error)
            else:
                if normalized_rich != self.article_body_rich:
                    errors["article_body_rich"] = (
                        "Rich article body must use canonical serialization."
                    )
                elif plain_projection != self.article_body:
                    errors["article_body"] = (
                        "Article body must match the rich-text plain projection."
                    )
        if not isinstance(self.source_urls, list) or not self.source_urls:
            errors["source_urls"] = "At least one source URL is required."

        if self.status == self.Status.DRAFT:
            if (
                self.correction_request_id is not None
                and self.correction_request.status
                != FactualCorrectionRequest.Status.ACTIVE
            ):
                errors["correction_request"] = (
                    "A terminal correction request cannot accept draft edits."
                )
            if any(getattr(self, field) is not None for field in self.PREPARED_FIELDS):
                errors["status"] = "A draft proposal cannot contain prepared state."
        elif self.status == self.Status.PREPARED:
            stored = self._stored_state()
            if self.prepared_by_id is None and (
                stored is None or stored["status"] != self.Status.PREPARED
            ):
                errors["prepared_by"] = "A preparing actor is required."
            if not self._valid_snapshot(
                self.prepared_by_snapshot,
                {"id", "username"},
            ):
                errors["prepared_by_snapshot"] = (
                    "The preparing actor snapshot is invalid."
                )
            if not self._valid_snapshot(
                self.organization_snapshot,
                {"id", "name", "slug"},
            ):
                errors["organization_snapshot"] = (
                    "The organization snapshot is invalid."
                )
            if (
                self.prepared_payload_schema_version is None
                or self.prepared_payload is None
            ):
                errors["prepared_payload"] = "A prepared payload is required."
            else:
                try:
                    validate_factual_correction_proposal(
                        schema_version=self.prepared_payload_schema_version,
                        payload=self.prepared_payload,
                    )
                except FactualCorrectionProposalSchemaError as error:
                    errors["prepared_payload"] = str(error)
                else:
                    payload = self.prepared_payload
                    expected = {
                        "proposal_id": str(self.id),
                        "proposal_version": self.version,
                        "correction_request_id": str(self.correction_request_id),
                    }
                    if any(payload[key] != value for key, value in expected.items()):
                        errors["prepared_payload"] = (
                            "The prepared payload does not match the proposal identity."
                        )
                    elif self.prepared_by_id is not None and (
                        payload["approval"]["actor"]["id"] != str(self.prepared_by_id)
                    ):
                        errors["prepared_payload"] = (
                            "The prepared payload does not match the approving actor."
                        )
                    elif self.prepared_at is not None and (
                        payload["approval"]["prepared_at"]
                        != self.prepared_at.isoformat()
                    ):
                        errors["prepared_payload"] = (
                            "The prepared payload does not match its preparation time."
                        )
                    elif (
                        payload["approval"]["actor"]
                        != self.prepared_by_snapshot
                        or payload["organization"] != self.organization_snapshot
                        or payload["claim_id"]
                        != str(self.correction_request.claim_id)
                        or payload["correction_case_id"]
                        != str(self.correction_request.moderation_case_id)
                        or payload["organization"]["id"]
                        != str(self.correction_request.organization_id)
                        or payload["predecessor"]["decision_id"]
                        != str(self.correction_request.predecessor_decision_id)
                        or payload["predecessor"]["fact_check_id"]
                        != str(self.correction_request.predecessor_fact_check_id)
                        or payload["predecessor"]["publication_snapshot_id"]
                        != str(
                            self.correction_request.predecessor_publication_snapshot_id
                        )
                    ):
                        errors["prepared_payload"] = (
                            "The prepared payload does not match request provenance."
                        )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self._validate_immutable_update()
        self.full_clean(validate_unique=False, validate_constraints=False)
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Factual correction proposals are durable and cannot be deleted directly."
        )

    def __str__(self):
        return (
            f"Factual correction proposal {self.id} "
            f"for request {self.correction_request_id}"
        )


class RelatedFactCheckDecision(models.Model):
    """Reusable optional-context decision, independent of institutional authority."""

    class State(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PROCESSING = "PROCESSING", "Processing"
        COMPLETED = "COMPLETED", "Completed"
        FAILED = "FAILED", "Failed"

    class Classification(models.TextChoices):
        EQUIVALENT = "EQUIVALENT", "Equivalent"
        RELATED = "RELATED", "Related"
        UNRELATED = "UNRELATED", "Unrelated"
        UNCERTAIN = "UNCERTAIN", "Uncertain"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    identity = models.CharField(max_length=64, unique=True)
    proposition_fingerprint = models.CharField(max_length=64)
    publication = models.ForeignKey(OfficialFactCheck, on_delete=models.PROTECT)
    publication_version = models.PositiveIntegerField()
    publication_snapshot = models.ForeignKey(
        OfficialFactCheckPublicationSnapshot, on_delete=models.PROTECT,
    )
    publication_digest = models.CharField(max_length=64)
    representation_digest = models.CharField(max_length=64)
    contract_version = models.CharField(max_length=32)
    state = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    classification = models.CharField(
        max_length=16, choices=Classification.choices, default=Classification.UNCERTAIN,
    )
    connection_category = models.CharField(max_length=32, default="NONE")
    attempts = models.PositiveSmallIntegerField(default=0)
    failure_code = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ClaimFactCheckReference(models.Model):
    """Durable publication resolution/provenance, separate from AI and analytics."""

    class RelationshipKind(models.TextChoices):
        AUTHORITATIVE = "AUTHORITATIVE", "Authoritative"
        RELATED = "RELATED", "Related"

    class MatchMethod(models.TextChoices):
        EXACT_CANONICAL = "EXACT_CANONICAL", "Exact canonical"
        EQUIVALENT_CLAIM = "EQUIVALENT_CLAIM", "Equivalent claim"
        EXACT_HEADLINE = "EXACT_HEADLINE", "Exact headline"
        SEMANTIC = "SEMANTIC", "Semantic"
        FULL_TEXT = "FULL_TEXT", "Full text"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    target_claim = models.ForeignKey(
        Claim, on_delete=models.CASCADE, related_name="fact_check_references",
    )
    fact_check = models.ForeignKey(
        OfficialFactCheck, on_delete=models.PROTECT, related_name="claim_references",
    )
    relationship_kind = models.CharField(
        max_length=20, choices=RelationshipKind.choices,
    )
    match_method = models.CharField(max_length=20, choices=MatchMethod.choices)
    similarity_score = models.FloatField(null=True, blank=True)
    query_fingerprint = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["target_claim"],
                condition=Q(relationship_kind="AUTHORITATIVE"),
                name="uniq_authoritative_claim_reference",
            ),
            models.UniqueConstraint(
                fields=["target_claim", "fact_check", "relationship_kind"],
                name="uniq_claim_fact_check_relationship",
            ),
            models.CheckConstraint(
                condition=Q(query_fingerprint__regex=r"^[0-9a-f]{64}$"),
                name="claim_reference_sha256_only",
            ),
        ]


class PublicReachEvent(models.Model):
    """Observed public interactions; no visitor identity or historical backfill."""

    class EventType(models.TextChoices):
        PUBLICATION_VIEW = "PUBLICATION_VIEW", "Publication view"
        PARTNER_PROFILE_VIEW = "PARTNER_PROFILE_VIEW", "Partner profile view"
        EXTENSION_PUBLICATION_IMPRESSION = "EXTENSION_PUBLICATION_IMPRESSION", "Extension publication impression"
        EXTENSION_PUBLICATION_CLICK = "EXTENSION_PUBLICATION_CLICK", "Extension publication click"

    class SourceSurface(models.TextChoices):
        PUBLIC_FACT_CHECK_PAGE = "PUBLIC_FACT_CHECK_PAGE", "Public fact-check page"
        PUBLIC_PARTNER_PROFILE = "PUBLIC_PARTNER_PROFILE", "Public partner profile"
        EXTENSION_OFFICIAL_FACT_CHECK = "EXTENSION_OFFICIAL_FACT_CHECK", "Extension official fact-check"
        EXTENSION_RELATED_FACT_CHECK = "EXTENSION_RELATED_FACT_CHECK", "Extension related fact-check"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client_event_id = models.UUIDField(unique=True, editable=False)
    event_type = models.CharField(max_length=40, choices=EventType.choices, db_index=True)
    source_surface = models.CharField(max_length=40, choices=SourceSurface.choices, db_index=True)
    organization = models.ForeignKey(
        Organization, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="public_reach_events",
    )
    fact_check = models.ForeignKey(
        OfficialFactCheck, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="public_reach_events",
    )
    source_organization_id_snapshot = models.CharField(max_length=255, db_index=True)
    fact_check_id_snapshot = models.CharField(max_length=255, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["event_type", "-created_at"], name="reach_event_time_idx"),
            models.Index(fields=["source_surface", "-created_at"], name="reach_surface_time_idx"),
            models.Index(fields=["source_organization_id_snapshot", "-created_at"], name="reach_org_time_idx"),
            models.Index(fields=["fact_check_id_snapshot", "-created_at"], name="reach_publication_time_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(event_type="PARTNER_PROFILE_VIEW", source_surface="PUBLIC_PARTNER_PROFILE")
                    | models.Q(event_type="PUBLICATION_VIEW", source_surface="PUBLIC_FACT_CHECK_PAGE")
                    | models.Q(
                        event_type__in=["EXTENSION_PUBLICATION_IMPRESSION", "EXTENSION_PUBLICATION_CLICK"],
                        source_surface__in=["EXTENSION_OFFICIAL_FACT_CHECK", "EXTENSION_RELATED_FACT_CHECK"],
                    )
                ),
                name="reach_valid_event_surface",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(event_type="PARTNER_PROFILE_VIEW", fact_check_id_snapshot="", fact_check__isnull=True)
                    | (~models.Q(event_type="PARTNER_PROFILE_VIEW") & ~models.Q(fact_check_id_snapshot=""))
                ),
                name="reach_publication_snapshot",
            ),
            models.CheckConstraint(
                condition=~models.Q(source_organization_id_snapshot=""),
                name="reach_organization_snapshot",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding or type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("Public reach events are immutable and cannot be modified.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Public reach events are durable and cannot be deleted directly.")


class KnowledgeReuseEvent(models.Model):
    class ReuseType(models.TextChoices):
        USER_RESPONSE = (
            "USER_RESPONSE",
            "User-Facing Reuse",
        )

        VERIFICATION_CONTEXT = (
            "VERIFICATION_CONTEXT",
            "Verification Context Reuse",
        )

    class MatchMethod(models.TextChoices):
        EXACT_TEXT = (
            "EXACT_TEXT",
            "Exact Text Match",
        )

        SEMANTIC = (
            "SEMANTIC",
            "Semantic Match",
        )

        FULL_TEXT = (
            "FULL_TEXT",
            "Full-Text Match",
        )

        CLAIM_CACHE = (
            "CLAIM_CACHE",
            "Claim Cache Match",
        )

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    fact_check = models.ForeignKey(
        OfficialFactCheck,
        on_delete=models.PROTECT,
        related_name="reuse_events",
    )

    target_claim = models.ForeignKey(
        Claim,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="knowledge_reuse_events",
    )

    triggered_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="knowledge_reuse_events",
    )

    source_organization_id_snapshot = models.CharField(
        max_length=255,
        blank=True,
        db_index=True,
    )

    target_claim_id_snapshot = models.CharField(
        max_length=255,
        blank=True,
    )

    reuse_type = models.CharField(
        max_length=30,
        choices=ReuseType.choices,
        db_index=True,
    )

    match_method = models.CharField(
        max_length=30,
        choices=MatchMethod.choices,
        db_index=True,
    )

    similarity_score = models.FloatField(
        null=True,
        blank=True,
    )

    # We intentionally avoid storing the
    # user's raw search/claim text here.
    #
    # A normalized SHA-256 fingerprint gives
    # us future deduplication/analytics
    # capability without retaining another
    # copy of potentially sensitive text.
    query_fingerprint = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        db_index=True,
    )

    metadata = models.JSONField(
        default=dict,
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = [
            "-created_at",
        ]

        indexes = [
            models.Index(
                fields=[
                    "fact_check",
                    "reuse_type",
                    "-created_at",
                ],
                name="reuse_fact_type_time_idx",
            ),
            models.Index(
                fields=[
                    "target_claim",
                    "-created_at",
                ],
                name="reuse_target_time_idx",
            ),
            models.Index(
                fields=[
                    "match_method",
                    "-created_at",
                ],
                name="reuse_method_time_idx",
            ),
        ]

    def __str__(self):
        return f"{self.reuse_type} - " f"Fact Check {self.fact_check_id}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Knowledge reuse events are immutable and cannot be modified."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Knowledge reuse events are durable and cannot be deleted directly."
        )


class ClaimInvestigationClassification(models.Model):
    """Authoritative subject/scope classification, independent of claim verdict."""

    class Source(models.TextChoices):
        MANUAL = "MANUAL", "Manual legacy classification"
        AUTOMATIC = "AUTOMATIC", "Validated automated classification"

    class CampusContextState(models.TextChoices):
        CONFIRMED = "CONFIRMED", "Confirmed campus relevance"
        NOT_APPLICABLE = "NOT_APPLICABLE", "Not applicable"
        UNCERTAIN = "UNCERTAIN", "Uncertain campus relevance"

    claim = models.OneToOneField(
        Claim,
        primary_key=True,
        on_delete=models.CASCADE,
        related_name="investigation_classification",
    )
    domains = models.JSONField(default=list)
    primary_subject = models.CharField(
        max_length=32,
        null=True,
        blank=True,
        help_text=(
            "Explicit primary subject for public topic projection. "
            "Must also appear in domains; null means no primary was persisted."
        ),
    )
    campus_context_state = models.CharField(
        max_length=16,
        choices=CampusContextState.choices,
        null=True,
        blank=True,
        help_text=(
            "Authoritative campus relevance assessment. "
            "Null means campus context has not been assessed."
        ),
    )
    campus_context_rationale = models.TextField(
        max_length=2000,
        blank=True,
        default="",
        help_text="Platform-reviewed rationale for the campus-context assessment.",
    )
    campus_context_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_claim_campus_contexts",
    )
    campus_context_reviewed_at = models.DateTimeField(null=True, blank=True)
    # Historical geographic context is retained; new subject classifications
    # do not require or infer geographic authorization.
    jurisdiction = models.CharField(max_length=32, blank=True, default="")
    rationale = models.TextField(max_length=2000)
    source = models.CharField(
        max_length=16, choices=Source.choices, default=Source.MANUAL
    )
    classified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="investigation_classifications",
    )
    classified_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        from .verification_domain_policy import validate_domains

        validate_domains(self.domains)
        if self.primary_subject == "":
            self.primary_subject = None
        if self.campus_context_state == "":
            self.campus_context_state = None
        if self.primary_subject is not None and self.primary_subject not in self.domains:
            raise ValidationError(
                {"primary_subject": "Primary subject must be one of the authoritative domains."}
            )

    def __str__(self):
        return f"Investigation classification for {self.claim_id}"


class ClaimInstitutionAssociation(models.Model):
    """Canonical institution identity attached to authoritative claim context."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    classification = models.ForeignKey(
        ClaimInvestigationClassification,
        on_delete=models.CASCADE,
        related_name="institution_associations",
    )
    institution = models.ForeignKey(
        Institution,
        on_delete=models.PROTECT,
        related_name="claim_associations",
    )
    rationale = models.TextField(max_length=2000)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_claim_institutions",
    )
    assigned_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["institution__name", "institution_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["classification", "institution"],
                name="unique_claim_institution_association",
            ),
        ]

    def clean(self):
        super().clean()
        if (
            self.classification.campus_context_state
            != ClaimInvestigationClassification.CampusContextState.CONFIRMED
        ):
            raise ValidationError(
                {
                    "classification": (
                        "Institution associations require confirmed campus context."
                    )
                }
            )
        if not self.institution.is_active:
            raise ValidationError(
                {"institution": "Institution associations require an active institution."}
            )
        if not str(self.rationale or "").strip():
            raise ValidationError(
                {"rationale": "Institution association rationale is required."}
            )

    def save(self, *args, **kwargs):
        self.rationale = str(self.rationale or "").strip()
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.classification.claim_id} - {self.institution.name}"


class InvestigationClassificationAssessment(models.Model):
    """Operational history of the latest automatic classification attempt."""

    class Status(models.TextChoices):
        SUGGESTED = "SUGGESTED", "Shadow-mode suggestion only"
        APPLIED = "APPLIED", "Validated automatic result applied"
        ABSTAINED = "ABSTAINED", "Insufficient classification evidence"
        FAILED = "FAILED", "Classification unavailable"

    claim = models.OneToOneField(
        Claim,
        primary_key=True,
        on_delete=models.CASCADE,
        related_name="classification_assessment",
    )
    status = models.CharField(max_length=16, choices=Status.choices)
    candidate_domains = models.JSONField(default=list, blank=True)
    candidate_primary_subject = models.CharField(
        max_length=32,
        null=True,
        blank=True,
        help_text=(
            "Shadow/enforce candidate primary subject. It is authoritative only "
            "when copied into ClaimInvestigationClassification in enforce mode."
        ),
    )
    candidate_jurisdiction = models.CharField(max_length=32, blank=True)
    reason_code = models.CharField(max_length=64, blank=True)
    classifier_version = models.CharField(max_length=32, default="v1")
    input_fingerprint = models.CharField(max_length=64, blank=True)
    assessed_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"Automatic classification assessment for {self.claim_id}"


class LegalPolicyPreviewAcceptance(models.Model):
    """Draft document review records; never evidence of effective terms acceptance."""

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="legal_policy_preview_acceptances",
    )
    document = models.CharField(max_length=16)
    version = models.CharField(max_length=20)
    digest = models.CharField(max_length=64)
    action = models.CharField(max_length=20)
    source = models.CharField(max_length=20)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "document", "version", "digest"],
                name="unique_legal_preview_acceptance",
            ),
        ]


class OrganizationPost(models.Model):
    """Institutional informational content, independent of claim verification.

    No public API is enabled by this foundation. Draft/publish transitions are
    performed through the organization post service, not client-controlled fields.
    """

    class ContentType(models.TextChoices):
        POST = "POST", "Post"
        ARTICLE = "ARTICLE", "Article"

    class Category(models.TextChoices):
        GENERAL = "GENERAL", "General"
        MEDIA_LITERACY = "MEDIA_LITERACY", "Media literacy"
        ANNOUNCEMENT = "ANNOUNCEMENT", "Announcement"
        ADVISORY = "ADVISORY", "Advisory"
        WARNING = "WARNING", "Warning"
        EVENT = "EVENT", "Event"

    class ArticleOrigin(models.TextChoices):
        ORIGINAL = "ORIGINAL", "Original"
        REPUBLISHED = "REPUBLISHED", "Previously published"

    class RepublicationMode(models.TextChoices):
        FULL = "FULL", "Full article"
        EXCERPT = "EXCERPT", "Excerpt or summary"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("Organization", on_delete=models.PROTECT, related_name="community_posts")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    withdrawn_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    safety_removed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    rights_confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    content_type = models.CharField(max_length=16, choices=ContentType.choices)
    category = models.CharField(max_length=24, choices=Category.choices, blank=True, default="")
    title = models.CharField(max_length=255, blank=True, default="")
    body = models.TextField(blank=True, default="", editable=False)
    body_rich = models.JSONField(null=True, blank=True)
    byline = models.CharField(max_length=255, blank=True, default="")
    article_origin = models.CharField(max_length=16, choices=ArticleOrigin.choices, blank=True, default="")
    republication_mode = models.CharField(max_length=16, choices=RepublicationMode.choices, blank=True, default="")
    original_source_url = models.URLField(max_length=2000, blank=True, default="", validators=[URLValidator(schemes=["http", "https"])])
    original_published_at = models.DateField(null=True, blank=True)
    rights_confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    safety_removed_at = models.DateTimeField(null=True, blank=True)
    revision = models.PositiveIntegerField(default=1)
    image_object_key = models.CharField(max_length=255, blank=True, default="", editable=False)
    image_alt = models.CharField(max_length=500, blank=True, default="")
    image_credit = models.CharField(max_length=255, blank=True, default="")
    image_rights_confirmed_at = models.DateTimeField(null=True, blank=True)
    image_rights_confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    edited_after_publication_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(Q(image_object_key="", image_alt="", image_credit="", image_rights_confirmed_at__isnull=True, image_rights_confirmed_by__isnull=True) | (~Q(image_object_key="") & Q(image_rights_confirmed_at__isnull=False))), name="org_post_image_shape_ck"),
            models.CheckConstraint(condition=Q(content_type__in=["POST", "ARTICLE"]), name="org_post_content_type_ck"),
            models.CheckConstraint(condition=Q(published_at__isnull=False) | Q(withdrawn_at__isnull=True, safety_removed_at__isnull=True), name="org_post_draft_state_ck"),
            models.CheckConstraint(condition=Q(published_at__isnull=True) | (Q(content_type="POST") & ~Q(body="")) | (Q(content_type="ARTICLE") & ~Q(body="") & ~Q(title="") & Q(article_origin__in=["ORIGINAL", "REPUBLISHED"])), name="org_post_published_shape_ck"),
            models.CheckConstraint(condition=Q(content_type="ARTICLE") | Q(article_origin="", republication_mode="", original_source_url="", original_published_at__isnull=True, rights_confirmed_at__isnull=True, rights_confirmed_by__isnull=True, byline="", title=""), name="org_post_article_fields_ck"),
            models.CheckConstraint(condition=~Q(article_origin="REPUBLISHED") | Q(published_at__isnull=True) | (~Q(original_source_url="") & Q(republication_mode__in=["FULL", "EXCERPT"], rights_confirmed_at__isnull=False)), name="org_post_republication_ck"),
            models.CheckConstraint(condition=Q(article_origin="REPUBLISHED") | Q(republication_mode="", original_source_url="", original_published_at__isnull=True, rights_confirmed_at__isnull=True, rights_confirmed_by__isnull=True), name="org_post_source_fields_ck"),
            models.CheckConstraint(condition=Q(revision__gte=1), name="org_post_revision_ck"),
        ]
        indexes = [
            models.Index(fields=["organization", "-published_at", "-id"], name="org_post_org_published_idx"),
            models.Index(fields=["-published_at", "-id"], condition=Q(published_at__isnull=False, withdrawn_at__isnull=True, safety_removed_at__isnull=True), name="org_post_public_order_idx"),
            models.Index(fields=["organization", "-updated_at", "-id"], condition=Q(published_at__isnull=True), name="org_post_org_drafts_idx"),
        ]

    def __str__(self):
        return self.title or f"{self.organization_id} {self.content_type} {self.pk}"


class OrganizationPostComment(models.Model):
    """Personal comments on institutional publications, never claim evidence."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    post = models.ForeignKey("OrganizationPost", on_delete=models.PROTECT, related_name="comments")
    commenter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="organization_post_comments")
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="replies")
    comment_text = models.TextField(editable=False)
    comment_rich = models.JSONField()
    commented_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    revision = models.PositiveIntegerField(default=1)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    safety_removed_at = models.DateTimeField(null=True, blank=True)
    safety_removed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(comment_text=""), name="org_post_comment_nonempty_ck"),
            models.CheckConstraint(condition=Q(revision__gte=1), name="org_post_comment_revision_ck"),
            models.CheckConstraint(condition=Q(parent__isnull=True) | ~Q(parent=models.F("id")), name="org_post_comment_no_self_ck"),
        ]
        indexes = [
            models.Index(fields=["post", "commented_at", "id"], name="org_post_comment_order_idx"),
        ]

    def clean(self):
        super().clean()
        if self.parent_id:
            if self.parent_id == self.pk:
                raise ValidationError({"parent": "A comment cannot reply to itself."})
            if self.parent.post_id != self.post_id:
                raise ValidationError({"parent": "Reply must belong to the same publication."})
            if self.parent.parent_id is not None:
                raise ValidationError({"parent": "Reply to the original comment instead."})

    def save(self, *args, **kwargs):
        if not self._state.adding:
            original = type(self).objects.values("post_id", "parent_id", "commenter_id").get(pk=self.pk)
            if any(getattr(self, field) != value for field, value in original.items()):
                raise ValidationError("Comment ownership and reply context cannot be changed.")
        self.clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Organization post comment {self.pk}"


class PartnerSafetyNotice(models.Model):
    """Decision-time institutional audience and retryable delivery, not a new Safety decision."""

    class Phase(models.TextChoices):
        REMOVAL = "REMOVAL", "Removal"
        REVIEW = "REVIEW", "Reconsideration outcome"

    class DeliveryStatus(models.TextChoices):
        PENDING = "PENDING", "Pending"
        SENT = "SENT", "Sent"
        FAILED = "FAILED", "Failed"
        UNAVAILABLE = "UNAVAILABLE", "Unavailable"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    decision = models.ForeignKey("CommunitySafetyDecision", on_delete=models.PROTECT, related_name="partner_notices")
    phase = models.CharField(max_length=16, choices=Phase.choices)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="partner_safety_notices")
    recipient_id_snapshot = models.CharField(max_length=255, blank=True, default="")
    fallback_contact = models.EmailField(max_length=254, blank=True, default="")
    status = models.CharField(max_length=16, choices=DeliveryStatus.choices, default=DeliveryStatus.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["decision", "phase", "recipient_id_snapshot"], name="partner_safety_notice_audience"),
            models.CheckConstraint(condition=(Q(recipient_id_snapshot="", recipient__isnull=True) | (~Q(recipient_id_snapshot="") & Q(fallback_contact=""))), name="partner_safety_notice_shape_ck"),
        ]


class LandingPageMediaSource(models.Model):
    """Private, orientation-corrected source retained for non-destructive cropping."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    byte_size = models.PositiveIntegerField()
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Landing Page media sources cannot be modified.")
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)


class LandingPageMedia(models.Model):
    """Immutable crop and responsive derivative set for a single image slot."""

    class Slot(models.TextChoices):
        HERO = "hero", "Hero"
        SHOWCASE = "showcase", "Showcase"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(LandingPageMediaSource, on_delete=models.PROTECT, related_name="renditions")
    slot = models.CharField(max_length=16, choices=Slot.choices)
    alt = models.CharField(max_length=500)
    crop = models.JSONField()
    variant_widths = models.JSONField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Landing Page media renditions cannot be modified.")
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)


class LandingPageRevision(models.Model):
    """An immutable snapshot created only when platform content is published."""

    version = models.PositiveIntegerField(primary_key=True)
    schema_version = models.PositiveSmallIntegerField(default=2)
    content = models.JSONField()
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    published_by_username = models.CharField(max_length=150)
    published_at = models.DateTimeField(auto_now_add=True)
    hero_media = models.ForeignKey(LandingPageMedia, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    showcase_media = models.ForeignKey(LandingPageMedia, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Published Landing Page revisions cannot be modified.")
        # Never let a newly constructed instance overwrite an existing version.
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Published Landing Page revisions cannot be deleted directly.")


class LandingPageState(models.Model):
    """One platform-owned draft and a pointer to its currently published snapshot."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    generation = models.PositiveIntegerField(default=0)
    schema_version = models.PositiveSmallIntegerField(default=2)
    draft_content = models.JSONField()
    hero_media = models.ForeignKey(LandingPageMedia, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    showcase_media = models.ForeignKey(LandingPageMedia, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    updated_by_username = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_revision = models.ForeignKey(
        LandingPageRevision, null=True, blank=True,
        on_delete=models.PROTECT, related_name="+",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="landing_page_singleton_ck"),
        ]
