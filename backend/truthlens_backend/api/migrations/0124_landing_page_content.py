from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0123_optional_partner_image_description"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="LandingPageRevision",
            fields=[
                ("version", models.PositiveIntegerField(primary_key=True, serialize=False)),
                ("schema_version", models.PositiveSmallIntegerField(default=1)),
                ("content", models.JSONField()),
                ("published_by_username", models.CharField(max_length=150)),
                ("published_at", models.DateTimeField(auto_now_add=True)),
                ("published_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name="LandingPageState",
            fields=[
                ("id", models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
                ("generation", models.PositiveIntegerField(default=0)),
                ("schema_version", models.PositiveSmallIntegerField(default=1)),
                ("draft_content", models.JSONField()),
                ("updated_by_username", models.CharField(blank=True, max_length=150)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("published_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="api.landingpagerevision")),
            ],
            options={"constraints": [models.CheckConstraint(condition=models.Q(id=1), name="landing_page_singleton_ck")]},
        ),
        migrations.AlterField(
            model_name="accountabilityevent", name="action_type",
            field=models.CharField(max_length=64, choices=[("PARTNERSHIP_APPLICATION_SUBMITTED", "Partnership Application Submitted"), ("PARTNERSHIP_APPLICATION_REVIEW_STARTED", "Partnership Application Review Started"), ("PARTNERSHIP_APPLICATION_APPROVED", "Partnership Application Approved"), ("PARTNERSHIP_APPLICATION_REJECTED", "Partnership Application Rejected"), ("PARTNERSHIP_APPLICATION_ONBOARDING_COMPLETED", "Partnership Application Onboarding Completed"), ("ORGANIZATION_CREATED", "Organization Created"), ("ORGANIZATION_PLATFORM_TRUST_UPDATED", "Organization Platform Trust Updated"), ("INSTITUTION_CREATED", "Institution Created"), ("ORGANIZATION_INSTITUTION_AFFILIATION_UPDATED", "Organization Institution Affiliation Updated"), ("ORGANIZATION_VERIFICATION_SCOPE_APPROVED", "Organization Verification Scope Approved"), ("ORGANIZATION_VERIFICATION_SCOPE_REQUESTED", "Organization Verification Scope Requested"), ("ORGANIZATION_VERIFICATION_SCOPE_ACTIVATED", "Organization Verification Scope Activated"), ("ORGANIZATION_VERIFICATION_SPECIALIZATIONS_UPDATED", "Organization Verification Specializations Updated"), ("CLAIM_INVESTIGATION_CLASSIFIED", "Claim Investigation Classified"), ("CLAIM_INSTITUTION_CONTEXT_UPDATED", "Claim Institution Context Updated"), ("VERIFICATION_ASSIGNMENT_CREATED", "Verification Assignment Created"), ("VERIFICATION_ASSIGNMENT_CLAIMED", "Verification Assignment Claimed"), ("VERIFICATION_ASSIGNMENT_RELEASED", "Verification Assignment Released"), ("VERIFICATION_ASSIGNMENT_COMPLETED", "Verification Assignment Completed"), ("ORGANIZATION_MEMBERSHIP_ROLE_CHANGED", "Organization Membership Role Changed"), ("ORGANIZATION_MEMBERSHIP_SUSPENDED", "Organization Membership Suspended"), ("ORGANIZATION_MEMBERSHIP_RESTORED", "Organization Membership Restored"), ("ORGANIZATION_MEMBERSHIP_REMOVED", "Organization Membership Removed"), ("ORGANIZATION_INVITATION_CREATED", "Organization Invitation Created"), ("ORGANIZATION_INVITATION_RESENT", "Organization Invitation Resent"), ("ORGANIZATION_INVITATION_CANCELLED", "Organization Invitation Cancelled"), ("ORGANIZATION_INVITATION_ACCEPTED", "Organization Invitation Accepted"), ("ORGANIZATION_INVITATION_EXPIRED", "Organization Invitation Expired"), ("ORGANIZATION_PUBLIC_PROFILE_UPDATED", "Organization Public Profile Updated"), ("ORGANIZATION_LOGO_UPDATED", "Organization Logo Updated"), ("ORGANIZATION_LOGO_REMOVED", "Organization Logo Removed"), ("PARTNER_POST_CHANGED", "Partner Publication Changed"), ("LANDING_PAGE_DRAFT_UPDATED", "Landing Page Draft Updated"), ("LANDING_PAGE_PUBLISHED", "Landing Page Published"), ("SAFETY_CASE_CLAIMED", "Safety Case Claimed"), ("SAFETY_CASE_RELEASED", "Safety Case Released"), ("SAFETY_CASE_ESCALATED", "Safety Case Escalated"), ("SAFETY_DISMISSED", "Safety Dismissed"), ("SAFETY_CONTENT_REMOVED", "Safety Content Removed"), ("COMMUNITY_WARNING_ISSUED", "Community Warning Issued"), ("COMMUNITY_RESTRICTION_ISSUED", "Community Restriction Issued"), ("COMMUNITY_ENFORCEMENT_REVIEW_SUBMITTED", "Community Enforcement Review Submitted"), ("COMMUNITY_ENFORCEMENT_REVIEW_STARTED", "Community Enforcement Review Started"), ("COMMUNITY_ENFORCEMENT_UPHELD", "Community Enforcement Upheld"), ("COMMUNITY_ENFORCEMENT_REVERSED", "Community Enforcement Reversed"), ("COMMUNITY_ENFORCEMENT_BASIS_REVERSED", "Community Enforcement Basis Reversed"), ("COMMUNITY_RESTRICTION_LIFTED", "Community Restriction Lifted"), ("COMMUNITY_RESTRICTION_SUPERSEDED", "Community Restriction Superseded"), ("PLATFORM_SAFETY_MODERATOR_REVOKED", "Platform Safety Moderator Revoked"), ("PLATFORM_STAFF_INVITATION_CREATED", "Platform Staff Invitation Created"), ("PLATFORM_STAFF_INVITATION_RESENT", "Platform Staff Invitation Resent"), ("PLATFORM_STAFF_INVITATION_CANCELLED", "Platform Staff Invitation Cancelled"), ("PLATFORM_STAFF_INVITATION_ACCEPTED", "Platform Staff Invitation Accepted"), ("PLATFORM_STAFF_INVITATION_EXPIRED", "Platform Staff Invitation Expired"), ("EVIDENCE_REOPENED", "Evidence Reopened"), ("EVIDENCE_PRIOR_REVIEW_ACCEPTED", "Prior Evidence Review Accepted"), ("EVIDENCE_VERIFIED", "Evidence Verified"), ("EVIDENCE_REJECTED", "Evidence Rejected"), ("ADJUDICATION_STARTED", "Adjudication Started"), ("VERDICT_ISSUED", "Verdict Issued"), ("VERDICT_REVISED", "Verdict Revised"), ("ARTICLE_DRAFT_CREATED", "Article Draft Created"), ("ARTICLE_DRAFT_SAVED", "Article Draft Saved"), ("ARTICLE_SUBMITTED", "Article Submitted"), ("ARTICLE_RETURNED_FOR_REWORK", "Article Returned For Rework"), ("ARTICLE_ABANDONED", "Article Abandoned"), ("ARTICLE_PUBLISHED", "Article Published"), ("ARTICLE_REVISION_DRAFTED", "Article Revision Drafted"), ("ARTICLE_REVISED", "Article Revised"), ("FACTUAL_CORRECTION_REQUESTED", "Factual Correction Requested"), ("FACTUAL_CORRECTION_PROPOSAL_SAVED", "Factual Correction Proposal Saved"), ("FACTUAL_CORRECTION_PROPOSAL_PREPARED", "Factual Correction Proposal Prepared"), ("FACTUAL_CORRECTION_CANCELLED", "Factual Correction Cancelled"), ("FACTUAL_CORRECTION_PUBLISHED", "Factual Correction Published")]),
        ),
        migrations.AlterField(
            model_name="accountabilityevent", name="resource_type",
            field=models.CharField(max_length=64, choices=[("VERIFICATION_ASSIGNMENT", "Verification Assignment"), ("ORGANIZATION_MEMBERSHIP", "Organization Membership"), ("ORGANIZATION_INVITATION", "Organization Invitation"), ("ORGANIZATION", "Organization"), ("PARTNERSHIP_APPLICATION", "Partnership Application"), ("INSTITUTION", "Institution"), ("ORGANIZATION_INSTITUTION_AFFILIATION", "Organization Institution Affiliation"), ("CLAIM", "Claim"), ("MODERATION_CASE", "Moderation Case"), ("THREAD", "Thread"), ("PARTNER_POST", "Partner Publication"), ("LANDING_PAGE", "Landing Page"), ("USER_ACCOUNT", "User Account"), ("PLATFORM_STAFF_INVITATION", "Platform Staff Invitation"), ("EVIDENCE_SUBMISSION", "Evidence Submission"), ("ADJUDICATION_DECISION", "Adjudication Decision"), ("OFFICIAL_FACT_CHECK", "Official Fact Check"), ("FACTUAL_CORRECTION_REQUEST", "Factual Correction Request"), ("FACTUAL_CORRECTION_PROPOSAL", "Factual Correction Proposal")]),
        ),
    ]
