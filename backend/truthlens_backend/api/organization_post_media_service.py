"""Private media foundation for institutional posts.

No browser-facing endpoint is enabled here. Serve bytes only through a
visibility-checked, no-store HTTP response in the eventual API.
"""
from io import BytesIO
import logging
import os
import uuid
import warnings

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError
from supabase import create_client

from .models import OrganizationPost, ModerationCase
from .organization_post_audit_service import record_partner_post_action
from .organization_post_service import (
    OrganizationPostConflict, OrganizationPostAuthorizationError,
    _lock_scope, _locked_draft, _locked_published, _require_publication_manager,
    _ensure_publication_editable, public_organization_posts,
)

logger = logging.getLogger(__name__)
MAX_INPUT_BYTES = 5 * 1024 * 1024
MAX_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_SOURCE_DIMENSION = 4096
MAX_OUTPUT_DIMENSION = 1600
BUCKET_DEFAULT = "organization-post-images"


class OrganizationPostMediaError(RuntimeError):
    pass


def normalize_post_image(uploaded_file):
    if uploaded_file is None:
        raise ValidationError({"image": "Choose an image."})
    source = uploaded_file.read(MAX_INPUT_BYTES + 1)
    if not source or len(source) > MAX_INPUT_BYTES:
        raise ValidationError({"image": "Choose an image no larger than 5 MiB."})
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(source)) as probe:
                if probe.format not in {"JPEG", "PNG", "WEBP"} or getattr(probe, "n_frames", 1) != 1:
                    raise ValidationError({"image": "Use a non-animated JPEG, PNG or WebP image."})
                if max(probe.size) > MAX_SOURCE_DIMENSION:
                    raise ValidationError({"image": "Image dimensions must not exceed 4096 pixels."})
                probe.verify()
            with Image.open(BytesIO(source)) as decoded:
                image = ImageOps.exif_transpose(decoded)
                image.load()
                image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
                image.thumbnail((MAX_OUTPUT_DIMENSION, MAX_OUTPUT_DIMENSION), Image.Resampling.LANCZOS)
                # Recreate pixel data without retaining EXIF, ICC or other input metadata.
                clean = Image.new(image.mode, image.size)
                clean.paste(image)
                output = BytesIO()
                clean.save(output, format="PNG", optimize=True)
                result = output.getvalue()
                if len(result) > MAX_OUTPUT_BYTES:
                    raise ValidationError({"image": "Choose a smaller or less detailed image."})
                return result
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, SyntaxError, UnidentifiedImageError, ValueError) as error:
        raise ValidationError({"image": "Choose a valid supported image."}) from error


class PrivatePostImageStorage:
    def __init__(self):
        url, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_SERVICE_KEY")
        if not url or not key:
            raise OrganizationPostMediaError("Image storage is unavailable.")
        try:
            client = create_client(url, key)
            name = getattr(settings, "SUPABASE_ORGANIZATION_POST_IMAGES_BUCKET", BUCKET_DEFAULT)
            metadata = client.storage.get_bucket(name)
            is_public = metadata.get("public") if isinstance(metadata, dict) else getattr(metadata, "public", None)
            if is_public is not False:
                raise OrganizationPostMediaError("Partner image storage must be private.")
            self.bucket = client.storage.from_(name)
        except OrganizationPostMediaError:
            raise
        except Exception as error:
            raise OrganizationPostMediaError("Image storage is unavailable.") from error

    def upload(self, object_key, content):
        try:
            self.bucket.upload(object_key, content, {"content-type": "image/png", "upsert": "false"})
        except Exception as error:
            raise OrganizationPostMediaError("Unable to upload the image.") from error

    def download(self, object_key):
        try:
            data = self.bucket.download(object_key)
        except Exception as error:
            raise OrganizationPostMediaError("Unable to load the image.") from error
        if not isinstance(data, bytes) or len(data) > MAX_OUTPUT_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise OrganizationPostMediaError("Stored image is invalid.")
        return data

    def delete(self, object_key):
        self.bucket.remove([object_key])


