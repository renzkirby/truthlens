from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .landing_page_service import (
    LandingPageAuthorizationError, LandingPageConflict,
    get_landing_page_management, get_public_landing_page,
    publish_landing_page, save_landing_page_draft,
)
from .management_permissions import IsPlatformManagementAdmin
from .throttles import PublicLandingPageRateThrottle


def _response(payload, response_status=status.HTTP_200_OK):
    return Response(payload, status=response_status, headers={"Cache-Control": "no-store"})


def _generation(data, *, content=False):
    expected = {"expected_generation", "content"} if content else {"expected_generation"}
    if not isinstance(data, dict) or (
        set(data) != expected and (not content or set(data) != expected | {"remove_media"})
    ):
        raise ValidationError({"detail": "Supply exactly the supported request fields."})
    value = data["expected_generation"]
    if type(value) is not int or not 0 <= value <= 2147483647:
        raise ValidationError({"expected_generation": "Enter a nonnegative integer."})
    return value


def _mutation(operation, **kwargs):
    try:
        return _response(operation(**kwargs))
    except LandingPageAuthorizationError as error:
        return _response({"detail": str(error)}, status.HTTP_403_FORBIDDEN)
    except LandingPageConflict as error:
        return _response({"detail": str(error)}, status.HTTP_409_CONFLICT)
    except DjangoValidationError as error:
        raise ValidationError(error.message_dict if hasattr(error, "message_dict") else error.messages) from error


class PublicLandingPageView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [PublicLandingPageRateThrottle]

    def get(self, request):
        return _response(get_public_landing_page())


class ManagementLandingPageView(APIView):
    permission_classes = [IsPlatformManagementAdmin]

    def get(self, request):
        return _response(get_landing_page_management(actor=request.user))

    def put(self, request):
        generation = _generation(request.data, content=True)
        return _mutation(
            save_landing_page_draft, actor=request.user,
            expected_generation=generation, content=request.data["content"],
            remove_media=request.data.get("remove_media", ()),
        )


class ManagementLandingPagePublishView(APIView):
    permission_classes = [IsPlatformManagementAdmin]

    def post(self, request):
        generation = _generation(request.data)
        return _mutation(
            publish_landing_page, actor=request.user, expected_generation=generation,
        )
