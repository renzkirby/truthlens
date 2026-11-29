from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Claim, CommunityReport, Organization, OrganizationMembership, OrganizationPost, Thread
from api.rich_text_schema import plain_text_to_rich_text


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
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.client.get(management).status_code, 403)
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
