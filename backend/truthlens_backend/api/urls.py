from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views
from .auth_tokens import SessionTokenRefreshView
from .notification_stream import notification_stream
from . import management_views
from . import landing_page_views, landing_page_media_views
from . import organization_governance_notice_views
from . import partnership_application_views
from . import community_account_enforcement_views

from . import legal_policy_views

from . import organization_post_views, mixed_community_feed_views

urlpatterns = [
    path("landing-page/", landing_page_views.PublicLandingPageView.as_view(), name="public_landing_page"),
    path("landing-page/media/<int:version>/<str:slot>/<int:width>/", landing_page_media_views.PublicLandingPageMediaView.as_view(), name="public_landing_page_media"),
    path("management/content/landing-page/media/<str:slot>/", landing_page_media_views.ManagementLandingPageMediaView.as_view(), name="management_landing_page_media"),
    path("management/content/landing-page/media/<str:slot>/<uuid:media_id>/original/", landing_page_media_views.ManagementLandingPageOriginalView.as_view(), name="management_landing_page_media_original"),
    path("management/content/landing-page/media/<str:slot>/<uuid:media_id>/<int:width>/", landing_page_media_views.ManagementLandingPageVariantView.as_view(), name="management_landing_page_media_variant"),
    path("management/content/landing-page/", landing_page_views.ManagementLandingPageView.as_view(), name="management_landing_page"),
    path("management/content/landing-page/publish/", landing_page_views.ManagementLandingPagePublishView.as_view(), name="management_landing_page_publish"),
    path("community-feed/", mixed_community_feed_views.community_feed, name="mixed_community_feed"),
    path("organizations/<uuid:organization_id>/posts/", organization_post_views.manage_posts, name="manage_partner_posts"),
    path("organizations/<uuid:organization_id>/posts/<uuid:post_id>/", organization_post_views.manage_post, name="manage_partner_post"),
    path("organizations/<uuid:organization_id>/posts/<uuid:post_id>/publish/", organization_post_views.publish_post, name="publish_partner_post"),
    path("organizations/<uuid:organization_id>/posts/<uuid:post_id>/image/", organization_post_views.manage_image, name="manage_partner_post_image"),
    path("partners/<slug:slug>/posts/", organization_post_views.partner_posts, name="public_partner_posts"),
    path("partner-posts/<uuid:post_id>/", organization_post_views.post_detail, name="partner_post_detail"),
    path("partner-posts/<uuid:post_id>/image/", organization_post_views.public_image, name="partner_post_image"),
    path("partner-posts/<uuid:post_id>/comments/", organization_post_views.post_comments, name="partner_post_comments"),
    path("partner-posts/<uuid:post_id>/comments/<uuid:comment_id>/", organization_post_views.post_comment, name="partner_post_comment"),
    path("partner-posts/<uuid:post_id>/report/", organization_post_views.post_report, name="partner_post_report"),
    path("safety/partner-publication-image/<uuid:case_id>/", organization_post_views.safety_image, name="partner_post_safety_image"),
    path("legal/policies/", legal_policy_views.legal_preview_documents, name="legal_preview_documents"),
    path("legal/acceptance/", legal_policy_views.legal_preview_acceptance, name="legal_preview_acceptance"),
    path(
        "community/guidelines/",
        views.community_guidelines,
        name="community_guidelines",
    ),
    path(
        "community/standing/",
        views.community_standing,
        name="community_standing",
    ),
    path(
        "community/account-enforcements/<uuid:enforcement_id>/seen/",
        community_account_enforcement_views.community_account_enforcement_seen,
        name="community_account_enforcement_seen",
    ),
    path(
        "community/account-enforcements/<uuid:enforcement_id>/review/",
        community_account_enforcement_views.community_account_enforcement_review,
        name="community_account_enforcement_review",
    ),
    path(
        "community/moderation/outcomes/<uuid:decision_id>/",
        views.community_moderation_outcome,
        name="community_moderation_outcome",
    ),
    path(
        "community/moderation/outcomes/<uuid:decision_id>/reconsideration/",
        views.community_moderation_reconsideration,
        name="community_moderation_reconsideration",
    ),
    path(
        "governance/notices/",
        organization_governance_notice_views.GovernanceNoticeListView.as_view(),
        name="governance_notice_list",
    ),
    path(
        "governance/notices/<uuid:notice_id>/",
        organization_governance_notice_views.GovernanceNoticeDetailView.as_view(),
        name="governance_notice_detail",
    ),
    path(
        "governance/notices/<uuid:notice_id>/viewed/",
        organization_governance_notice_views.GovernanceNoticeViewedView.as_view(),
        name="governance_notice_viewed",
    ),
    path(
        "governance/notices/<uuid:notice_id>/reconsideration/",
        organization_governance_notice_views.GovernanceNoticeReconsiderationView.as_view(),
        name="governance_notice_reconsideration",
    ),
    path(
        "partnership-applications/",
        partnership_application_views.PublicPartnershipApplicationCreateView.as_view(),
        name="public_partnership_application_create",
    ),
    path(
        "management/partnership-applications/",
        partnership_application_views.ManagementPartnershipApplicationListView.as_view(),
        name="management_partnership_applications",
    ),
    path(
        "management/partnership-applications/<uuid:application_id>/",
        partnership_application_views.ManagementPartnershipApplicationDetailView.as_view(),
        name="management_partnership_application_detail",
    ),
    path(
        "management/partnership-applications/<uuid:application_id>/review/",
        partnership_application_views.ManagementPartnershipApplicationReviewView.as_view(),
        name="management_partnership_application_review",
    ),
    path(
        "management/partnership-applications/<uuid:application_id>/approve/",
        partnership_application_views.ManagementPartnershipApplicationApproveView.as_view(),
        name="management_partnership_application_approve",
    ),
    path(
        "management/partnership-applications/<uuid:application_id>/reject/",
        partnership_application_views.ManagementPartnershipApplicationRejectView.as_view(),
        name="management_partnership_application_reject",
    ),
    path(
        "management/overview/",
        management_views.ManagementOverviewView.as_view(),
        name="management_overview",
    ),
    path(
        "management/platform-staff/",
        management_views.ManagementPlatformStaffListView.as_view(),
        name="management_platform_staff",
    ),
    path(
        "management/platform-staff/invitations/",
        management_views.ManagementPlatformStaffInvitationListView.as_view(),
        name="management_platform_staff_invitations",
    ),
    path(
        "management/platform-staff/invitations/<uuid:invitation_id>/resend/",
        management_views.ManagementPlatformStaffInvitationResendView.as_view(),
        name="management_platform_staff_invitation_resend",
    ),
    path(
        "management/platform-staff/invitations/<uuid:invitation_id>/cancel/",
        management_views.ManagementPlatformStaffInvitationCancelView.as_view(),
        name="management_platform_staff_invitation_cancel",
    ),
    path(
        "management/platform-staff/<int:user_id>/",
        management_views.ManagementPlatformStaffDetailView.as_view(),
        name="management_platform_staff_detail",
    ),
    path(
        "platform-staff-invitations/<str:token>/",
        management_views.PlatformStaffInvitationDetailView.as_view(),
        name="platform_staff_invitation_detail",
    ),
    path(
        "platform-staff-invitations/<str:token>/accept/",
        management_views.PlatformStaffInvitationAcceptView.as_view(),
        name="platform_staff_invitation_accept",
    ),
    path(
        "management/pipeline/overview/",
        management_views.ManagementPipelineOverviewView.as_view(),
        name="management_pipeline_overview",
    ),
    path(
        "management/pipeline/runs/",
        management_views.ManagementPipelineRunListView.as_view(),
        name="management_pipeline_runs",
    ),
    path(
        "management/pipeline/runs/<uuid:run_id>/",
        management_views.ManagementPipelineRunDetailView.as_view(),
        name="management_pipeline_run_detail",
    ),
    path(
        "management/claims/<uuid:claim_id>/institution-context/",
        management_views.ManagementClaimInstitutionContextView.as_view(),
        name="management_claim_institution_context",
    ),
    path(
        "management/institutions/",
        management_views.ManagementInstitutionListView.as_view(),
        name="management_institutions",
    ),
    path(
        "management/institutions/<uuid:institution_id>/",
        management_views.ManagementInstitutionDetailView.as_view(),
        name="management_institution_detail",
    ),
    path(
        "management/organizations/",
        management_views.ManagementOrganizationListView.as_view(),
        name="management_organizations",
    ),
    path(
        "management/organizations/<uuid:organization_id>/",
        management_views.ManagementOrganizationDetailView.as_view(),
        name="management_organization_detail",
    ),
    path(
        "management/organizations/<uuid:organization_id>/institution-affiliation/",
        management_views.ManagementOrganizationInstitutionAffiliationView.as_view(),
        name="management_organization_institution_affiliation",
    ),
    path(
        "management/organizations/<uuid:organization_id>/platform-trust/",
        management_views.ManagementOrganizationPlatformTrustView.as_view(),
        name="management_organization_platform_trust",
    ),
    path(
        (
            "management/organizations/<uuid:organization_id>/"
            "reconsiderations/<uuid:reconsideration_id>/review/"
        ),
        management_views.ManagementGovernanceReconsiderationReviewView.as_view(),
        name="management_governance_reconsideration_review",
    ),
    path(
        (
            "management/organizations/<uuid:organization_id>/"
            "reconsiderations/<uuid:reconsideration_id>/resolve/"
        ),
        management_views.ManagementGovernanceReconsiderationResolveView.as_view(),
        name="management_governance_reconsideration_resolve",
    ),
    path(
        "management/organizations/<uuid:organization_id>/governance-contact/",
        management_views.ManagementOrganizationGovernanceContactView.as_view(),
        name="management_organization_governance_contact",
    ),
    path(
        (
            "management/organizations/<uuid:organization_id>/"
            "governance-notices/fallback/out-of-band/"
        ),
        management_views.ManagementOrganizationGovernanceOutOfBandNoticeView.as_view(),
        name="management_organization_governance_out_of_band_notice",
    ),
    path(
        (
            "management/organizations/<uuid:organization_id>/"
            "governance-notices/retry/"
        ),
        management_views.ManagementOrganizationGovernanceNoticeRetryView.as_view(),
        name="management_organization_governance_notice_retry",
    ),
    path(
        "management/organizations/<uuid:organization_id>/verification/verify/",
        management_views.ManagementOrganizationVerifyView.as_view(),
        name="management_organization_verify",
    ),
    path(
        "management/organizations/<uuid:organization_id>/verification/reject/",
        management_views.ManagementOrganizationRejectVerificationView.as_view(),
        name="management_organization_reject_verification",
    ),
    path(
        "management/organizations/<uuid:organization_id>/partnership/activate/",
        management_views.ManagementOrganizationActivatePartnershipView.as_view(),
        name="management_organization_activate_partnership",
    ),
    path(
        "management/organizations/<uuid:organization_id>/partnership/suspend/",
        management_views.ManagementOrganizationSuspendPartnershipView.as_view(),
        name="management_organization_suspend_partnership",
    ),
    path(
        "management/organizations/<uuid:organization_id>/partnership/reinstate/",
        management_views.ManagementOrganizationReinstatePartnershipView.as_view(),
        name="management_organization_reinstate_partnership",
    ),
    path(
        (
            "management/organizations/<uuid:organization_id>/"
            "factual-corrections/<uuid:correction_request_id>/cancel-for-retirement/"
        ),
        management_views.ManagementOrganizationFactualCorrectionRetirementCancelView.as_view(),
        name="management_organization_factual_correction_retirement_cancel",
    ),
    path(
        "management/organizations/<uuid:organization_id>/partnership/end/",
        management_views.ManagementOrganizationEndPartnershipView.as_view(),
        name="management_organization_end_partnership",
    ),
    path(
        "management/organizations/<uuid:organization_id>/primary-admin/",
        management_views.ManagementPrimaryAdminProvisionView.as_view(),
        name="management_primary_admin_provision",
    ),
    path(
        "management/organizations/<uuid:organization_id>/primary-admin/resend/",
        management_views.ManagementPrimaryAdminResendView.as_view(),
        name="management_primary_admin_resend",
    ),
    path(
        "management/organizations/<uuid:organization_id>/primary-admin/cancel/",
        management_views.ManagementPrimaryAdminCancelView.as_view(),
        name="management_primary_admin_cancel",
    ),
    path(
        "management/audit/",
        management_views.ManagementGovernanceAuditListView.as_view(),
        name="management_governance_audit",
    ),
    path(
        "management/audit/<uuid:event_id>/",
        management_views.ManagementGovernanceAuditDetailView.as_view(),
        name="management_governance_audit_detail",
    ),
    path(
        "management/memberships/",
        management_views.ManagementMembershipListView.as_view(),
        name="management_memberships",
    ),
    path(
        "management/memberships/<uuid:membership_id>/",
        management_views.ManagementMembershipDetailView.as_view(),
        name="management_membership_detail",
    ),
    path(
        "management/invitations/",
        management_views.ManagementInvitationListView.as_view(),
        name="management_invitations",
    ),
    path(
        "management/invitations/<uuid:invitation_id>/",
        management_views.ManagementInvitationDetailView.as_view(),
        name="management_invitation_detail",
    ),
    path("notifications/", views.NotificationListView.as_view(), name="notification_list"),
    path("notifications/unread-count/", views.notification_unread_count, name="notification_unread_count"),
    path("notifications/<uuid:notification_id>/read/", views.notification_mark_read, name="notification_mark_read"),
    path("notifications/mark-all-read/", views.notification_mark_all_read, name="notification_mark_all_read"),
    path("notifications/stream/", notification_stream, name="notification_stream"),
    path("analyze/", views.receive_snippet, name="analyze_snippet"),
    path("claims/<claim_id>/status", views.claim_polling_endpoint, name="claim_status"),
    path(
        "claims/<uuid:claim_id>/cancel/",
        views.cancel_claim_verification,
        name="claim_cancel",
    ),
    path("verify-url/", views.verify_url, name="verify_url"),
    path("test-deepfake/", views.test_deepfake, name="test_deepfake"),
    path("verify-text/", views.verify_text, name="verify_text"),
    path("claims/match/", views.claim_match, name="claim_match"),
    path(
        "claims/<uuid:claim_id>/analysis/",
        views.get_claim_analysis,
        name="claim_analysis",
    ),
    path("verify-file/", views.verify_file, name="verify_file"),
    # Auth urls
    path("auth/login/", views.login_user),
    path("auth/refresh/", SessionTokenRefreshView.as_view()),
    path("auth/register/", views.register_user),
    path("auth/me/", views.get_current_user, name="auth_me"),
    path(
        "auth/workspace-guide/complete/",
        views.complete_workspace_guide,
        name="complete_workspace_guide",
    ),
    path("auth/profile/update/", views.update_profile),
    path("auth/guest-scan-sync/", views.sync_guest_scan),
    path("users/search/", views.search_users),
    path("users/<str:username>/", views.get_public_user_profile),
    path("users/<str:username>/threads/", views.public_user_threads),
    path("users/<str:username>/evidence/", views.public_user_evidence),
    path("users/<str:username>/follow/", views.toggle_follow_user),
    path("users/<str:username>/followers/", views.get_user_followers),
    path("users/<str:username>/following/", views.get_user_following),
    path("users/<str:username>/claims/", views.public_user_claims),
    path("public-reach/events/", views.public_reach_events, name="public_reach_events"),
    path("partners/", views.public_partner_directory, name="public_partner_directory"),
    path(
        "partners/<slug:slug>/fact-checks/",
        views.public_partner_fact_checks,
        name="public_partner_fact_checks",
    ),
    path(
        "partners/<slug:slug>/fact-checks/<uuid:publication_id>/",
        views.public_partner_fact_check_detail,
        name="public_partner_fact_check_detail",
    ),
    path(
        "partners/<slug:slug>/follow/",
        views.toggle_public_partner_follow_view,
        name="public_partner_follow",
    ),
    path(
        "partners/<slug:slug>/",
        views.public_partner_detail,
        name="public_partner_detail",
    ),
    path("auth/my-claims/", views.my_claims),
    path("auth/send-verification/", views.send_verification_email),
    path("auth/verify-email/", views.verify_email),
    path("auth/password-reset/", views.request_password_reset, name="password_reset"),
    path(
        "auth/password-reset/confirm/",
        views.confirm_password_reset,
        name="password_reset_confirm",
    ),
    path(
        "auth/onboarding/complete/",
        views.complete_onboarding,
        name="complete_onboarding",
    ),
    # DashBoard URLs
    path("users/me/dashboard/", views.UserHubView.as_view(), name="user_hub"),
    path(
        "users/me/fact-checks/",
        views.UserFactCheckLibraryView.as_view(),
        name="user_fact_check_library",
    ),
    path(
        "claims/<uuid:claim_id>/toggle-save/",
        views.toggle_save_claim,
        name="toggle_save_claim",
    ),
    path(
        "accountability/organization/",
        views.organization_accountability,
        name="organization_accountability",
    ),
    path(
        "accountability/platform-safety/",
        views.platform_safety_accountability,
        name="platform_safety_accountability",
    ),
    path(
        "moderation/safety/account-enforcements/",
        community_account_enforcement_views.safety_account_enforcement_collection,
        name="safety_account_enforcement_collection",
    ),
    path(
        "moderation/safety/account-enforcements/<uuid:enforcement_id>/lift/",
        community_account_enforcement_views.safety_account_enforcement_lift,
        name="safety_account_enforcement_lift",
    ),
    path(
        "moderation/safety/account-enforcement-reviews/<uuid:review_id>/start/",
        community_account_enforcement_views.safety_account_enforcement_review_start,
        name="safety_account_enforcement_review_start",
    ),
    path(
        "moderation/safety/account-enforcement-reviews/<uuid:review_id>/resolve/",
        community_account_enforcement_views.safety_account_enforcement_review_resolve,
        name="safety_account_enforcement_review_resolve",
    ),
    path(
        "moderation/safety/cases/",
        views.safety_case_queue,
        name="safety_case_queue",
    ),
    path(
        "moderation/safety/cases/<uuid:case_id>/",
        views.safety_case_detail,
        name="safety_case_detail",
    ),
    path(
        "moderation/safety/cases/<uuid:case_id>/claim/",
        views.safety_case_claim,
        name="safety_case_claim",
    ),
    path(
        "moderation/safety/cases/<uuid:case_id>/release/",
        views.safety_case_release,
        name="safety_case_release",
    ),
    path(
        "moderation/safety/cases/<uuid:case_id>/action/",
        views.safety_case_action,
        name="safety_case_action",
    ),
    path(
        "moderation/safety/cases/<uuid:case_id>/account-enforcement/",
        community_account_enforcement_views.safety_case_account_enforcement,
        name="safety_case_account_enforcement",
    ),
    path(
        "moderation/safety/cases/<uuid:case_id>/reconsideration/resolve/",
        views.safety_case_reconsideration_resolve,
        name="safety_case_reconsideration_resolve",
    ),
    path(
        "moderation/evidence/cases/",
        views.evidence_case_queue,
        name="evidence_case_queue",
    ),
    path(
        "moderation/evidence/cases/<uuid:case_id>/",
        views.evidence_case_detail,
        name="evidence_case_detail",
    ),
    path(
        "moderation/evidence/cases/<uuid:case_id>/action/",
        views.evidence_case_action,
        name="evidence_case_action",
    ),
    path(
        "moderation/adjudication/cases/",
        views.adjudication_case_queue,
        name="adjudication_case_queue",
    ),
    path(
        "moderation/adjudication/cases/<uuid:case_id>/",
        views.adjudication_case_detail,
        name="adjudication_case_detail",
    ),
    path(
        "moderation/adjudication/cases/<uuid:case_id>/action/",
        views.adjudication_case_action,
        name="adjudication_case_action",
    ),
    # Partner verification intake
    path(
        "verification/claims/<uuid:claim_id>/intelligence/",
        views.verification_intelligence,
        name="verification_intelligence",
    ),
    path(
        "verification/intake/",
        views.verification_intake,
        name="verification_intake",
    ),
    path(
        "verification/investigations/<uuid:assignment_id>/",
        views.verification_investigation_detail,
        name="verification_investigation_detail",
    ),
    path(
        ("verification/assignments/<uuid:assignment_id>/claim/"),
        views.verification_assignment_claim,
        name="verification_assignment_claim",
    ),
    path(
        ("verification/assignments/<uuid:assignment_id>/release/"),
        views.verification_assignment_release,
        name="verification_assignment_release",
    ),
    path(
        "verification/workload/",
        views.verification_workload,
        name="verification_workload",
    ),
    path(
        "organizations/<uuid:organization_id>/verification-scope/",
        views.organization_verification_scope,
        name="organization_verification_scope",
    ),
    path(
        "organizations/<uuid:organization_id>/analytics/verification/",
        views.organization_verification_metrics,
        name="organization_verification_metrics",
    ),
    path(
        "organizations/" "<uuid:organization_id>/" "public-profile/",
        views.organization_public_profile,
        name="organization_public_profile",
    ),
    path(
        "organizations/" "<uuid:organization_id>/" "public-profile/logo/",
        views.organization_public_profile_logo,
        name="organization_public_profile_logo",
    ),
    path(
        "organizations/" "<uuid:organization_id>/members/",
        views.organization_members,
        name="organization_members",
    ),
    path(
        (
            "organizations/"
            "<uuid:organization_id>/"
            "members/"
            "<uuid:membership_id>/"
            "role/"
        ),
        views.organization_membership_role_update,
        name="organization_membership_role_update",
    ),
    path(
        (
            "organizations/"
            "<uuid:organization_id>/"
            "members/"
            "<uuid:membership_id>/"
            "suspend/"
        ),
        views.organization_membership_suspend,
        name="organization_membership_suspend",
    ),
    path(
        (
            "organizations/"
            "<uuid:organization_id>/"
            "members/"
            "<uuid:membership_id>/"
            "restore/"
        ),
        views.organization_membership_restore,
        name="organization_membership_restore",
    ),
    path(
        (
            "organizations/"
            "<uuid:organization_id>/"
            "members/"
            "<uuid:membership_id>/"
            "remove/"
        ),
        views.organization_membership_remove,
        name="organization_membership_remove",
    ),
    path(
        ("organizations/" "<uuid:organization_id>/" "invitations/"),
        views.organization_invitations,
        name="organization_invitations",
    ),
    path(
        (
            "organizations/"
            "<uuid:organization_id>/"
            "invitations/"
            "<uuid:invitation_id>/"
            "resend/"
        ),
        views.organization_invitation_resend,
        name="organization_invitation_resend",
    ),
    path(
        (
            "organizations/"
            "<uuid:organization_id>/"
            "invitations/"
            "<uuid:invitation_id>/"
            "cancel/"
        ),
        views.organization_invitation_cancel,
        name="organization_invitation_cancel",
    ),
    path(
        "moderation/claims/" "<uuid:claim_id>/" "fact-checks/draft/",
        views.fact_check_draft_create,
        name=("moderation_fact_check_" "draft_create"),
    ),
    path(
        "moderation/publications/work-items/",
        views.publication_work_item_queue,
        name="publication_work_item_queue",
    ),
    path(
        (
            "moderation/publications/work-items/"
            "<str:resource_type>/<uuid:resource_id>/"
        ),
        views.publication_work_item_detail,
        name="publication_work_item_detail",
    ),
    path(
        "moderation/publications/library/",
        views.organization_publication_library,
        name="organization_publication_library",
    ),
    path(
        "moderation/publications/library/<uuid:fact_check_id>/",
        views.organization_publication_detail,
        name="organization_publication_detail",
    ),
    path(
        "moderation/publications/factual-corrections/",
        views.factual_correction_collection,
        name="factual_correction_collection",
    ),
    path(
        "moderation/publications/factual-corrections/<uuid:request_id>/",
        views.factual_correction_detail,
        name="factual_correction_detail",
    ),
    path(
        (
            "moderation/publications/<uuid:predecessor_id>/"
            "factual-corrections/request/"
        ),
        views.factual_correction_request_create,
        name="factual_correction_request_create",
    ),
    path(
        (
            "moderation/publications/factual-corrections/"
            "<uuid:request_id>/evidence/<uuid:evidence_id>/review/"
        ),
        views.factual_correction_evidence_review,
        name="factual_correction_evidence_review",
    ),
    path(
        (
            "moderation/publications/factual-corrections/"
            "<uuid:request_id>/proposal/"
        ),
        views.factual_correction_proposal_save,
        name="factual_correction_proposal_save",
    ),
    path(
        (
            "moderation/publications/factual-corrections/"
            "<uuid:request_id>/proposal/prepare/"
        ),
        views.factual_correction_proposal_prepare,
        name="factual_correction_proposal_prepare",
    ),
    path(
        (
            "moderation/publications/factual-corrections/"
            "<uuid:request_id>/publish/"
        ),
        views.factual_correction_publish,
        name="factual_correction_publish",
    ),
    path(
        (
            "moderation/publications/factual-corrections/"
            "<uuid:request_id>/cancel/"
        ),
        views.factual_correction_cancel,
        name="factual_correction_cancel",
    ),
    path(
        (
            "moderation/publications/<uuid:predecessor_id>/"
            "editorial-revisions/draft/"
        ),
        views.editorial_revision_draft_create,
        name="editorial_revision_draft_create",
    ),
    path(
        (
            "moderation/publications/editorial-revisions/"
            "<uuid:revision_id>/draft/"
        ),
        views.editorial_revision_draft_update,
        name="editorial_revision_draft_update",
    ),
    path(
        (
            "moderation/publications/editorial-revisions/"
            "<uuid:revision_id>/submit/"
        ),
        views.editorial_revision_submit,
        name="editorial_revision_submit",
    ),
    path(
        (
            "moderation/publications/editorial-revisions/"
            "<uuid:revision_id>/return-for-rework/"
        ),
        views.editorial_revision_return_for_rework,
        name="editorial_revision_return_for_rework",
    ),
    path(
        (
            "moderation/publications/editorial-revisions/"
            "<uuid:revision_id>/abandon/"
        ),
        views.editorial_revision_abandon,
        name="editorial_revision_abandon",
    ),
    path(
        (
            "moderation/publications/editorial-revisions/"
            "<uuid:revision_id>/publish/"
        ),
        views.editorial_revision_publish,
        name="editorial_revision_publish",
    ),
    path(
        "moderation/fact-checks/" "<uuid:fact_check_id>/draft/",
        views.fact_check_draft_update,
        name=("moderation_fact_check_" "draft_update"),
    ),
    path(
        "moderation/fact-checks/" "<uuid:fact_check_id>/submit/",
        views.fact_check_submit,
        name=("moderation_fact_check_submit"),
    ),
    path(
        "moderation/fact-checks/" "<uuid:fact_check_id>/publish/",
        views.fact_check_publish,
        name=("moderation_fact_check_publish"),
    ),
    path(
        "moderation/fact-checks/" "<uuid:fact_check_id>/return-for-rework/",
        views.fact_check_return_for_rework,
        name="moderation_fact_check_return_for_rework",
    ),
    path(
        "moderation/fact-checks/" "<uuid:fact_check_id>/abandon/",
        views.fact_check_abandon,
        name="moderation_fact_check_abandon",
    ),
    path(
        ("organization-invitations/" "<str:token>/"),
        views.organization_invitation_detail,
        name="organization_invitation_detail",
    ),
    path(
        ("organization-invitations/" "<str:token>/" "accept/"),
        views.organization_invitation_accept,
        name="organization_invitation_accept",
    ),
    # GoogleLogin URL
    path("auth/google/", views.GoogleLogin.as_view(), name="google_login"),
]

router = DefaultRouter()
router.register(r"threads", views.ThreadViewSet, basename="thread")
router.register(r"claims", views.ClaimViewSet, basename="claim")
router.register(r"evidence", views.EvidenceSubmissionViewSet, basename="evidence")
router.register(r"votes", views.VoteViewSet, basename="vote")
router.register(r"comments", views.ThreadCommentViewSet, basename="comment")
router.register(r"community-reports", views.CommunityReportViewSet, basename="community-report")
# Temporary compatibility alias for the existing thread-report client/tests.
router.register(r"thread-flags", views.CommunityReportViewSet, basename="thread-flag")

urlpatterns += router.urls
