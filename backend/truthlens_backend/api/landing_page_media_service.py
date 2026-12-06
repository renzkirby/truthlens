"""Private source storage and immutable Landing Page image renditions."""
from dataclasses import dataclass
from io import BytesIO
import logging
import os
import uuid
import warnings

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from PIL import Image, ImageOps, UnidentifiedImageError
from supabase import create_client

from .landing_page_media_schema import (
    SLOT_RATIOS, VARIANT_TARGETS, DEFAULT_CROP, normalize_alt, normalize_crop, validate_slot,
)
from .landing_page_service import (
    LandingPageConflict, _locked_admin, _locked_state, _management_payload,
    _record, _require_admin,
)
from .models import AccountabilityEvent, LandingPageMedia, LandingPageMediaSource, LandingPageState

logger = logging.getLogger(__name__)
BUCKET_DEFAULT = "landing-page-media"
MAX_INPUT_BYTES = 10 * 1024 * 1024
MAX_STORED_BYTES = 16 * 1024 * 1024
MAX_SOURCE_DIMENSION = 8192
MAX_SOURCE_PIXELS = 32_000_000
MAX_NORMALIZED_DIMENSION = 4096
MIN_SOURCE_DIMENSION = 64


class LandingPageMediaError(RuntimeError):
    pass


class LandingPageMediaNotFound(Exception):
    pass


@dataclass(frozen=True)
class NormalizedSource:
    content: bytes
    width: int
    height: int


def _encode(image, *, quality):
    output = BytesIO()
    image.save(output, format="WEBP", quality=quality, method=4)
    data = output.getvalue()
    if not data or len(data) > MAX_STORED_BYTES:
        raise ValidationError({"image": "Choose a smaller or less detailed image."})
    return data


def normalize_source(uploaded_file):
    if uploaded_file is None:
        raise ValidationError({"image": "Choose an image."})
    if getattr(uploaded_file, "size", 0) > MAX_INPUT_BYTES:
        raise ValidationError({"image": "Choose an image no larger than 10 MiB."})
    data = uploaded_file.read(MAX_INPUT_BYTES + 1)
    if not data or len(data) > MAX_INPUT_BYTES:
        raise ValidationError({"image": "Choose a nonempty image no larger than 10 MiB."})
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as probe:
                if probe.format not in {"JPEG", "PNG", "WEBP"} or getattr(probe, "n_frames", 1) != 1:
                    raise ValidationError({"image": "Use a non-animated JPEG, PNG or WebP image."})
                width, height = probe.size
                if min(width, height) < MIN_SOURCE_DIMENSION:
                    raise ValidationError({"image": "Both image dimensions must be at least 64 pixels."})
                if max(width, height) > MAX_SOURCE_DIMENSION or width * height > MAX_SOURCE_PIXELS:
                    raise ValidationError({"image": "Image exceeds the safe dimension or pixel limit."})
                probe.verify()
            with Image.open(BytesIO(data)) as decoded:
                image = ImageOps.exif_transpose(decoded)
                image.load()
                image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
                image.thumbnail((MAX_NORMALIZED_DIMENSION, MAX_NORMALIZED_DIMENSION), Image.Resampling.LANCZOS)
                clean = Image.new(image.mode, image.size)
                clean.paste(image)
                return NormalizedSource(_encode(clean, quality=92), *clean.size)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, SyntaxError, UnidentifiedImageError, ValueError) as error:
        raise ValidationError({"image": "Choose a valid supported image."}) from error


def render_variants(source, *, slot, crop):
    crop = normalize_crop(crop, slot=slot, width=source.width, height=source.height)
    ratio_w, ratio_h = SLOT_RATIOS[slot]
    left, top, right, bottom = crop["box"]
    crop_width = right - left
    widths = sorted({min(target, crop_width) for target in VARIANT_TARGETS})
    with Image.open(BytesIO(source.content)) as image:
        if image.format != "WEBP" or image.size != (source.width, source.height):
            raise LandingPageMediaError("Stored source is invalid.")
        cropped = image.crop((left, top, right, bottom))
        variants = {}
        for width in widths:
            height = width * ratio_h // ratio_w
            resized = cropped if cropped.size == (width, height) else cropped.resize((width, height), Image.Resampling.LANCZOS)
            variants[width] = _encode(resized, quality=85)
    return crop, variants


