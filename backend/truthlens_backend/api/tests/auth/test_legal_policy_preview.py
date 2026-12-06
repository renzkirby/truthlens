from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from api.legal_policy import expected_agreement, preview_documents
from api.models import LegalPolicyPreviewAcceptance


@override_settings(APP_ENV="development", DEBUG=True, CACHES={
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "legal-policy-preview-tests"},
})
class LegalPolicyPreviewTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = get_user_model().objects.create_user(
            username="preview-owner", email="preview-owner@example.test", password="StrongPassword123!",
        )
        self.payload = {"accepted": True, "documents": expected_agreement(preview_documents())}

    def test_public_documents_are_drafts_and_have_stable_digests(self):
        response = self.client.get("/api/legal/policies/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["preview"])
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response.data["documents"], preview_documents())
        for document in response.data["documents"].values():
            self.assertIsNone(document["effective_date"])
            self.assertEqual(document["status"], "DRAFT")
            self.assertEqual(document["action"], "ACKNOWLEDGED")
            self.assertEqual(len(document["digest"]), 64)

    def test_authentication_and_idempotent_distinct_actions(self):
        self.assertEqual(self.client.get("/api/legal/acceptance/").status_code, 401)
        self.client.force_authenticate(self.user)
        self.assertTrue(self.client.get("/api/legal/acceptance/").data["required"])
        for _ in range(2):
            response = self.client.post("/api/legal/acceptance/", self.payload, format="json")
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.data["required"])
        rows = LegalPolicyPreviewAcceptance.objects.filter(user=self.user)
        self.assertEqual(rows.count(), 2)
        self.assertEqual(dict(rows.values_list("document", "action")), {
            "terms": "ACKNOWLEDGED", "privacy": "ACKNOWLEDGED",
        })
        self.assertEqual(set(rows.values_list("source", flat=True)), {"account_review"})
        other = get_user_model().objects.create_user(username="preview-other")
        self.client.force_authenticate(other)
        self.assertTrue(self.client.get("/api/legal/acceptance/").data["required"])

    def test_reject_missing_false_and_stale_agreement(self):
        self.client.force_authenticate(self.user)
        for payload in ({}, {**self.payload, "accepted": "true"}, {**self.payload, "accepted": False},
                        {"accepted": True, "documents": {"terms": {"version": "0.9", "digest": "bad"}}}):
            self.assertEqual(self.client.post("/api/legal/acceptance/", payload, format="json").status_code, 400)
        self.assertFalse(LegalPolicyPreviewAcceptance.objects.exists())

    def test_public_policy_navigation_has_a_separate_bounded_throttle(self):
        from api.throttles import PublicPolicyRateThrottle
        from django.urls import reverse

        for _ in range(4):
            self.assertEqual(self.client.get("/api/legal/policies/").status_code, 200)
            self.assertEqual(self.client.get(reverse("community_guidelines")).status_code, 200)
        # A separate IP demonstrates the dedicated limit is still enforced.
        with patch.object(PublicPolicyRateThrottle, "rate", "2/minute"):
            for _ in range(2):
                self.assertEqual(self.client.get("/api/legal/policies/", REMOTE_ADDR="192.0.2.55").status_code, 200)
            self.assertEqual(self.client.get(reverse("community_guidelines"), REMOTE_ADDR="192.0.2.55").status_code, 429)

    def test_agreement_errors_have_stable_codes(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post("/api/legal/acceptance/", {}, format="json").data["code"], "LEGAL_AGREEMENT_REQUIRED")
        self.assertEqual(self.client.post("/api/legal/acceptance/", {"accepted": True, "documents": {}}, format="json").data["code"], "LEGAL_DOCUMENTS_CHANGED")

    @patch("api.views.send_email_verification")
    def test_password_registration_requires_agreement_and_records_it(self, send_email):
        credentials = {"username": "preview-new", "email": "preview-new@example.test", "password": "StrongPassword123!"}
        self.assertEqual(self.client.post("/api/auth/register/", credentials, format="json").status_code, 400)
        self.assertFalse(get_user_model().objects.filter(username="preview-new").exists())
        result = self.client.post("/api/auth/register/", {**credentials, "legal_preview_agreement": self.payload}, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        user = get_user_model().objects.get(username="preview-new")
        self.assertEqual(LegalPolicyPreviewAcceptance.objects.filter(user=user, source="registration").count(), 2)
        send_email.assert_called_once()

    @patch("api.views.send_email_verification")
    @patch("api.views.record_preview_acceptance", side_effect=RuntimeError("simulated recording failure"))
    def test_registration_rolls_back_when_agreement_recording_fails(self, record, send_email):
        with self.assertRaises(RuntimeError):
            self.client.post("/api/auth/register/", {
                "username": "preview-rollback", "email": "preview-rollback@example.test",
                "password": "StrongPassword123!", "legal_preview_agreement": self.payload,
            }, format="json")
        self.assertFalse(get_user_model().objects.filter(username="preview-rollback").exists())
        self.assertFalse(LegalPolicyPreviewAcceptance.objects.exists())
        send_email.assert_not_called()
        record.assert_called_once()

    @override_settings(APP_ENV="test")
    @patch("api.views.send_email_verification")
    def test_test_environment_does_not_change_registration(self, send_email):
        self.assertEqual(self.client.get("/api/legal/policies/").status_code, 404)
        result = self.client.post("/api/auth/register/", {
            "username": "normal-new", "email": "normal-new@example.test", "password": "StrongPassword123!",
        }, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        self.assertFalse(LegalPolicyPreviewAcceptance.objects.exists())
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post("/api/legal/acceptance/", self.payload, format="json").status_code, 404)

    @override_settings(APP_ENV="production", DEBUG=False)
    @patch("api.views.send_email_verification")
    def test_production_automatically_serves_drafts_and_records_review(self, send_email):
        response = self.client.get("/api/legal/policies/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["preview"])
        self.assertTrue(all(doc["effective_date"] is None for doc in response.data["documents"].values()))
        credentials = {
            "username": "production-preview", "email": "production-preview@example.test",
            "password": "StrongPassword123!",
        }
        self.assertEqual(self.client.post("/api/auth/register/", credentials, format="json").status_code, 400)
        result = self.client.post("/api/auth/register/", {
            **credentials, "legal_preview_agreement": self.payload,
        }, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        user = get_user_model().objects.get(username=credentials["username"])
        self.client.force_authenticate(user)
        self.assertFalse(self.client.get("/api/legal/acceptance/").data["required"])
        self.assertEqual(
            list(LegalPolicyPreviewAcceptance.objects.filter(user=user).values_list("action", flat=True)),
            ["ACKNOWLEDGED", "ACKNOWLEDGED"],
        )
        self.client.force_authenticate(self.user)
        self.assertTrue(self.client.get("/api/legal/acceptance/").data["required"])
        self.assertEqual(self.client.post("/api/legal/acceptance/", self.payload, format="json").status_code, 200)
        self.assertFalse(self.client.get("/api/legal/acceptance/").data["required"])
        send_email.assert_called_once()

    @override_settings(APP_ENV="staging", DEBUG=False)
    def test_staging_automatically_serves_drafts(self):
        self.assertEqual(self.client.get("/api/legal/policies/").status_code, 200)
        self.client.force_authenticate(self.user)
        self.assertTrue(self.client.get("/api/legal/acceptance/").data["required"])

    @override_settings(DEBUG=False)
    def test_development_does_not_depend_on_debug(self):
        self.assertEqual(self.client.get("/api/legal/policies/").status_code, 200)

    def test_older_preview_records_do_not_imply_new_draft_review(self):
        for key in ("terms", "privacy"):
            LegalPolicyPreviewAcceptance.objects.create(
                user=self.user, document=key, version="1.0", digest="a" * 64,
                action="AGREED" if key == "terms" else "ACKNOWLEDGED", source="registration",
            )
        self.client.force_authenticate(self.user)
        self.assertTrue(self.client.get("/api/legal/acceptance/").data["required"])
        self.assertEqual(self.client.post("/api/legal/acceptance/", self.payload, format="json").status_code, 200)
        self.assertEqual(LegalPolicyPreviewAcceptance.objects.filter(user=self.user).count(), 4)
        self.assertFalse(self.client.get("/api/legal/acceptance/").data["required"])
