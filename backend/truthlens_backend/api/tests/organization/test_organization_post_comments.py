from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from api.community_access_permissions import CommunityContributionRestrictedError
from api.models import Organization, OrganizationMembership, OrganizationPostComment, ThreadComment
from api.organization_post_service import create_draft, publish_draft, OrganizationPostAuthorizationError, OrganizationPostConflict
from api.organization_post_comment_service import (
    create_post_comment, edit_post_comment, withdraw_post_comment,
    public_comment_rows, project_public_comment,
)
from api.rich_text_schema import plain_text_to_rich_text


class OrganizationPostCommentTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(
            name="Comment Partner", slug="comment-partner",
            verification_status="VERIFIED", partner_status="ACTIVE", public_profile_enabled=True,
        )
        self.admin = User.objects.create_user(username="publisher")
        OrganizationMembership.objects.create(
            organization=self.org, user=self.admin, status="ACTIVE",
            role=OrganizationMembership.Role.ADMIN,
        )
        self.reader = User.objects.create_user(username="reader")
        self.other = User.objects.create_user(username="other-reader")
        self.post = self.publication()

    def draft(self):
        return create_draft(organization_id=self.org.pk, actor=self.admin, content_type="POST",
                            changes={"body_rich": plain_text_to_rich_text("Check your sources.")})

    def publication(self):
        draft = self.draft()
        return publish_draft(organization_id=self.org.pk, post_id=draft.pk, actor=self.admin,
                             expected_revision=draft.revision)

    def create(self, *, post=None, actor=None, parent_id=None, content="Helpful information."):
        return create_post_comment(organization_id=self.org.pk, post_id=(post or self.post).pk,
                                   actor=actor or self.reader, parent_id=parent_id,
                                   comment_rich=plain_text_to_rich_text(content))

    def kwargs(self, comment, actor=None):
        return dict(organization_id=self.org.pk, post_id=comment.post_id, comment_id=comment.pk,
                    actor=actor or self.reader, expected_revision=comment.revision)

    def test_personal_comment_and_reply_are_separate_from_claim_discussions(self):
        previous = ThreadComment.objects.count()
        comment = self.create()
        reply = self.create(actor=self.admin, parent_id=comment.pk)
        self.assertEqual(comment.commenter, self.reader)
        self.assertEqual(reply.parent, comment)
        self.assertEqual(ThreadComment.objects.count(), previous)
        rows = list(public_comment_rows(organization_id=self.org.pk, post_id=self.post.pk))
        self.assertEqual([item.pk for item in rows], [comment.pk, reply.pk])
        self.assertEqual(project_public_comment(rows[0])["commenter"], {"username": "reader"})

    def test_cross_post_and_nested_reply_rejected(self):
        root = self.create()
        another = self.publication()
        with self.assertRaises(OrganizationPostConflict):
            self.create(post=another, parent_id=root.pk)
        reply = self.create(parent_id=root.pk)
        with self.assertRaises(ValidationError):
            self.create(parent_id=reply.pk)

    def test_comment_owner_and_revision(self):
        comment = self.create()
        with self.assertRaises(OrganizationPostAuthorizationError):
            edit_post_comment(**self.kwargs(comment, self.admin), comment_rich=plain_text_to_rich_text("No"))
        edited = edit_post_comment(**self.kwargs(comment), comment_rich=plain_text_to_rich_text("Updated"))
        self.assertEqual(edited.comment_text, "Updated")
        self.assertIsNotNone(edited.edited_at)
        with self.assertRaises(OrganizationPostConflict):
            edit_post_comment(**self.kwargs(comment), comment_rich=plain_text_to_rich_text("Stale"))

    def test_draft_hidden_post_and_invalid_content(self):
        with self.assertRaises(OrganizationPostConflict):
            self.create(post=self.draft())
        with self.assertRaises(ValidationError):
            self.create(content=" ")
        self.org.public_profile_enabled = False
        self.org.save(update_fields=["public_profile_enabled"])
        with self.assertRaises(OrganizationPostConflict):
            self.create()
        self.assertFalse(public_comment_rows(organization_id=self.org.pk, post_id=self.post.pk).exists())

    def test_restriction_blocks_contribution_but_not_withdrawal(self):
        comment = self.create()
        with patch("api.organization_post_comment_service.ensure_can_start_community_contribution",
                   side_effect=CommunityContributionRestrictedError({"detail": "Restricted"})):
            with self.assertRaises(CommunityContributionRestrictedError):
                self.create()
            with self.assertRaises(CommunityContributionRestrictedError):
                edit_post_comment(**self.kwargs(comment), comment_rich=plain_text_to_rich_text("No"))
            withdrawn = withdraw_post_comment(**self.kwargs(comment))
        self.assertIsNotNone(withdrawn.withdrawn_at)
        self.assertTrue(OrganizationPostComment.objects.filter(pk=comment.pk).exists())

    def test_withdrawn_and_removed_comments_are_redacted_not_deleted(self):
        root = self.create(content="Private removed text")
        reply = self.create(actor=self.other, parent_id=root.pk)
        withdrawn = withdraw_post_comment(**self.kwargs(root))
        payload = project_public_comment(withdrawn)
        self.assertEqual(payload["comment_text"], "")
        self.assertIsNone(payload["comment_rich"])
        self.assertIsNone(payload["commenter"])
        self.assertTrue(payload["unavailable"])
        self.assertEqual(project_public_comment(reply)["parent_id"], str(root.pk))
        with self.assertRaises(OrganizationPostConflict):
            self.create(parent_id=root.pk)
        OrganizationPostComment.objects.filter(pk=reply.pk).update(safety_removed_at=timezone.now())
        reply.refresh_from_db()
        self.assertIsNone(project_public_comment(reply)["comment_rich"])
        with self.assertRaises(OrganizationPostConflict):
            edit_post_comment(**self.kwargs(reply, self.other), comment_rich=plain_text_to_rich_text("No"))

    def test_context_and_ownership_cannot_be_reassigned(self):
        comment = self.create()
        comment.commenter = self.admin
        with self.assertRaises(ValidationError):
            comment.save()
        comment.refresh_from_db()
        comment.post = self.publication()
        with self.assertRaises(ValidationError):
            comment.save()