def _valid_key(post, key):
    prefix = f"organizations/{post.organization_id}/posts/{post.pk}/"
    if not key.startswith(prefix):
        return False
    suffix = key[len(prefix):]
    if not suffix.endswith(".png"):
        return False
    try:
        return str(uuid.UUID(suffix[:-4])) == suffix[:-4]
    except ValueError:
        return False


def _delete_unreferenced(key, storage=None):
    try:
        if not OrganizationPost.objects.filter(image_object_key=key).exists():
            (storage or PrivatePostImageStorage()).delete(key)
    except Exception:
        # The object remains private; operations must reconcile orphan storage.
        logger.warning("Unable to clean up private partner image %s", key, exc_info=True)


def schedule_image_cleanup(key, storage=None):
    if key:
        transaction.on_commit(lambda: _delete_unreferenced(key, storage))


def _lock_image_target(*, organization_id, post_id, actor, expected_revision):
    organization, actor, capabilities = _lock_scope(organization_id=organization_id, actor=actor)
    # Inspect type only within the organization scope and locked transaction.
    post = OrganizationPost.objects.filter(organization=organization, pk=post_id).only("published_at").first()
    if post is None:
        raise OrganizationPostConflict("Publication is unavailable.")
    if post.published_at is None:
        post = _locked_draft(organization, post_id, expected_revision)
    else:
        from .organization_public_presence_service import is_public_partner_eligible
        if not is_public_partner_eligible(organization):
            raise OrganizationPostAuthorizationError("Publishing is currently unavailable.")
        post = _locked_published(organization, post_id, expected_revision)
        _require_publication_manager(post, actor, capabilities)
        _ensure_publication_editable(post)
    return post, actor


def replace_post_image(*, organization_id, post_id, actor, expected_revision, uploaded_file,
                       alt="", credit="", rights_confirmed=False, storage=None):
    if not isinstance(alt, str) or len(alt.strip()) > 500:
        raise ValidationError({"image_alt": "Image description must be 500 characters or fewer."})
    if not isinstance(credit, str) or len(credit.strip()) > 255:
        raise ValidationError({"image_credit": "Enter a credit of up to 255 characters."})
    if rights_confirmed is not True:
        raise ValidationError({"image_rights_confirmed": "Confirm permission to use this image."})
    # Reject unauthorized or stale requests before image decoding or storage I/O.
    # Durable blocks also reject accidental use inside application-owned outer
    # transactions. Django TestCase's special wrapper remains supported.
    with transaction.atomic(durable=True):
        post, _ = _lock_image_target(
            organization_id=organization_id, post_id=post_id, actor=actor,
            expected_revision=expected_revision,
        )
        prefix = f"organizations/{post.organization_id}/posts/{post.pk}/"

    content = normalize_post_image(uploaded_file)
    key = None
    backend = storage
    try:
        # Stage a uniquely named private object without holding database locks.
        backend = backend or PrivatePostImageStorage()
        key = f"{prefix}{uuid.uuid4()}.png"
        backend.upload(key, content)
        # Recheck membership, visibility, Safety state and revision at commit.
        # If anything changed during upload, the staged object is cleaned up.
        with transaction.atomic(durable=True):
            post, actor = _lock_image_target(
                organization_id=organization_id, post_id=post_id, actor=actor,
                expected_revision=expected_revision,
            )
            old = post.image_object_key
            post.image_object_key = key
            post.image_alt = alt.strip()
            post.image_credit = credit.strip()
            post.image_rights_confirmed_by = actor
            post.image_rights_confirmed_at = timezone.now()
            post.updated_by = actor
            post.revision += 1
            if post.published_at:
                post.edited_after_publication_at = timezone.now()
            post.full_clean()
            post.save()
            record_partner_post_action(post=post, actor=actor, action="IMAGE_REPLACED")
            if old and _valid_key(post, old):
                schedule_image_cleanup(old, backend)
        return post
    except Exception:
        if key:
            _delete_unreferenced(key, backend)
        raise


