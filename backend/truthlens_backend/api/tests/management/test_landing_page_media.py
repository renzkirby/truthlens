from io import BytesIO
import json
import math
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from PIL import Image
from rest_framework.test import APITestCase, APIClient

from api.landing_page_media_schema import DEFAULT_CROP, normalize_crop
from api.landing_page_media_service import (
    MAX_INPUT_BYTES, LandingPageMediaError, PrivateLandingPageStorage, normalize_source, render_variants,
)
from api.landing_page_schema import default_landing_page_content
from api.throttles import PublicLandingPageMediaRateThrottle, PublicLandingPageRateThrottle
from api.models import AccountabilityEvent, LandingPageMedia, LandingPageMediaSource, LandingPageRevision, LandingPageState


def make_image(size=(1800, 1200), image_format="JPEG", exif=None):
    data = BytesIO()
    image = Image.new("RGB", size, (20, 90, 180))
    kwargs = {"exif": exif} if exif is not None else {}
    image.save(data, format=image_format, **kwargs)
    return SimpleUploadedFile("uploaded-image." + image_format.lower(), data.getvalue(), content_type="image/" + image_format.lower())


class MemoryStorage:
    def __init__(self):
        self.objects = {}
        self.uploads = []
        self.deletions = []
        self.downloads = []
        self.fail_after = None
        self.on_upload = None
        self.on_download = None

    def upload(self, key, content):
        self.uploads.append(key)
        self.objects[key] = content
        if self.on_upload:
            callback, self.on_upload = self.on_upload, None
            callback()
        if self.fail_after is not None and len(self.uploads) >= self.fail_after:
            raise LandingPageMediaError("Simulated failed or ambiguous upload.")

    def download(self, key):
        self.downloads.append(key)
        data = self.objects[key]
        if self.on_download:
            callback, self.on_download = self.on_download, None
            callback()
        return data

    def delete(self, key):
        self.deletions.append(key)
        self.objects.pop(key, None)


