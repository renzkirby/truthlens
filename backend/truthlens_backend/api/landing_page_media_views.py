"""Authenticated editing endpoints and publication-scoped public media reads."""
import json

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse, QueryDict
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from .landing_page_media_service import (
    LandingPageMediaError, LandingPageMediaNotFound,
    replace_landing_page_media, remove_landing_page_media, read_draft_media, read_public_media,
)
from .landing_page_service import LandingPageAuthorizationError, LandingPageConflict
from .landing_page_views import _response
from .management_permissions import IsPlatformManagementAdmin
from .throttles import PublicLandingPageMediaRateThrottle


def _generation(value, *, multipart=False):
    if multipart and isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 10:
        value = int(value)
    if type(value) is not int or not 0 <= value <= 2147483647:
        raise ValidationError({"expected_generation": "Enter a nonnegative integer."})
    return value


def _handle(operation, *, image=False, **kwargs):
    try:
        data = operation(**kwargs)
        if image:
            return HttpResponse(data, content_type="image/webp", headers={
                "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            })
        return _response(data)
    except LandingPageAuthorizationError as error:
        return _response({"detail": str(error)}, 403)
    except LandingPageConflict as error:
        return _response({"detail": str(error)}, 409)
    except LandingPageMediaNotFound as error:
        return _response({"detail": str(error)}, 404)
    except LandingPageMediaError:
        return _response({"detail": "Landing Page media is temporarily unavailable."}, 503)
    except DjangoValidationError as error:
        raise ValidationError(error.message_dict if hasattr(error, "message_dict") else error.messages) from error


class ManagementLandingPageMediaView(APIView):
    permission_classes = [IsPlatformManagementAdmin]
    parser_classes = [MultiPartParser, JSONParser]

    def post(self, request, slot):
        data = request.data
        # JSON is supported for re-cropping/removal, not source uploads.
        # Check the container before inspecting keys or multipart field counts.
        if not isinstance(data, QueryDict):
            raise ValidationError({"detail": "Upload an image using multipart form data."})
        required = {"expected_generation", "image", "alt"}
        if set(data) not in (required, required | {"crop"}) or len(request.FILES.getlist("image")) != 1:
            raise ValidationError({"detail": "Upload one image, its description, generation and optional crop."})
        if any(len(data.getlist(key)) != 1 for key in data):
            raise ValidationError({"detail": "Supply each field exactly once."})
        crop = request.data.get("crop")
        if crop is not None:
            try:
                crop = json.loads(crop)
            except (TypeError, ValueError) as error:
                raise ValidationError({"crop": "Supply a valid crop object."}) from error
            if not isinstance(crop, dict):
                raise ValidationError({"crop": "Supply a valid crop object."})
        return _handle(
            replace_landing_page_media, actor=request.user, slot=slot,
            expected_generation=_generation(request.data["expected_generation"], multipart=True),
            uploaded_file=request.FILES["image"], alt=request.data["alt"], crop=crop,
        )

    def put(self, request, slot):
        if not isinstance(request.data, dict) or set(request.data) != {"expected_generation", "alt", "crop"}:
            raise ValidationError({"detail": "Supply generation, image description and crop."})
        if not isinstance(request.data["crop"], dict):
            raise ValidationError({"crop": "Supply a crop object."})
        return _handle(
            replace_landing_page_media, actor=request.user, slot=slot,
            expected_generation=_generation(request.data["expected_generation"]),
            alt=request.data["alt"], crop=request.data["crop"],
        )

    def delete(self, request, slot):
        if not isinstance(request.data, dict) or set(request.data) != {"expected_generation"}:
            raise ValidationError({"detail": "Supply the expected generation."})
        return _handle(
            remove_landing_page_media, actor=request.user, slot=slot,
            expected_generation=_generation(request.data["expected_generation"]),
        )


class ManagementLandingPageOriginalView(APIView):
    permission_classes = [IsPlatformManagementAdmin]

    def get(self, request, slot, media_id):
        return _handle(read_draft_media, image=True, actor=request.user, slot=slot, media_id=media_id)


class ManagementLandingPageVariantView(APIView):
    permission_classes = [IsPlatformManagementAdmin]

    def get(self, request, slot, media_id, width):
        return _handle(read_draft_media, image=True, actor=request.user, slot=slot, media_id=media_id, width=width)


class PublicLandingPageMediaView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [PublicLandingPageMediaRateThrottle]

    def get(self, request, version, slot, width):
        return _handle(read_public_media, image=True, version=version, slot=slot, width=width)