@transaction.atomic
def remove_post_image(*, organization_id, post_id, actor, expected_revision, storage=None):
    post, actor = _lock_image_target(
        organization_id=organization_id, post_id=post_id, actor=actor,
        expected_revision=expected_revision,
    )
    old = post.image_object_key
    if not old:
        return post
    post.image_object_key = post.image_alt = post.image_credit = ""
    post.image_rights_confirmed_at = post.image_rights_confirmed_by = None
    post.updated_by = actor
    post.revision += 1
    if post.published_at:
        post.edited_after_publication_at = timezone.now()
    post.full_clean()
    post.save()
    record_partner_post_action(post=post, actor=actor, action="IMAGE_REMOVED")
    if _valid_key(post, old):
        schedule_image_cleanup(old, storage)
    return post


def read_public_post_image(*, organization_id, post_id, storage=None):
    queryset = public_organization_posts().filter(organization_id=organization_id, pk=post_id)
    post = queryset.only("id", "organization_id", "image_object_key").first()
    if not post or not post.image_object_key or not _valid_key(post, post.image_object_key):
        raise OrganizationPostConflict("Image is unavailable.")
    data = (storage or PrivatePostImageStorage()).download(post.image_object_key)
    # Recheck after external I/O: a concurrent withdrawal, suspension or
    # replacement should not return a now-hidden or superseded object.
    if not queryset.filter(image_object_key=post.image_object_key).exists():
        raise OrganizationPostConflict("Image is unavailable.")
    return data


@transaction.atomic
def _authorized_draft_image_key(*, organization_id, post_id, actor):
    organization, _, _ = _lock_scope(organization_id=organization_id, actor=actor, contribution=False)
    post = OrganizationPost.objects.select_for_update().filter(
        organization=organization, pk=post_id, published_at__isnull=True,
    ).first()
    if not post or not post.image_object_key or not _valid_key(post, post.image_object_key):
        raise OrganizationPostConflict("Image is unavailable.")
    return post.image_object_key


def read_draft_post_image(*, organization_id, post_id, actor, storage=None):
    scope = {"organization_id": organization_id, "post_id": post_id, "actor": actor}
    key = _authorized_draft_image_key(**scope)
    data = (storage or PrivatePostImageStorage()).download(key)
    # No network I/O under the service's database locks. Recheck authorization
    # and object identity before returning private bytes.
    if _authorized_draft_image_key(**scope) != key:
        raise OrganizationPostConflict("Image is unavailable.")
    return data


def _require_current_safety_authority(actor):
    from .platform_identity_service import can_review_platform_safety
    # A request's User instance (and its cached profile) may be stale after
    # network I/O. Reload both role sources without holding database locks.
    if not actor or not actor.is_authenticated:
        raise OrganizationPostAuthorizationError("Platform Safety authority is required.")
    current = get_user_model().objects.select_related("profile").filter(pk=actor.pk).first()
    if not can_review_platform_safety(current):
        raise OrganizationPostAuthorizationError("Platform Safety authority is required.")


def read_safety_post_image(*, case_id, actor, storage=None):
    """Review current media only for an active, authorized Safety case.

    No historical image is claimed to be a snapshot. Resolved cases retain the
    authoritative text excerpt and audit records; the old object may have been
    replaced after resolution.
    """
    from .moderation_service import ACTIVE_CASE_STATUSES
    _require_current_safety_authority(actor)
    cases = ModerationCase.objects.filter(
        pk=case_id, case_type=ModerationCase.CaseType.SAFETY,
        safety_target_type__in=["PARTNER_POST", "PARTNER_COMMENT"],
        status__in=ACTIVE_CASE_STATUSES,
        organization_post__published_at__isnull=False,
    )
    case = cases.select_related("organization_post").first()
    if case is None:
        raise OrganizationPostConflict("Image is unavailable.")
    post = case.organization_post
    if not post.image_object_key or not _valid_key(post, post.image_object_key):
        raise OrganizationPostConflict("Image is unavailable.")
    data = (storage or PrivatePostImageStorage()).download(post.image_object_key)
    _require_current_safety_authority(actor)
    if not cases.filter(organization_post__image_object_key=post.image_object_key).exists():
        raise OrganizationPostConflict("Image is unavailable.")
    return data
