from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Claim, CommunityReport, Organization, OrganizationMembership, OrganizationPost, Thread
from api.rich_text_schema import plain_text_to_rich_text
from api.organization_partnership_policy import organization_has_prior_partner_work, get_organization_admin_onboarding_policy


class PartnerPublishingApiTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Media Partner", slug="api-media-partner",
            verification_status="VERIFIED", partner_status="ACTIVE", public_profile_enabled=True)
        self.member = User.objects.create_user(username="api-publisher")
        self.reader = User.objects.create_user(username="api-reader")
        OrganizationMembership.objects.create(user=self.member, organization=self.org, role="RESEARCHER", status="ACTIVE")
        self.client = APIClient()
        self.client.force_authenticate(self.member)
        self.collection = reverse("manage_partner_posts", args=[self.org.pk])

    def draft(self, text="Public information"):
        response = self.client.post(self.collection, {"content_type":"POST", "body_rich":plain_text_to_rich_text(text)}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def publish(self, draft):
        response = self.client.post(reverse("publish_partner_post", args=[self.org.pk,draft["id"]]), {"expected_revision":draft["revision"]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_publishing_available_without_feature_settings(self):
        response = self.client.get(self.collection)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"], [])
        self.assertEqual(response.data["organization"]["id"], str(self.org.pk))
        self.assertTrue(response.data["can_create"])
        self.assertTrue(response.data["public_profile_available"])
        self.org.public_profile_enabled = False
        self.org.save(update_fields=["public_profile_enabled"])
        private = self.client.get(self.collection)
        self.assertTrue(private.data["can_create"])
        self.assertFalse(private.data["public_profile_available"])
        self.assertIn("no-store", response["Cache-Control"])
        feed = self.client.get(reverse("mixed_community_feed"))
        self.assertEqual(feed.status_code, 200)
        self.assertEqual(feed.data["results"], [])
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(self.collection).status_code, (401, 403))
        self.assertIn(self.client.get(reverse("mixed_community_feed")).status_code, (401, 403))

    def test_shared_draft_privacy_public_projection_and_withdrawal(self):
        draft = self.draft("Private draft")
        detail = reverse("partner_post_detail", args=[draft["id"]])
        management = reverse("manage_partner_post", args=[self.org.pk,draft["id"]])
        hidden = self.client.get(detail)
        self.assertEqual(hidden.status_code, 404)
        self.assertIn("no-store", hidden["Cache-Control"])
        self.client.force_authenticate(self.reader)
        denied = self.client.get(management)
        self.assertEqual(denied.status_code, 403)
        self.assertIn("no-store", denied["Cache-Control"])
        self.client.force_authenticate(self.member)
        self.publish(draft)
        self.client.force_authenticate(None)
        response = self.client.get(detail)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["body"], "Private draft")
        self.assertNotIn("created_by", response.data)
        self.assertNotIn("image_object_key", response.data)
        self.assertIn("no-store", response["Cache-Control"])
        self.client.force_authenticate(self.member)
        current = self.client.get(management).data
        self.assertEqual(self.client.delete(management, {"expected_revision":current["revision"]}, format="json").status_code, 204)
        self.assertEqual(self.client.get(detail).status_code, 404)

    def test_invalid_input_and_stale_revision(self):
        self.assertEqual(self.client.post(self.collection, {"content_type":"POST","published_at":"now"}, format="json").status_code, 400)
        draft = self.draft()
        url = reverse("manage_partner_post", args=[self.org.pk,draft["id"]])
        payload = {"expected_revision":draft["revision"],"body_rich":plain_text_to_rich_text("Updated")}
        self.assertEqual(self.client.patch(url, payload, format="json").status_code, 200)
        self.assertEqual(self.client.patch(url, payload, format="json").status_code, 409)

    def test_comments_and_reporting(self):
        post = self.publish(self.draft())
        self.client.force_authenticate(self.reader)
        url = reverse("partner_post_comments", args=[post["id"]])
        response = self.client.post(url, {"comment_rich":plain_text_to_rich_text("Reader comment")}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.client.get(url).data["results"][0]["comment_text"], "Reader comment")
        report_url = reverse("partner_post_report", args=[post["id"]])
        self.assertEqual(self.client.post(report_url, {"reason":"SPAM"}, format="json").status_code, 201)
        self.assertEqual(self.client.post(report_url, {"reason":"SPAM"}, format="json").status_code, 409)
        self.assertEqual(CommunityReport.objects.filter(target_type="PARTNER_POST").count(), 1)
        legacy = self.client.get(reverse("community-report-list")).data
        self.assertEqual(legacy["results"] if isinstance(legacy, dict) else legacy, [])

    def test_hidden_organization_and_media(self):
        post = self.publish(self.draft())
        self.org.public_profile_enabled = False
        self.org.save(update_fields=["public_profile_enabled"])
        for name in ("partner_post_detail","partner_post_comments","partner_post_image"):
            self.assertEqual(self.client.get(reverse(name,args=[post["id"]])).status_code, 404)
        self.assertEqual(self.client.get(reverse("public_partner_posts",args=[self.org.slug])).status_code, 404)

    def test_mixed_feed_tied_timestamps_and_filters(self):
        published = self.publish(self.draft("Needle partner"))
        hidden = self.draft("Needle private")
        now = timezone.now()
        OrganizationPost.objects.filter(pk=published["id"]).update(published_at=now)
        for index in range(22):
            claim = Claim.objects.create(claim_type="TEXT", context_text="Needle claim")
            thread = Thread.objects.create(claim=claim, author=self.reader, caption=f"Needle {index}", status=Thread.Status.OPEN)
            Thread.objects.filter(pk=thread.pk).update(created_at=now)
        url = reverse("mixed_community_feed")
        for sort in ("newest", "oldest"):
            first = self.client.get(url, {"sort":sort,"search":"Needle"})
            self.assertEqual(first.status_code, 200, first.data)
            self.assertEqual(len(first.data["results"]), 20)
            next_url = urlsplit(first.data["next"])
            second = self.client.get(next_url.path + "?" + next_url.query)
            self.assertEqual(second.status_code, 200, second.data)
            ids = [row["id"] for row in first.data["results"] + second.data["results"]]
            self.assertEqual(len(ids), 23)
            self.assertEqual(len(set(ids)), 23)
            self.assertIn(published["id"], ids)
            self.assertNotIn(hidden["id"], ids)
        posts = self.client.get(url, {"content_type":"partner_posts"})
        self.assertEqual([row["id"] for row in posts.data["results"]], [published["id"]])
        discussions = self.client.get(url, {"claim_type":"TEXT"})
        self.assertTrue(all(row["item_type"] == "THREAD" for row in discussions.data["results"]))
        self.assertEqual(self.client.get(url, {"content_type":"partner_posts","claim_type":"TEXT"}).status_code,400)


    def test_non_object_input_is_a_validation_error(self):
        for payload in ([{"content_type": "POST"}], ["POST"], 7):
            with self.subTest(payload=payload):
                response = self.client.post(self.collection, payload, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("no-store", response["Cache-Control"])
        self.assertFalse(OrganizationPost.objects.filter(organization=self.org).exists())

    def test_public_comment_count_excludes_withdrawn_and_staff_comments(self):
        post = self.publish(self.draft())
        self.client.force_authenticate(self.reader)
        url = reverse("partner_post_comments", args=[post["id"]])
        for message in ("Visible comment", "Withdrawn comment", "Future staff comment"):
            result = self.client.post(url, {"comment_rich": plain_text_to_rich_text(message)}, format="json")
            self.assertEqual(result.status_code, 201, result.data)
        from api.models import OrganizationPostComment
        OrganizationPostComment.objects.filter(post_id=post["id"], comment_text="Withdrawn comment").update(withdrawn_at=timezone.now())
        staff = User.objects.create_superuser(username="former-reader", email="staff@example.com", password="test")
        OrganizationPostComment.objects.filter(post_id=post["id"], comment_text="Future staff comment").update(commenter=staff)
        detail = self.client.get(reverse("partner_post_detail", args=[post["id"]]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["comment_count"], 1)
        feed = self.client.get(reverse("mixed_community_feed"), {"content_type": "partner_posts"})
        self.assertEqual(feed.status_code, 200)
        self.assertEqual(feed.data["results"][0]["content"]["comment_count"], 1)

    def test_published_partner_work_requires_governed_retirement(self):
        draft = self.draft()
        self.assertFalse(organization_has_prior_partner_work(self.org))
        post = self.publish(draft)
        self.assertTrue(organization_has_prior_partner_work(self.org))
        self.org.partner_status = Organization.PartnerStatus.NONE
        self.org.save(update_fields=["partner_status"])
        self.assertEqual(get_organization_admin_onboarding_policy(self.org)["code"], "RETIREMENT_REQUIRED")
        OrganizationPost.objects.filter(pk=post["id"]).update(withdrawn_at=timezone.now())
        self.assertTrue(organization_has_prior_partner_work(self.org))

    def test_direct_management_shortcuts_use_existing_authority_and_revision(self):
        post = self.publish(self.draft())
        url = reverse("manage_partner_post", args=[self.org.pk, post["id"]])
        public = reverse("partner_post_detail", args=[post["id"]])
        owner = self.client.get(url).data
        self.assertTrue(owner["can_edit"])
        self.assertTrue(owner["can_remove"])
        revision = owner["revision"]
        peer = User.objects.create_user(username="api-peer")
        OrganizationMembership.objects.create(user=peer, organization=self.org, role="LEAD_VERIFIER", status="ACTIVE")
        self.client.force_authenticate(peer)
        peer_view = self.client.get(url).data
        self.assertFalse(peer_view["can_edit"])
        self.assertFalse(peer_view["can_remove"])
        self.assertEqual(self.client.delete(url, {"expected_revision":revision}, format="json").status_code,403)
        self.assertEqual(self.client.patch(url, {"expected_revision":revision,"body_rich":plain_text_to_rich_text("Unauthorized")}, format="json").status_code,403)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(url).status_code,403)
        self.assertEqual(self.client.delete(url, {"expected_revision":revision}, format="json").status_code,403)
        public_data=self.client.get(public).data
        for field in ("revision","can_edit","can_remove","published_by"):
            self.assertNotIn(field,public_data)
        admin=User.objects.create_user(username="api-post-admin")
        OrganizationMembership.objects.create(user=admin,organization=self.org,role="ADMIN",status="ACTIVE")
        self.client.force_authenticate(admin)
        admin_view=self.client.get(url).data
        self.assertTrue(admin_view["can_edit"])
        self.assertTrue(admin_view["can_remove"])
        self.assertEqual(self.client.patch(url, {"expected_revision":revision,"body_rich":plain_text_to_rich_text("Updated by admin")},format="json").status_code,200)
        self.assertEqual(self.client.delete(url, {"expected_revision":revision}, format="json").status_code,409)
        self.assertEqual(self.client.get(public).status_code,200)
        current=self.client.get(url).data
        self.assertEqual(self.client.delete(url, {"expected_revision":current["revision"]},format="json").status_code,204)
        self.assertEqual(self.client.get(public).status_code,404)
        self.assertIsNotNone(OrganizationPost.objects.get(pk=post["id"]).withdrawn_at)
        self.assertEqual(self.client.get(url).data["state"],"WITHDRAWN")

    def test_report_permission_is_viewer_specific_across_publication_views(self):
        post = self.publish(self.draft())
        detail = reverse("partner_post_detail", args=[post["id"]])
        listing = reverse("public_partner_posts", args=[self.org.slug])
        feed = reverse("mixed_community_feed")
        report_url = reverse("partner_post_report", args=[post["id"]])
        admin = User.objects.create_user(username="api-internal-admin")
        OrganizationMembership.objects.create(user=admin, organization=self.org, role="ADMIN", status="ACTIVE")
        for viewer, expected in ((self.member, False), (admin, True), (self.reader, True), (None, False)):
            with self.subTest(viewer=viewer):
                self.client.force_authenticate(viewer)
                data = self.client.get(detail)
                self.assertEqual(data.status_code, 200)
                self.assertIs(data.data["can_report"], expected)
                self.assertIn("no-store", data["Cache-Control"])
                self.assertNotIn("published_by", data.data)
                self.assertNotIn("published_by_id", data.data)
                self.assertIs(self.client.get(listing).data["results"][0]["can_report"], expected)
                if viewer is not None:
                    self.assertIs(self.client.get(feed, {"content_type":"partner_posts"}).data["results"][0]["content"]["can_report"], expected)
        self.client.force_authenticate(self.member)
        denied = self.client.post(report_url, {"reason":"SPAM"}, format="json")
        self.assertEqual(denied.status_code, 400)
        self.assertFalse(CommunityReport.objects.filter(organization_post_id=post["id"]).exists())
        self.client.force_authenticate(admin)
        self.assertEqual(self.client.post(report_url, {"reason":"SPAM"}, format="json").status_code, 201)
        self.assertFalse(CommunityReport.objects.get(organization_post_id=post["id"], reporter=admin).reputation_eligible)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.post(report_url, {"reason":"SPAM"}, format="json").status_code, 201)
        self.assertTrue(CommunityReport.objects.get(organization_post_id=post["id"], reporter=self.reader).reputation_eligible)
