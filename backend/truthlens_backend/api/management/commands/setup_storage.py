"""Explicitly provision the private partner-publication image bucket."""
import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from supabase import create_client

from api.organization_post_media_service import BUCKET_DEFAULT, MAX_OUTPUT_BYTES


def _field(bucket, name):
    if isinstance(bucket, Mapping):
        return bucket.get(name)
    return getattr(bucket, name, None)


def _validate_bucket(bucket, name):
    if _field(bucket, "id") != name:
        raise CommandError("Unexpected bucket identity. No existing bucket was changed.")
    if _field(bucket, "public") is not False:
        raise CommandError("Publication image bucket must be private. No existing bucket was changed.")
    limit = _field(bucket, "file_size_limit")
    if type(limit) is not int or limit != MAX_OUTPUT_BYTES:
        raise CommandError(
            f"Publication image bucket must have a {MAX_OUTPUT_BYTES}-byte file size limit. "
            "No existing bucket was changed."
        )
    mime_types = _field(bucket, "allowed_mime_types")
    if not isinstance(mime_types, (list, tuple)) or list(mime_types) != ["image/png"]:
        raise CommandError(
            "Publication image bucket must allow only image/png. No existing bucket was changed."
        )


class Command(BaseCommand):
    help = "Create or validate the private partner-publication image bucket in the configured Supabase project."

    def handle(self, *args, **options):
        # This is an explicit deployment operation, never an application startup hook.
        if settings.APP_ENV == "test":
            raise CommandError("Storage provisioning is disabled in the test environment.")
        url = os.environ.get("SUPABASE_URL")
        key = os.environ.get("SUPABASE_SERVICE_KEY")
        if not url or not key:
            raise CommandError("Configure the existing SUPABASE_URL and SUPABASE_SERVICE_KEY first.")

        name = getattr(settings, "SUPABASE_ORGANIZATION_POST_IMAGES_BUCKET", BUCKET_DEFAULT)
        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise CommandError("Invalid publication image bucket name.")
        try:
            hostname = urlsplit(url).hostname
            if not hostname:
                raise ValueError("Missing host")
            storage = create_client(url, key).storage
            buckets = storage.list_buckets()
        except Exception:
            # Avoid exposing credentials or raw provider request/response details.
            raise CommandError("Unable to list buckets in the configured Supabase project.") from None
        if not isinstance(buckets, (list, tuple)) or any(
            not isinstance(_field(bucket, "id"), str) or not _field(bucket, "id")
            for bucket in buckets
        ):
            raise CommandError("Unexpected bucket listing; no creation attempted.")

        self.stdout.write(f"Environment: {settings.APP_ENV}")
        self.stdout.write(f"Supabase host: {hostname}")
        self.stdout.write(f"Bucket: {name}")
        exists = any(_field(bucket, "id") == name for bucket in buckets)

        if not exists:
            try:
                storage.create_bucket(
                    name,
                    options={
                        "public": False,
                        "file_size_limit": MAX_OUTPUT_BYTES,
                        "allowed_mime_types": ["image/png"],
                    },
                )
            except Exception:
                # A concurrent creator or ambiguous network result is safe to
                # retry explicitly. Never update or delete an existing bucket.
                raise CommandError(
                    "Unable to create the publication image bucket. "
                    "Check the configured project and permissions, then rerun."
                ) from None

        try:
            bucket = storage.get_bucket(name)
        except Exception:
            raise CommandError(
                "Unable to verify the publication image bucket. Rerun after checking storage connectivity."
            ) from None
        _validate_bucket(bucket, name)
        action = "Already configured" if exists else "Created"
        self.stdout.write(self.style.SUCCESS(f"{action}: private publication image bucket."))
        self.stdout.write("Bucket settings verified. Storage object policies are not inspected or changed.")