def source_key(source_id):
    return f"landing-page/sources/{source_id}.webp"


def variant_key(media_id, width):
    return f"landing-page/renditions/{media_id}/{width}.webp"


class PrivateLandingPageStorage:
    def __init__(self):
        if settings.APP_ENV == "test":
            raise LandingPageMediaError("External media storage is disabled in tests.")
        url, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_SERVICE_KEY")
        if not url or not key:
            raise LandingPageMediaError("Landing Page media storage is not configured.")
        try:
            client = create_client(url, key)
            name = getattr(settings, "SUPABASE_LANDING_PAGE_MEDIA_BUCKET", BUCKET_DEFAULT)
            metadata = client.storage.get_bucket(name)
            is_public = metadata.get("public") if isinstance(metadata, dict) else getattr(metadata, "public", None)
            if is_public is not False:
                raise LandingPageMediaError("Landing Page media storage must be private.")
            self.bucket = client.storage.from_(name)
        except LandingPageMediaError:
            raise
        except Exception as error:
            raise LandingPageMediaError("Landing Page media storage is unavailable.") from error

    def upload(self, key, content):
        try:
            self.bucket.upload(key, content, {"content-type": "image/webp", "upsert": "false"})
        except Exception as error:
            raise LandingPageMediaError("Unable to upload Landing Page media.") from error

    def download(self, key):
        try:
            data = self.bucket.download(key)
        except Exception as error:
            raise LandingPageMediaError("Unable to load Landing Page media.") from error
        if not isinstance(data, bytes) or len(data) > MAX_STORED_BYTES or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
            raise LandingPageMediaError("Stored Landing Page media is invalid.")
        return data

    def delete(self, key):
        self.bucket.remove([key])


def get_landing_page_storage():
    return PrivateLandingPageStorage()


def _current_admin(actor):
    _require_admin(actor)
    _require_admin(get_user_model().objects.filter(pk=actor.pk).first())


def _slot_media(state, slot):
    return getattr(state, slot + "_media", None)


def _preflight(actor, generation, slot):
    _current_admin(actor)
    state = LandingPageState.objects.filter(pk=1).first()
    if (state.generation if state else 0) != generation:
        raise LandingPageConflict("Landing Page content has changed. Reload it before trying again.")
    return _slot_media(state, slot)


def _update_slot(state, actor, slot, media, operation):
    previous = getattr(state, slot + "_media_id")
    old_generation = state.generation
    setattr(state, slot + "_media", media)
    state.generation += 1
    state.updated_by = actor
    state.updated_by_username = actor.username
    state.save(update_fields=[slot + "_media", "generation", "updated_by", "updated_by_username", "updated_at"])
    _record(
        actor, AccountabilityEvent.ActionType.LANDING_PAGE_DRAFT_UPDATED,
        {"generation": old_generation, "media_id": str(previous) if previous else None},
        {
            "generation": state.generation, "changed_sections": [slot],
            "media_id": str(media.pk) if media else None, "media_operation": operation,
        },
    )
    return _management_payload(state)


def _cleanup_staged(storage, source_id, media_id, source_keys, variant_keys):
    # An ambiguous transaction result must never cause deletion of committed assets.
    try:
        if source_keys and not LandingPageMediaSource.objects.filter(pk=source_id).exists():
            for key in source_keys:
                try:
                    storage.delete(key)
                except Exception:
                    logger.warning("Unable to clean up staged Landing Page source %s", key)
        if variant_keys and not LandingPageMedia.objects.filter(pk=media_id).exists():
            for key in variant_keys:
                try:
                    storage.delete(key)
                except Exception:
                    logger.warning("Unable to clean up staged Landing Page rendition %s", key)
    except Exception:
        logger.warning("Unable to verify staged Landing Page media cleanup.")


