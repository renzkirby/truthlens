from copy import deepcopy

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase, APIClient

from api.accountability_query_service import list_management_governance_accountability_events
from api.landing_page_schema import default_landing_page_content, normalize_landing_page_content
from api.models import (
    AccountabilityEvent, LandingPageRevision, LandingPageState,
    Organization, OrganizationMembership, UserProfile,
)


@override_settings(CACHES={"default": {
    "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    "LOCATION": "landing-page-content-tests",
}})
class LandingPageContentTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = User.objects.create_superuser("content-admin", "content@example.com", "test-password")
        self.admin_client = APIClient()
        self.admin_client.force_authenticate(self.admin)
        self.public = reverse("public_landing_page")
        self.management = reverse("management_landing_page")
        self.publish = reverse("management_landing_page_publish")

    def save(self, content, generation=0):
        return self.admin_client.put(self.management, {
            "expected_generation": generation, "content": content,
        }, format="json")

    def publish_draft(self, generation):
        return self.admin_client.post(self.publish, {"expected_generation": generation}, format="json")

    def test_defaults_are_public_and_read_only(self):
        response = self.client.get(self.public)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["content"], default_landing_page_content())
        self.assertEqual(response.data["version"], 0)
        self.assertEqual(set(response.data), {"version", "schema_version", "content", "published_at", "media"})
        self.assertEqual(response.data["media"], {"hero": None, "showcase": None})
        self.assertEqual(self.admin_client.get(self.management).data["generation"], 0)
        self.assertFalse(LandingPageState.objects.exists())
        self.assertFalse(LandingPageRevision.objects.exists())

    def test_draft_is_private_until_published_and_old_revision_is_preserved(self):
        draft = default_landing_page_content()
        draft["hero"]["title"] = "First published headline"
        saved = self.save(draft)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.data["generation"], 1)
        self.assertTrue(saved.data["has_unpublished_changes"])
        self.assertEqual(self.client.get(self.public).data["version"], 0)
        published = self.publish_draft(1)
        self.assertEqual(published.status_code, 200)
        self.assertEqual(published.data["published"]["version"], 1)
        self.assertEqual(published.data["generation"], 2)
        self.assertFalse(published.data["has_unpublished_changes"])
        self.assertEqual(self.client.get(self.public).data["content"], draft)
        next_draft = deepcopy(draft)
        next_draft["hero"]["title"] = "Second published headline"
        self.assertEqual(self.save(next_draft, 2).status_code, 200)
        self.assertEqual(self.client.get(self.public).data["content"], draft)
        self.assertEqual(self.publish_draft(3).status_code, 200)
        self.assertEqual(self.client.get(self.public).data["content"], next_draft)
        self.assertEqual(LandingPageRevision.objects.get(pk=1).content, draft)
        self.assertEqual(LandingPageRevision.objects.get(pk=2).published_by, self.admin)
        revision = LandingPageRevision.objects.get(pk=1)
        revision.content = next_draft
        with self.assertRaises(ValidationError):
            revision.save()
        with self.assertRaises(ValidationError):
            revision.delete()

    def test_stale_save_and_publish_are_rejected(self):
        draft = default_landing_page_content()
        draft["hero"]["title"] = "Saved"
        self.assertEqual(self.save(draft).status_code, 200)
        draft["hero"]["title"] = "Stale overwrite"
        self.assertEqual(self.save(draft).status_code, 409)
        self.assertEqual(self.publish_draft(0).status_code, 409)
        self.assertEqual(self.admin_client.get(self.management).data["draft"]["hero"]["title"], "Saved")
        self.assertFalse(LandingPageRevision.objects.exists())

    def test_only_active_superusers_can_manage_content(self):
        content = default_landing_page_content()
        self.assertEqual(self.client.get(self.management).status_code, 401)
        regular = User.objects.create_user("regular")
        staff = User.objects.create_user("staff", is_staff=True)
        safety = User.objects.create_user("safety")
        safety.profile.role = UserProfile.Role.MOD
        safety.profile.save(update_fields=["role"])
        inactive = User.objects.create_superuser("inactive", "inactive@example.com", "test-password", is_active=False)
        partner_admin = User.objects.create_user("partner-admin")
        organization = Organization.objects.create(
            name="CMS Test Partner", slug="cms-test-partner",
            organization_type=Organization.OrganizationType.FACT_CHECKING,
            verification_status=Organization.VerificationStatus.VERIFIED,
            partner_status=Organization.PartnerStatus.ACTIVE,
        )
        OrganizationMembership.objects.create(
            organization=organization, user=partner_admin,
            role=OrganizationMembership.Role.ADMIN,
            status=OrganizationMembership.Status.ACTIVE,
        )
        for actor in (regular, staff, safety, inactive, partner_admin):
            client = APIClient()
            client.force_authenticate(actor)
            self.assertEqual(client.get(self.management).status_code, 403)
            self.assertEqual(client.put(self.management, {"expected_generation": 0, "content": content}, format="json").status_code, 403)
            self.assertEqual(client.post(self.publish, {"expected_generation": 0}, format="json").status_code, 403)
        self.assertFalse(LandingPageState.objects.exists())

    def test_schema_rejects_unknown_fields_wrong_shapes_and_unusable_text(self):
        for mutate in (
            lambda c: c["hero"].update({"url": "https://example.com"}),
            lambda c: c["hero"].update({"title": ""}),
            lambda c: c["hero"].update({"title": 123}),
            lambda c: c["hero"].update({"title": "x" * 181}),
            lambda c: c["features"]["cards"].pop(),
            lambda c: c.pop("mission"),
        ):
            content = default_landing_page_content()
            mutate(content)
            self.assertEqual(self.save(content).status_code, 400)
        self.assertEqual(self.save(default_landing_page_content(), True).status_code, 400)
        self.assertEqual(self.save(default_landing_page_content(), "0").status_code, 400)
        self.assertFalse(LandingPageState.objects.exists())

    def test_noop_save_and_publish_do_not_duplicate_history(self):
        self.assertEqual(self.save(default_landing_page_content()).data["generation"], 0)
        self.assertEqual(self.publish_draft(0).data["generation"], 1)
        self.assertEqual(self.publish_draft(1).data["generation"], 1)
        self.assertEqual(LandingPageRevision.objects.count(), 1)
        self.assertEqual(AccountabilityEvent.objects.filter(action_type="LANDING_PAGE_PUBLISHED").count(), 1)

    def test_audit_events_visible_in_platform_governance(self):
        content = default_landing_page_content()
        content["hero"]["title"] = "Audited headline"
        self.assertEqual(self.save(content).status_code, 200)
        self.assertEqual(self.publish_draft(1).status_code, 200)
        events = list_management_governance_accountability_events(actor=self.admin)["results"]
        self.assertEqual([event["action_type"] for event in events], [
            "LANDING_PAGE_PUBLISHED", "LANDING_PAGE_DRAFT_UPDATED",
        ])
        for event in events:
            self.assertEqual(event["authority"]["scope"], "PLATFORM")
            self.assertEqual(event["authority"]["capability"], "MANAGE_PLATFORM_CONTENT")
            self.assertEqual(event["resource"]["type"], "LANDING_PAGE")
            self.assertIsNone(event["subject_organization"])

    def test_public_read_has_its_own_throttle_budget(self):
        for _ in range(8):
            self.assertEqual(self.client.get(self.public).status_code, 200)

    def test_default_schema_round_trip(self):
        self.assertEqual(normalize_landing_page_content(default_landing_page_content()), default_landing_page_content())

    def test_legacy_published_snapshot_is_projected_with_showcase_defaults(self):
        old_content = default_landing_page_content()
        old_content.pop("showcase")
        revision = LandingPageRevision.objects.create(version=1, schema_version=1, content=old_content,
            published_by=self.admin, published_by_username=self.admin.username)
        LandingPageState.objects.create(draft_content=default_landing_page_content(), published_revision=revision)
        result = self.client.get(self.public).data
        self.assertEqual(result["schema_version"], 2)
        self.assertEqual(result["content"], default_landing_page_content())
        self.assertEqual(LandingPageRevision.objects.get(pk=1).content, old_content)

    def test_invalid_media_removal_does_not_mutate_draft(self):
        for removal in (["hero", "hero"], ["unknown"], "hero", [{}]):
            response = self.admin_client.put(self.management, {
                "expected_generation": 0, "content": default_landing_page_content(), "remove_media": removal,
            }, format="json")
            self.assertEqual(response.status_code, 400)
        self.assertFalse(LandingPageState.objects.exists())
