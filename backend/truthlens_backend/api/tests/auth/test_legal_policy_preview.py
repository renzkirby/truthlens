from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from api.legal_policy import expected_agreement, preview_documents
from api.models import LegalPolicyPreviewAcceptance


@override_settings(APP_ENV="development", DEBUG=True)
class LegalPolicyPreviewTests(APITestCase):
    def setUp(self):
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
            "terms": "AGREED", "privacy": "ACKNOWLEDGED",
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

    @override_settings(APP_ENV="production")
    def test_production_cannot_enable_preview(self):
        self.assertEqual(self.client.get("/api/legal/policies/").status_code, 404)

    @override_settings(APP_ENV="staging")
    def test_staging_cannot_enable_preview(self):
        self.assertEqual(self.client.get("/api/legal/policies/").status_code, 404)

    @override_settings(DEBUG=False)
    def test_non_debug_cannot_enable_preview(self):
        self.assertEqual(self.client.get("/api/legal/policies/").status_code, 404)
