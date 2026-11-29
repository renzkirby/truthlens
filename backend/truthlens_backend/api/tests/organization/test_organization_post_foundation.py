from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from unittest.mock import patch

from api.community_access_permissions import CommunityContributionRestrictedError
from api.models import Claim, Organization, OrganizationMembership, OrganizationPost, OfficialFactCheck, Thread, VerificationAssignment
from api.organization_service import PartnerCapability, has_capability, get_workspace_access_context
from api.organization_post_service import (
    OrganizationPostAuthorizationError, OrganizationPostConflict,
    create_draft, update_draft, publish_draft, discard_draft, public_organization_posts,
)
from api.rich_text_schema import plain_text_to_rich_text


class OrganizationPostFoundationTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(
            name="Media literacy partner", slug="media-literacy-test",
            verification_status=Organization.VerificationStatus.VERIFIED,
            partner_status=Organization.PartnerStatus.ACTIVE,
            public_profile_enabled=True,
        )
        self.users = {}
        for role in (
            OrganizationMembership.Role.ADMIN, OrganizationMembership.Role.LEAD_VERIFIER,
            OrganizationMembership.Role.VERIFICATION_REVIEWER, OrganizationMembership.Role.RESEARCHER,
        ):
            user = User.objects.create_user(username=role.lower())
            OrganizationMembership.objects.create(
                user=user, organization=self.org, role=role, status=OrganizationMembership.Status.ACTIVE,
            )
            self.users[role] = user
        self.admin = self.users[OrganizationMembership.Role.ADMIN]
        self.researcher = self.users[OrganizationMembership.Role.RESEARCHER]

    def draft(self, actor=None, **changes):
        return create_draft(
            organization_id=self.org.pk, actor=actor or self.researcher,
            content_type=OrganizationPost.ContentType.POST,
            changes={"body_rich": plain_text_to_rich_text("Media literacy workshop"), **changes},
        )

    def publish(self, post, actor=None, **kwargs):
        return publish_draft(
            organization_id=self.org.pk, actor=actor or self.researcher,
            post_id=post.pk, expected_revision=post.revision, **kwargs,
        )

    def test_all_four_roles_can_publish_without_fact_check_authority_changes(self):
        before = [model.objects.count() for model in (Claim, Thread, VerificationAssignment, OfficialFactCheck)]
        for role, user in self.users.items():
            with self.subTest(role=role):
                post = self.publish(self.draft(user), user)
                self.assertEqual(post.published_by, user)
                self.assertEqual(post.organization, self.org)
                self.assertTrue(public_organization_posts().filter(pk=post.pk).exists())
                self.assertEqual(
                    has_capability(user, PartnerCapability.PUBLISH_FACT_CHECK, organization=self.org),
                    role in (OrganizationMembership.Role.ADMIN, OrganizationMembership.Role.LEAD_VERIFIER),
                )
                context = get_workspace_access_context(user)
                self.assertNotIn(PartnerCapability.PUBLISH_ORGANIZATION_POST, context["memberships"][0]["capabilities"])
        self.assertEqual(before, [model.objects.count() for model in (Claim, Thread, VerificationAssignment, OfficialFactCheck)])

    def test_shared_draft_and_optimistic_version(self):
        draft = self.draft()
        self.assertFalse(public_organization_posts().filter(pk=draft.pk).exists())
        changed = update_draft(
            organization_id=self.org.pk, post_id=draft.pk, actor=self.admin,
            expected_revision=draft.revision, changes={"body_rich": plain_text_to_rich_text("Updated")},
        )
        self.assertEqual(changed.created_by, self.researcher)
        self.assertEqual(changed.updated_by, self.admin)
        with self.assertRaises(OrganizationPostConflict):
            self.publish(draft)
        published = self.publish(changed, self.admin)
        self.assertEqual(published.published_by, self.admin)
        self.assertEqual(published.created_by, self.researcher)
        with self.assertRaises(OrganizationPostConflict):
            self.publish(published)

    def test_private_profile_allows_drafts_but_not_publication(self):
        self.org.public_profile_enabled = False
        self.org.save(update_fields=["public_profile_enabled"])
        draft = self.draft()
        with self.assertRaises(OrganizationPostAuthorizationError):
            self.publish(draft)
        self.assertFalse(public_organization_posts().exists())
        self.org.public_profile_enabled = True
        self.org.save(update_fields=["public_profile_enabled"])
        published = self.publish(draft)
        self.org.partner_status = Organization.PartnerStatus.SUSPENDED
        self.org.save(update_fields=["partner_status"])
        self.assertFalse(public_organization_posts().filter(pk=published.pk).exists())
        with self.assertRaises(OrganizationPostAuthorizationError):
            self.draft()

    def test_nonmember_and_restricted_member_cannot_create(self):
        outsider = User.objects.create_user(username="outsider")
        with self.assertRaises(OrganizationPostAuthorizationError):
            self.draft(outsider)
        with patch("api.organization_post_service.ensure_can_start_community_contribution",
                   side_effect=CommunityContributionRestrictedError({"detail": "Restricted"})):
            with self.assertRaises(CommunityContributionRestrictedError):
                self.draft()

    def test_incomplete_article_draft_and_republication_rights(self):
        draft = create_draft(
            organization_id=self.org.pk, actor=self.researcher,
            content_type=OrganizationPost.ContentType.ARTICLE, changes={},
        )
        with self.assertRaises(ValidationError):
            self.publish(draft)
        draft = update_draft(
            organization_id=self.org.pk, actor=self.admin, post_id=draft.pk,
            expected_revision=draft.revision, changes={
                "title": "Checking sources", "body_rich": plain_text_to_rich_text("Check the original source."),
                "article_origin": "REPUBLISHED", "republication_mode": "FULL",
                "original_source_url": "https://example.com/article",
            },
        )
        with self.assertRaises(ValidationError):
            self.publish(draft)
        published = self.publish(draft, rights_confirmed=True)
        self.assertIsNotNone(published.rights_confirmed_at)
        self.assertEqual(published.rights_confirmed_by, self.researcher)

    def test_client_cannot_inject_audit_or_plain_text_fields(self):
        for changes in ({"published_at": "now"}, {"body": "Forged"}, {"organization_id": self.org.pk}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                self.draft(**changes)

    def test_withdrawal_and_safety_removal_independently_hide_published_content(self):
        from django.utils import timezone
        post = self.publish(self.draft())
        for field in ("withdrawn_at", "safety_removed_at"):
            OrganizationPost.objects.filter(pk=post.pk).update(**{field: timezone.now()})
            self.assertFalse(public_organization_posts().filter(pk=post.pk).exists())
            OrganizationPost.objects.filter(pk=post.pk).update(**{field: None})
        self.assertTrue(public_organization_posts().filter(pk=post.pk).exists())

    def test_only_creator_or_admin_can_discard_shared_draft(self):
        post = self.draft()
        lead = self.users[OrganizationMembership.Role.LEAD_VERIFIER]
        kwargs = {"organization_id": self.org.pk, "post_id": post.pk, "expected_revision": post.revision}
        with self.assertRaises(OrganizationPostAuthorizationError):
            discard_draft(actor=lead, **kwargs)
        discard_draft(actor=self.admin, **kwargs)
        self.assertFalse(OrganizationPost.objects.filter(pk=post.pk).exists())
