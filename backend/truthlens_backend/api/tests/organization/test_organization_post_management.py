from io import BytesIO
from unittest.mock import Mock, patch
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from PIL import Image

from api.models import Organization, OrganizationMembership, OrganizationPost
from api.organization_post_service import (
    create_draft, publish_draft, edit_publication, withdraw_publication, discard_draft,
    OrganizationPostConflict, OrganizationPostAuthorizationError,
    public_organization_posts,
)
from api.organization_post_media_service import (
    normalize_post_image, replace_post_image, remove_post_image,
    read_public_post_image, read_draft_post_image, PrivatePostImageStorage,
    OrganizationPostMediaError,
)
from api.rich_text_schema import plain_text_to_rich_text


def png():
    output = BytesIO()
    Image.new("RGB", (64, 32), "white").save(output, "PNG")
    output.seek(0)
    return output


class MemoryStorage:
    def __init__(self):
        self.data = {}
        self.deleted = []

    def upload(self, key, content):
        self.data[key] = content

    def download(self, key):
        return self.data[key]

    def delete(self, key):
        self.deleted.append(key)
        self.data.pop(key, None)


class OrganizationPostManagementTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(
            name="Partner", slug="post-media-partner",
            verification_status="VERIFIED", partner_status="ACTIVE",
            public_profile_enabled=True,
        )
        self.admin = self.member("admin", OrganizationMembership.Role.ADMIN)
        self.creator = self.member("creator", OrganizationMembership.Role.RESEARCHER)
        self.publisher = self.member("publisher", OrganizationMembership.Role.LEAD_VERIFIER)
        self.outsider = User.objects.create_user(username="outsider")
        self.storage = MemoryStorage()

    def member(self, username, role):
        user = User.objects.create_user(username=username)
        OrganizationMembership.objects.create(
            organization=self.org, user=user, role=role, status="ACTIVE",
        )
        return user

    def draft(self):
        return create_draft(organization_id=self.org.pk, actor=self.creator, content_type="POST",
                            changes={"body_rich": plain_text_to_rich_text("Media literacy")})

    def publish(self, post):
        return publish_draft(organization_id=self.org.pk, post_id=post.pk, actor=self.publisher,
                             expected_revision=post.revision)

    def kwargs(self, post, actor):
        return dict(organization_id=self.org.pk, post_id=post.pk, actor=actor, expected_revision=post.revision)

    def attach(self, post, actor=None):
        return replace_post_image(**self.kwargs(post, actor or self.creator), uploaded_file=png(),
                                  alt="Workshop poster", rights_confirmed=True, storage=self.storage)

    def test_draft_image_private_and_public_after_publish(self):
        draft = self.attach(self.draft())
        query = dict(organization_id=self.org.pk, post_id=draft.pk, storage=self.storage)
        self.assertTrue(read_draft_post_image(**query, actor=self.admin).startswith(b"\x89PNG"))
        with self.assertRaises(OrganizationPostAuthorizationError):
            read_draft_post_image(**query, actor=self.outsider)
        with self.assertRaises(OrganizationPostConflict):
            read_public_post_image(**query)
        published = self.publish(draft)
        self.assertTrue(read_public_post_image(**query).startswith(b"\x89PNG"))
        withdraw_publication(**self.kwargs(published, self.publisher))
        with self.assertRaises(OrganizationPostConflict):
            read_public_post_image(**query)
        self.assertIn(draft.image_object_key, self.storage.data)

    def test_replace_and_remove_cleanup_only_after_commit(self):
        original = self.attach(self.draft())
        old_key = original.image_object_key
        with self.captureOnCommitCallbacks(execute=True):
            changed = self.attach(original, self.admin)
            self.assertIn(old_key, self.storage.data)
        self.assertNotIn(old_key, self.storage.data)
        with self.captureOnCommitCallbacks(execute=True):
            removed = remove_post_image(**self.kwargs(changed, self.creator), storage=self.storage)
        self.assertEqual(removed.image_object_key, "")
        self.assertNotIn(changed.image_object_key, self.storage.data)

    def test_invalid_images_and_rights_rejected_without_upload(self):
        with self.assertRaises(ValidationError):
            normalize_post_image(BytesIO(b"<svg/>"))
        with self.assertRaises(ValidationError):
            normalize_post_image(BytesIO(b"x" * (5 * 1024 * 1024 + 1)))
        post = self.draft()
        with self.assertRaises(ValidationError):
            replace_post_image(**self.kwargs(post, self.creator), uploaded_file=png(), alt="x" * 501, rights_confirmed=True, storage=self.storage)
        with self.assertRaises(ValidationError):
            replace_post_image(**self.kwargs(post, self.creator), uploaded_file=png(), alt="Poster", storage=self.storage)
        self.assertFalse(self.storage.data)

    def test_optional_image_description_persists_and_publishes(self):
        draft = replace_post_image(**self.kwargs(self.draft(), self.creator), uploaded_file=png(), rights_confirmed=True, storage=self.storage)
        draft.refresh_from_db()
        self.assertEqual(draft.image_alt, "")
        self.assertTrue(draft.image_object_key)
        published = self.publish(draft)
        self.assertTrue(read_public_post_image(organization_id=self.org.pk, post_id=published.pk, storage=self.storage).startswith(b"\x89PNG"))

    def test_published_management_uses_actual_publisher_or_admin(self):
        published = self.publish(self.draft())
        changes = {"body_rich": plain_text_to_rich_text("Updated information")}
        with self.assertRaises(OrganizationPostAuthorizationError):
            edit_publication(**self.kwargs(published, self.creator), changes=changes)
        updated = edit_publication(**self.kwargs(published, self.admin), changes=changes)
        self.assertEqual(updated.published_at, published.published_at)
        self.assertEqual(updated.published_by, self.publisher)
        self.assertEqual(updated.updated_by, self.admin)
        self.assertIsNotNone(updated.edited_after_publication_at)
        with self.assertRaises(OrganizationPostConflict):
            edit_publication(**self.kwargs(published, self.publisher), changes=changes)
        withdrawn = withdraw_publication(**self.kwargs(updated, self.publisher))
        self.assertFalse(public_organization_posts().filter(pk=withdrawn.pk).exists())
        self.assertTrue(OrganizationPost.objects.filter(pk=withdrawn.pk).exists())

    def test_safety_and_partner_visibility_gate_media(self):
        published = self.publish(self.attach(self.draft()))
        query = dict(organization_id=self.org.pk, post_id=published.pk, storage=self.storage)
        OrganizationPost.objects.filter(pk=published.pk).update(safety_removed_at=timezone.now())
        with self.assertRaises(OrganizationPostConflict):
            read_public_post_image(**query)
        with self.assertRaises(OrganizationPostConflict):
            edit_publication(**self.kwargs(published, self.publisher), changes={})
        OrganizationPost.objects.filter(pk=published.pk).update(safety_removed_at=None)
        self.org.public_profile_enabled = False
        self.org.save(update_fields=["public_profile_enabled"])
        with self.assertRaises(OrganizationPostConflict):
            read_public_post_image(**query)

    @patch("api.organization_post_media_service.create_client")
    @patch.dict("os.environ", {"SUPABASE_URL": "https://example.com", "SUPABASE_SERVICE_KEY": "test"})
    def test_public_or_unknown_bucket_fails_closed(self, create_client):
        for value in (True, None):
            create_client.return_value.storage.get_bucket.return_value = Mock(public=value)
            with self.assertRaises(OrganizationPostMediaError):
                PrivatePostImageStorage()

    def test_cross_organization_image_lookup_rejected(self):
        draft = self.attach(self.draft())
        other = Organization.objects.create(name="Other", slug="other-media-partner",
                                            verification_status="VERIFIED", partner_status="ACTIVE", public_profile_enabled=True)
        with self.assertRaises(OrganizationPostAuthorizationError):
            read_draft_post_image(organization_id=other.pk, post_id=draft.pk, actor=self.creator, storage=self.storage)


    @patch("api.organization_post_media_service.normalize_post_image")
    def test_unauthorized_image_upload_rejected_before_decode(self, normalize):
        draft = self.draft()
        with self.assertRaises(OrganizationPostAuthorizationError):
            self.attach(draft, self.outsider)
        normalize.assert_not_called()
        self.assertFalse(self.storage.data)

    def test_upload_revision_race_preserves_old_object(self):
        original = self.attach(self.draft())
        old_key = original.image_object_key
        upload = self.storage.upload

        def concurrent_edit(key, content):
            upload(key, content)
            OrganizationPost.objects.filter(pk=original.pk).update(revision=original.revision + 1)

        with patch.object(self.storage, "upload", side_effect=concurrent_edit):
            with self.assertRaises(OrganizationPostConflict):
                self.attach(original)
        original.refresh_from_db()
        self.assertEqual(original.image_object_key, old_key)
        self.assertEqual(set(self.storage.data), {old_key})
        self.assertEqual(len(self.storage.deleted), 1)

    def test_draft_image_rechecks_membership_after_download(self):
        draft = self.attach(self.draft())
        download = self.storage.download

        def membership_revoked(key):
            data = download(key)
            OrganizationMembership.objects.filter(organization=self.org, user=self.admin).update(status="LEFT")
            return data

        with patch.object(self.storage, "download", side_effect=membership_revoked):
            with self.assertRaises(OrganizationPostAuthorizationError):
                read_draft_post_image(organization_id=self.org.pk, post_id=draft.pk, actor=self.admin, storage=self.storage)

    def test_discard_does_not_clean_up_an_out_of_scope_image_key(self):
        draft = self.attach(self.draft())
        other = self.attach(self.draft())
        OrganizationPost.objects.filter(pk=draft.pk).update(image_object_key=other.image_object_key)
        with patch("api.organization_post_media_service.schedule_image_cleanup") as cleanup:
            discard_draft(**self.kwargs(draft, self.creator))
        cleanup.assert_not_called()
        self.assertIn(other.image_object_key, self.storage.data)
        self.assertFalse(OrganizationPost.objects.filter(pk=draft.pk).exists())
