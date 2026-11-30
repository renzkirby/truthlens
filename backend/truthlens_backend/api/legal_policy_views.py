from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .throttles import PublicPolicyRateThrottle
from .legal_policy import (
    legal_preview_enabled, preview_documents, preview_required,
    record_preview_acceptance, validate_preview_agreement,
)


def _require_preview():
    if not legal_preview_enabled():
        raise NotFound()


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PublicPolicyRateThrottle])
def legal_preview_documents(request):
    _require_preview()
    return Response({"preview": True, "documents": preview_documents()}, headers={"Cache-Control": "no-store"})


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def legal_preview_acceptance(request):
    _require_preview()
    documents = preview_documents()
    if request.method == "POST":
        validate_preview_agreement(request.data, documents)
        record_preview_acceptance(request.user, documents, source="account_review")
    return Response({
        "preview": True, "required": preview_required(request.user, documents),
        "documents": documents,
    }, headers={"Cache-Control": "no-store"})