def replace_landing_page_media(*, actor, expected_generation, slot, alt, crop=None, uploaded_file=None, storage=None):
    validate_slot(slot)
    previous = _preflight(actor, expected_generation, slot)
    alt = normalize_alt(alt)
    backend = storage
    new_source = uploaded_file is not None
    if new_source:
        source = normalize_source(uploaded_file)
        source_id = uuid.uuid4()
    else:
        if previous is None:
            raise LandingPageMediaNotFound("No image is available for this slot.")
        backend = backend or get_landing_page_storage()
        source_id = previous.source_id
        source = NormalizedSource(backend.download(source_key(source_id)), previous.source.width, previous.source.height)
    try:
        crop, variants = render_variants(source, slot=slot, crop=DEFAULT_CROP if crop is None else crop)
    except (OSError, SyntaxError, ValueError) as error:
        raise LandingPageMediaError("Unable to render the image.") from error

    backend = backend or get_landing_page_storage()
    media_id = uuid.uuid4()
    staged_source, staged_variants = [], []
    try:
        if new_source:
            key = source_key(source_id)
            staged_source.append(key)
            backend.upload(key, source.content)
        for width, content in variants.items():
            key = variant_key(media_id, width)
            staged_variants.append(key)
            backend.upload(key, content)
        # Recheck current authority and generation after storage I/O.
        with transaction.atomic(durable=True):
            actor = _locked_admin(actor)
            state = _locked_state(expected_generation)
            if not new_source and getattr(state, slot + "_media_id") != previous.pk:
                raise LandingPageConflict("The image has changed. Reload it before trying again.")
            if new_source:
                LandingPageMediaSource.objects.create(
                    id=source_id, width=source.width, height=source.height,
                    byte_size=len(source.content), uploaded_by=actor,
                )
            media = LandingPageMedia.objects.create(
                id=media_id, source_id=source_id, slot=slot, alt=alt, crop=crop,
                variant_widths=sorted(variants), created_by=actor,
            )
            return _update_slot(state, actor, slot, media, "UPLOAD" if new_source else "RECROP")
    except Exception:
        _cleanup_staged(backend, source_id, media_id, staged_source, staged_variants)
        raise


@transaction.atomic
def remove_landing_page_media(*, actor, expected_generation, slot):
    validate_slot(slot)
    actor = _locked_admin(actor)
    state = _locked_state(expected_generation)
    if _slot_media(state, slot) is None:
        return _management_payload(state)
    # Retain committed assets, including previous published snapshots.
    return _update_slot(state, actor, slot, None, "REMOVE")


def _draft_media(actor, slot, media_id):
    validate_slot(slot)
    _current_admin(actor)
    media = _slot_media(LandingPageState.objects.filter(pk=1).first(), slot)
    if media is None or media.pk != media_id or media.slot != slot:
        raise LandingPageMediaNotFound("Image is unavailable.")
    return media


def read_draft_media(*, actor, slot, media_id, width=None, storage=None):
    media = _draft_media(actor, slot, media_id)
    if width is not None and width not in media.variant_widths:
        raise LandingPageMediaNotFound("Image is unavailable.")
    key = source_key(media.source_id) if width is None else variant_key(media.pk, width)
    data = (storage or get_landing_page_storage()).download(key)
    _draft_media(actor, slot, media_id)
    return data


def _public_media(version, slot, width):
    validate_slot(slot)
    state = LandingPageState.objects.select_related("published_revision").filter(pk=1, published_revision_id=version).first()
    media = _slot_media(state.published_revision if state else None, slot)
    if media is None or media.slot != slot or width not in media.variant_widths or (
        slot == "showcase" and not state.published_revision.content.get("showcase", {}).get("enabled", False)
    ):
        raise LandingPageMediaNotFound("Image is unavailable.")
    return media


def read_public_media(*, version, slot, width, storage=None):
    media = _public_media(version, slot, width)
    data = (storage or get_landing_page_storage()).download(variant_key(media.pk, width))
    if _public_media(version, slot, width).pk != media.pk:
        raise LandingPageMediaNotFound("Image is unavailable.")
    return data
