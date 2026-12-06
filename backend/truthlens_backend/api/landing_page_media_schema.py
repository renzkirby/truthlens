"""Shared media slot, crop, and response contract."""
import math
from django.core.exceptions import ValidationError
from django.urls import reverse

SLOT_RATIOS = {"hero": (8, 5), "showcase": (16, 9)}
VARIANT_TARGETS = (480, 960, 1600)
MAX_ZOOM = 8
DEFAULT_CROP = {"center_x": 0.5, "center_y": 0.5, "zoom": 1}


def validate_slot(slot):
    if slot not in SLOT_RATIOS:
        raise ValidationError({"slot": "Choose a supported image slot."})
    return slot


def normalize_alt(value):
    if not isinstance(value, str):
        raise ValidationError({"alt": "Enter an image description."})
    value = " ".join(value.split())
    if not value or len(value) > 500 or any(
        ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF for char in value
    ):
        raise ValidationError({"alt": "Enter an image description between 1 and 500 characters."})
    return value


def normalize_crop(value, *, slot, width, height):
    """Normalized center and cover-relative zoom; crop pixels never leave the source."""
    validate_slot(slot)
    if not isinstance(value, dict) or set(value) != set(DEFAULT_CROP):
        raise ValidationError({"crop": "Supply center_x, center_y and zoom."})
    for key, low, high in (("center_x", 0, 1), ("center_y", 0, 1), ("zoom", 1, MAX_ZOOM)):
        number = value[key]
        if type(number) not in (int, float) or not low <= number <= high or not math.isfinite(number):
            raise ValidationError({"crop": f"{key} must be between {low} and {high}."})
    ratio_w, ratio_h = SLOT_RATIOS[slot]
    units = max(1, math.floor(min(width / ratio_w, height / ratio_h) / value["zoom"]))
    crop_w, crop_h = units * ratio_w, units * ratio_h
    if crop_w > width or crop_h > height:
        raise ValidationError({"image": "The image is too small for this display shape."})
    left = max(0, min(width - crop_w, round(value["center_x"] * width - crop_w / 2)))
    top = max(0, min(height - crop_h, round(value["center_y"] * height - crop_h / 2)))
    return {
        "center_x": (left + crop_w / 2) / width,
        "center_y": (top + crop_h / 2) / height,
        "zoom": float(value["zoom"]),
        "box": [left, top, left + crop_w, top + crop_h],
    }


def media_references_match(state, revision):
    return all(
        getattr(state, slot + "_media_id", None) == getattr(revision, slot + "_media_id", None)
        for slot in SLOT_RATIOS
    )


def media_payload(record, *, draft=False, version=None):
    result = {}
    for slot, (ratio_w, ratio_h) in SLOT_RATIOS.items():
        media = getattr(record, slot + "_media", None)
        if media is None or (not draft and slot == "showcase" and not record.content.get("showcase", {}).get("enabled", False)):
            result[slot] = None
            continue
        variants = [
            {
                "width": width,
                "height": width * ratio_h // ratio_w,
                "url": reverse(
                    "management_landing_page_media_variant" if draft else "public_landing_page_media",
                    kwargs={"slot": slot, "media_id": media.pk, "width": width}
                    if draft else {"version": version, "slot": slot, "width": width},
                ),
            }
            for width in media.variant_widths
        ]
        payload = {
            "id": str(media.pk),
            "alt": media.alt,
            "width": variants[-1]["width"],
            "height": variants[-1]["height"],
            "variants": variants,
        }
        if draft:
            payload.update({
                "source_width": media.source.width,
                "source_height": media.source.height,
                "crop": media.crop,
                "original_url": reverse("management_landing_page_media_original", kwargs={"slot": slot, "media_id": media.pk}),
                "low_resolution": variants[-1]["width"] < 960,
            })
        result[slot] = payload
    return result
