"""Offline tests for the explicit storage provisioning command."""
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from api.landing_page_media_service import BUCKET_DEFAULT, MAX_STORED_BYTES


def bucket(**overrides):
    return {
        "id": BUCKET_DEFAULT,
        "public": False,
        "file_size_limit": MAX_STORED_BYTES,
        "allowed_mime_types": ["image/webp"],
        **overrides,
    }


@override_settings(APP_ENV="development", SUPABASE_LANDING_PAGE_MEDIA_BUCKET=BUCKET_DEFAULT)
class SetupLandingPageMediaTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        env = patch.dict("os.environ", {
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_SERVICE_KEY": "test-service-key",
        })
        env.start()
        self.addCleanup(env.stop)
        client = patch("api.management.commands.setup_landing_page_media.create_client")
        self.create_client = client.start()
        self.addCleanup(client.stop)
        self.storage = self.create_client.return_value.storage
        self.storage.list_buckets.return_value = []
        self.storage.get_bucket.return_value = SimpleNamespace(**bucket())

    def run_setup(self):
        out = StringIO()
        call_command("setup_landing_page_media", stdout=out)
        return out.getvalue()

    def test_create_and_verify_then_repeat_without_mutation(self):
        self.assertIn("Created:", self.run_setup())
        self.storage.create_bucket.assert_called_once_with(
            BUCKET_DEFAULT,
            options={"public": False, "file_size_limit": MAX_STORED_BYTES,
                     "allowed_mime_types": ["image/webp"]},
        )
        self.storage.list_buckets.return_value = [bucket()]
        self.assertIn("Already configured:", self.run_setup())
        self.storage.create_bucket.assert_called_once()
        self.assertEqual(self.storage.get_bucket.call_count, 2)
        self.storage.update_bucket.assert_not_called()
        self.storage.delete_bucket.assert_not_called()

    def test_valid_existing_dict_bucket(self):
        self.storage.list_buckets.return_value = [bucket()]
        self.storage.get_bucket.return_value = bucket()
        self.assertIn("Already configured:", self.run_setup())
        self.storage.create_bucket.assert_not_called()

    def test_existing_incompatible_bucket_is_never_changed(self):
        self.storage.list_buckets.return_value = [bucket()]
        for changes in (
            {"public": True}, {"public": None},
            {"file_size_limit": None}, {"file_size_limit": MAX_STORED_BYTES - 1},
            {"file_size_limit": MAX_STORED_BYTES + 1},
            {"allowed_mime_types": None}, {"allowed_mime_types": ["image/*"]},
            {"allowed_mime_types": ["image/webp", "image/jpeg"]},
            {"id": "another-bucket"},
        ):
            with self.subTest(changes=changes):
                self.storage.get_bucket.return_value = bucket(**changes)
                with self.assertRaises(CommandError):
                    self.run_setup()
        self.storage.create_bucket.assert_not_called()
        self.storage.update_bucket.assert_not_called()
        self.storage.delete_bucket.assert_not_called()

    def test_listing_failure_does_not_create_or_expose_provider_details(self):
        self.storage.list_buckets.side_effect = RuntimeError("secret-provider-detail")
        with self.assertRaisesMessage(CommandError, "Unable to list buckets") as error:
            self.run_setup()
        self.assertNotIn("secret-provider-detail", str(error.exception))
        self.storage.create_bucket.assert_not_called()

    def test_malformed_listing_does_not_create(self):
        self.storage.list_buckets.return_value = [{}]
        with self.assertRaisesMessage(CommandError, "Unexpected bucket listing"):
            self.run_setup()
        self.storage.create_bucket.assert_not_called()

    def test_creation_failure_does_not_report_success(self):
        self.storage.create_bucket.side_effect = RuntimeError("provider-error")
        with self.assertRaisesMessage(CommandError, "Unable to create"):
            self.run_setup()
        self.storage.get_bucket.assert_not_called()
        self.storage.update_bucket.assert_not_called()
        self.storage.delete_bucket.assert_not_called()

    def test_creation_must_be_verified(self):
        self.storage.get_bucket.return_value = bucket(public=True)
        with self.assertRaisesMessage(CommandError, "must be private"):
            self.run_setup()
        self.storage.create_bucket.assert_called_once()
        self.storage.update_bucket.assert_not_called()

    def test_missing_credentials_does_not_call_provider(self):
        with patch.dict("os.environ", {"SUPABASE_SERVICE_KEY": ""}):
            with self.assertRaisesMessage(CommandError, "Configure the existing"):
                self.run_setup()
        self.create_client.assert_not_called()

    @override_settings(APP_ENV="test")
    def test_test_environment_does_not_call_provider(self):
        with self.assertRaisesMessage(CommandError, "disabled in the test environment"):
            self.run_setup()
        self.create_client.assert_not_called()

    @override_settings(SUPABASE_LANDING_PAGE_MEDIA_BUCKET="custom-landing-page-media")
    def test_configured_bucket_matches_runtime_setting(self):
        self.storage.get_bucket.return_value = bucket(id="custom-landing-page-media")
        self.run_setup()
        self.storage.create_bucket.assert_called_once_with(
            "custom-landing-page-media",
            options={"public": False, "file_size_limit": MAX_STORED_BYTES,
                     "allowed_mime_types": ["image/webp"]},
        )