class LandingPageImageProcessingTests(SimpleTestCase):
    def test_common_formats_and_flexible_source_resolutions(self):
        for image_format in ("JPEG", "PNG", "WEBP"):
            with self.subTest(image_format=image_format):
                normalized = normalize_source(make_image(size=(120, 180), image_format=image_format))
                self.assertEqual((normalized.width, normalized.height), (120, 180))
                with Image.open(BytesIO(normalized.content)) as decoded:
                    self.assertEqual(decoded.format, "WEBP")
                    self.assertEqual(decoded.size, (120, 180))
        normalized = normalize_source(make_image(size=(5000, 1000)))
        self.assertEqual((normalized.width, normalized.height), (4096, 819))

    def test_exif_orientation_is_applied_and_metadata_removed(self):
        exif = Image.Exif()
        exif[274] = 6
        exif[270] = "Private original description"
        normalized = normalize_source(make_image(size=(400, 200), exif=exif))
        self.assertEqual((normalized.width, normalized.height), (200, 400))
        with Image.open(BytesIO(normalized.content)) as decoded:
            self.assertFalse(decoded.getexif())

    def test_invalid_inputs_are_rejected(self):
        for invalid in (
            SimpleUploadedFile("fake.png", b"not an image", content_type="image/png"),
            SimpleUploadedFile("vector.svg", b"<svg/>", content_type="image/svg+xml"),
            SimpleUploadedFile("too-large.png", b"x" * (MAX_INPUT_BYTES + 1)),
            make_image(size=(63, 200)),
            make_image(size=(8193, 64)),
            make_image(size=(100, 100), image_format="GIF"),
        ):
            with self.subTest(name=invalid.name), self.assertRaises(ValidationError):
                normalize_source(invalid)

    def test_animated_webp_is_rejected(self):
        data = BytesIO()
        first = Image.new("RGB", (100, 100), "red")
        second = Image.new("RGB", (100, 100), "blue")
        first.save(data, format="WEBP", save_all=True, append_images=[second], duration=100, loop=0)
        with self.assertRaises(ValidationError):
            normalize_source(SimpleUploadedFile("animated.webp", data.getvalue(), content_type="image/webp"))

    @override_settings(APP_ENV="test")
    def test_runtime_storage_cannot_contact_provider_in_test_environment(self):
        with patch("api.landing_page_media_service.create_client") as provider:
            with self.assertRaises(LandingPageMediaError):
                PrivateLandingPageStorage()
            provider.assert_not_called()

    @override_settings(APP_ENV="development")
    def test_runtime_storage_rejects_public_bucket(self):
        with patch.dict("os.environ", {
            "SUPABASE_URL": "https://example.supabase.co", "SUPABASE_SERVICE_KEY": "fake-test-key",
        }), patch("api.landing_page_media_service.create_client") as provider:
            storage = provider.return_value.storage
            storage.get_bucket.return_value = {"public": True}
            with self.assertRaises(LandingPageMediaError):
                PrivateLandingPageStorage()
            storage.from_.assert_not_called()

    def test_crop_aspect_ratio_clamp_zoom_and_no_upscaling(self):
        source = normalize_source(make_image(size=(1200, 800)))
        crop, variants = render_variants(source, slot="hero", crop={"center_x": 0.0, "center_y": 1.0, "zoom": 2})
        left, top, right, bottom = crop["box"]
        self.assertEqual(left, 0)
        self.assertEqual(bottom, source.height)
        self.assertEqual((right - left) * 5, (bottom - top) * 8)
        self.assertEqual(sorted(variants), [480, 600])
        for width, data in variants.items():
            with Image.open(BytesIO(data)) as decoded:
                self.assertEqual(decoded.size, (width, width * 5 // 8))
        small = normalize_source(make_image(size=(100, 100)))
        _, variants = render_variants(small, slot="showcase", crop=DEFAULT_CROP)
        self.assertEqual(list(variants), [96])

    def test_bad_crop_values_are_rejected(self):
        for crop in (
            {}, {"center_x": -1, "center_y": 0.5, "zoom": 1},
            {"center_x": 0.5, "center_y": 0.5, "zoom": 0.5},
            {"center_x": 0.5, "center_y": 0.5, "zoom": 9},
            {"center_x": math.nan, "center_y": 0.5, "zoom": 1},
            {"center_x": 0.5, "center_y": 0.5, "zoom": True},
        ):
            with self.subTest(crop=crop), self.assertRaises(ValidationError):
                normalize_crop(crop, slot="hero", width=1000, height=600)


@override_settings(CACHES={"default": {
    "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    "LOCATION": "landing-page-media-tests",
}})
class LandingPageMediaApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = User.objects.create_superuser("media-admin", "media@example.com", "test-password")
        self.admin_client = APIClient()
        self.admin_client.force_authenticate(self.admin)
        self.storage = MemoryStorage()
        mocked = patch("api.landing_page_media_service.get_landing_page_storage", return_value=self.storage)
        mocked.start()
        self.addCleanup(mocked.stop)
        self.public = reverse("public_landing_page")
        self.management = reverse("management_landing_page")
        self.publish = reverse("management_landing_page_publish")

    def slot_url(self, slot="hero"):
        return reverse("management_landing_page_media", kwargs={"slot": slot})

    def upload(self, generation=0, slot="hero", client=None, image=None, alt="TruthLens product image"):
        return (client or self.admin_client).post(self.slot_url(slot), {
            "expected_generation": str(generation), "image": image if image is not None else make_image(size=(1200, 800)), "alt": alt,
        }, format="multipart")

    def publish_at(self, generation):
        return self.admin_client.post(self.publish, {"expected_generation": generation}, format="json")

    def recrop(self, generation, *, slot="hero", alt="New crop"):
        return self.admin_client.put(self.slot_url(slot), {
            "expected_generation": generation, "alt": alt,
            "crop": {"center_x": 0.25, "center_y": 0.6, "zoom": 2},
        }, format="json")

    def remove(self, generation, slot="hero"):
        return self.admin_client.delete(self.slot_url(slot), {"expected_generation": generation}, format="json")

    def test_draft_media_private_then_published_and_preserved_across_recrop(self):
        response = self.upload()
        self.assertEqual(response.status_code, 200, response.data)
        draft = response.data["draft_media"]["hero"]
        self.assertTrue(response.data["has_unpublished_changes"])
        self.assertEqual(response.data["generation"], 1)
        self.assertIsNone(self.client.get(self.public).data["media"]["hero"])
        self.assertEqual(self.client.get(draft["original_url"]).status_code, 401)
        self.assertEqual(self.client.get(draft["variants"][0]["url"]).status_code, 401)
        original = self.admin_client.get(draft["original_url"])
        self.assertEqual(original.status_code, 200)
        self.assertEqual(original["Content-Type"], "image/webp")
        self.assertIn("no-store", original["Cache-Control"])
        self.assertEqual(self.publish_at(1).status_code, 200)
        published = self.client.get(self.public).data["media"]["hero"]
        self.assertEqual(published["id"], draft["id"])
        self.assertNotIn("original_url", published)
        self.assertNotIn("crop", published)
        self.assertNotIn("source_width", published)
        image_url = published["variants"][-1]["url"]
        image_response = self.client.get(image_url)
        self.assertEqual(image_response.status_code, 200)
        old_bytes = image_response.content
        self.assertEqual(self.recrop(2).status_code, 200)
        self.assertEqual(LandingPageMediaSource.objects.count(), 1)
        self.assertEqual(LandingPageMedia.objects.count(), 2)
        self.assertEqual(self.client.get(image_url).content, old_bytes)
        self.assertEqual(self.client.get(self.public).data["media"]["hero"]["alt"], draft["alt"])
        self.assertEqual(self.admin_client.get(draft["original_url"]).status_code, 404)
        self.assertEqual(self.publish_at(3).status_code, 200)
        latest = self.client.get(self.public).data["media"]["hero"]
        self.assertNotEqual(latest["id"], published["id"])
        self.assertEqual(latest["alt"], "New crop")
        self.assertEqual(self.client.get(image_url).status_code, 404)
        self.assertEqual(str(LandingPageRevision.objects.get(pk=1).hero_media_id), draft["id"])
        self.assertFalse(self.storage.deletions)

    def test_media_only_remove_stays_private_until_publish_and_preserves_history(self):
        self.assertEqual(self.upload(slot="showcase").status_code, 200)
        content = default_landing_page_content()
        content["showcase"]["enabled"] = True
        self.assertEqual(self.admin_client.put(self.management, {"expected_generation": 1, "content": content}, format="json").status_code, 200)
        self.assertEqual(self.publish_at(2).status_code, 200)
        public = self.client.get(self.public).data["media"]["showcase"]
        self.assertEqual(self.remove(3, slot="showcase").status_code, 200)
        self.assertEqual(self.client.get(self.public).data["media"]["showcase"], public)
        self.assertEqual(self.publish_at(4).status_code, 400)
        content["showcase"]["enabled"] = False
        self.assertEqual(self.admin_client.put(self.management, {"expected_generation": 4, "content": content}, format="json").status_code, 200)
        self.assertEqual(self.publish_at(5).status_code, 200)
        self.assertIsNone(self.client.get(self.public).data["media"]["showcase"])
        self.assertIsNotNone(LandingPageRevision.objects.get(pk=1).showcase_media_id)
        self.assertEqual(self.client.get(public["variants"][0]["url"]).status_code, 404)
        self.assertFalse(self.storage.deletions)

    def test_text_save_keeps_image_references_and_stale_edits_fail(self):
        self.assertEqual(self.upload().status_code, 200)
        draft = default_landing_page_content()
        draft["hero"]["title"] = "A new heading"
        payload = {"expected_generation": 1, "content": draft}
        response = self.admin_client.put(self.management, payload, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.data["draft_media"]["hero"])
        upload_count = len(self.storage.uploads)
        self.assertEqual(self.upload(generation=0).status_code, 409)
        self.assertEqual(self.recrop(0).status_code, 409)
        self.assertEqual(self.remove(0).status_code, 409)
        self.assertEqual(len(self.storage.uploads), upload_count)

    def test_permission_checks_precede_storage(self):
        self.assertEqual(self.upload(client=self.client).status_code, 401)
        ordinary = APIClient()
        ordinary.force_authenticate(User.objects.create_user("ordinary-user"))
        self.assertEqual(self.upload(client=ordinary).status_code, 403)
        self.assertEqual(ordinary.put(self.slot_url(), {}, format="json").status_code, 403)
        self.assertEqual(ordinary.delete(self.slot_url(), {}, format="json").status_code, 403)
        self.assertFalse(self.storage.uploads)
        self.assertFalse(self.storage.downloads)

    def test_malformed_inputs_and_unknown_slot_are_rejected_without_storage(self):
        self.assertEqual(self.upload(slot="unknown").status_code, 400)
        self.assertEqual(self.upload(alt="  ").status_code, 400)
        self.assertEqual(self.upload(image=SimpleUploadedFile("fake.jpg", b"fake")).status_code, 400)
        self.assertEqual(self.recrop(0).status_code, 404)
        self.assertFalse(self.storage.uploads)
        self.assertFalse(LandingPageMedia.objects.exists())

    def test_non_multipart_upload_payloads_return_400_without_storage(self):
        for payload in (None, 42, True, "image", [{"image": "not a file"}], [], {},
                        {"expected_generation": 0, "image": "fake", "alt": "Example"}):
            with self.subTest(payload=payload):
                response = self.admin_client.generic(
                    "POST", self.slot_url(), json.dumps(payload), content_type="application/json",
                )
                self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(self.storage.uploads)
        self.assertFalse(self.storage.downloads)
        self.assertFalse(LandingPageState.objects.exists())
        self.assertFalse(LandingPageMediaSource.objects.exists())

    def test_duplicate_multipart_fields_return_400_without_storage(self):
        for field in ("expected_generation", "alt", "image", "crop"):
            with self.subTest(field=field):
                payload = {
                    "expected_generation": "0",
                    "alt": "Example",
                    "image": make_image(size=(120, 100)),
                    "crop": json.dumps(DEFAULT_CROP),
                }
                payload[field] = [payload[field], make_image(size=(120, 100)) if field == "image" else payload[field]]
                response = self.admin_client.post(self.slot_url(), payload, format="multipart")
                self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(self.storage.uploads)
        self.assertFalse(self.storage.downloads)
        self.assertFalse(LandingPageState.objects.exists())

    def test_public_content_and_media_have_independent_throttle_budgets(self):
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.publish_at(1).status_code, 200)
        image_url = self.client.get(self.public).data["media"]["hero"]["variants"][0]["url"]
        cache.clear()
        # Use smaller limits to exercise actual endpoint/cache behavior quickly.
        with patch.object(PublicLandingPageRateThrottle, "rate", "2/minute"), patch.object(
            PublicLandingPageMediaRateThrottle, "rate", "3/minute",
        ):
            for _ in range(2):
                self.assertEqual(self.client.get(self.public).status_code, 200)
            self.assertEqual(self.client.get(self.public).status_code, 429)
            for _ in range(3):
                self.assertEqual(self.client.get(image_url).status_code, 200)
            self.assertEqual(self.client.get(image_url).status_code, 429)
            self.assertEqual(len(self.storage.downloads), 3)

            cache.clear()
            for _ in range(3):
                self.assertEqual(self.client.get(image_url).status_code, 200)
            self.assertEqual(self.client.get(image_url).status_code, 429)
            for _ in range(2):
                self.assertEqual(self.client.get(self.public).status_code, 200)
            self.assertEqual(self.client.get(self.public).status_code, 429)
            self.assertEqual(len(self.storage.downloads), 6)

    def test_partial_storage_failure_cleans_staged_objects(self):
        self.storage.fail_after = 2
        response = self.upload()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.storage.objects, {})
        self.assertFalse(LandingPageMedia.objects.exists())
        self.assertFalse(LandingPageMediaSource.objects.exists())
        self.assertFalse(LandingPageState.objects.exists())

    def test_concurrent_draft_save_during_upload_rejects_and_cleans_staged_assets(self):
        def concurrent_save():
            content = default_landing_page_content()
            content["hero"]["title"] = "Concurrent edit"
            response = self.admin_client.put(self.management, {"expected_generation": 0, "content": content}, format="json")
            self.assertEqual(response.status_code, 200)
        self.storage.on_upload = concurrent_save
        response = self.upload()
        self.assertEqual(response.status_code, 409)
        self.assertFalse(self.storage.objects)
        self.assertFalse(LandingPageMediaSource.objects.exists())
        self.assertEqual(LandingPageState.objects.get(pk=1).draft_content["hero"]["title"], "Concurrent edit")

    def test_revoked_administrator_cannot_commit_staged_media(self):
        self.storage.on_upload = lambda: User.objects.filter(pk=self.admin.pk).update(is_superuser=False)
        response = self.upload()
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.storage.objects)
        self.assertFalse(LandingPageMediaSource.objects.exists())
        self.assertFalse(LandingPageState.objects.exists())

    def test_unknown_public_version_or_width_never_downloads_from_storage(self):
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.publish_at(1).status_code, 200)
        for version, slot, width in ((0, "hero", 480), (2, "hero", 480), (1, "hero", 9999), (1, "showcase", 480)):
            url = reverse("public_landing_page_media", kwargs={"version": version, "slot": slot, "width": width})
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(self.storage.downloads)

    def test_public_read_rechecks_revision_after_storage_io(self):
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.publish_at(1).status_code, 200)
        image_url = self.client.get(self.public).data["media"]["hero"]["variants"][0]["url"]
        def remove_and_publish():
            self.assertEqual(self.remove(2).status_code, 200)
            self.assertEqual(self.publish_at(3).status_code, 200)
        self.storage.on_download = remove_and_publish
        self.assertEqual(self.client.get(image_url).status_code, 404)

    def test_media_mutations_are_recorded_in_platform_audit(self):
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.recrop(1).status_code, 200)
        self.assertEqual(self.remove(2).status_code, 200)
        events = AccountabilityEvent.objects.filter(action_type="LANDING_PAGE_DRAFT_UPDATED").order_by("created_at", "id")
        self.assertEqual([event.new_state["media_operation"] for event in events], ["UPLOAD", "RECROP", "REMOVE"])
        self.assertTrue(all(event.capability == "MANAGE_PLATFORM_CONTENT" for event in events))

    def test_restore_draft_removes_media_atomically_without_deleting_history(self):
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.publish_at(1).status_code, 200)
        published = self.client.get(self.public).data["media"]["hero"]
        payload = {"expected_generation": 2, "content": default_landing_page_content(), "remove_media": ["hero"]}
        response = self.admin_client.put(self.management, payload, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["draft_media"]["hero"])
        self.assertTrue(response.data["has_unpublished_changes"])
        self.assertEqual(self.client.get(self.public).data["media"]["hero"], published)
        self.assertEqual(self.publish_at(3).status_code, 200)
        self.assertIsNone(self.client.get(self.public).data["media"]["hero"])
        self.assertEqual(str(LandingPageRevision.objects.get(pk=1).hero_media_id), published["id"])
        self.assertFalse(self.storage.deletions)

    def test_hidden_showcase_does_not_expose_media(self):
        self.assertEqual(self.upload(slot="showcase").status_code, 200)
        self.assertEqual(self.publish_at(1).status_code, 200)
        self.assertIsNone(self.client.get(self.public).data["media"]["showcase"])
        url = reverse("public_landing_page_media", kwargs={"version": 1, "slot": "showcase", "width": 480})
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(self.storage.downloads)
