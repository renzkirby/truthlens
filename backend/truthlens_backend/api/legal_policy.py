"""Local-only legal policy preview. Not an activation switch for live terms."""
import hashlib
import json
from pathlib import Path

from django.conf import settings
from django.db import transaction
from rest_framework.exceptions import ValidationError

from .models import LegalPolicyPreviewAcceptance


def legal_preview_enabled():
    return (
        getattr(settings, "LEGAL_POLICY_PREVIEW_ENABLED", False) is True
        and settings.DEBUG
        and getattr(settings, "APP_ENV", None) == "development"
    )


def preview_documents():
    raw = json.loads(Path(__file__).with_name("legal_policy_documents.json").read_text(encoding="utf-8"))
    for document in raw.values():
        canonical = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        document["digest"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return raw


def expected_agreement(documents):
    return {
        key: {"version": document["version"], "digest": document["digest"]}
        for key, document in documents.items()
    }


def validate_preview_agreement(data, documents):
    if not isinstance(data, dict) or data.get("accepted") is not True:
        raise ValidationError({"detail": "Review both draft documents and confirm the preview agreement."})
    if data.get("documents") != expected_agreement(documents):
        raise ValidationError({"detail": "The draft documents have changed. Reload and review them again."})


def preview_required(user, documents):
    return any(
        not LegalPolicyPreviewAcceptance.objects.filter(
            user=user, document=key, version=document["version"],
            digest=document["digest"], action=document["action"],
        ).exists()
        for key, document in documents.items()
    )


@transaction.atomic
def record_preview_acceptance(user, documents, *, source):
    if not legal_preview_enabled():
        raise ValidationError({"detail": "Legal preview is unavailable."})
    for key, document in documents.items():
        LegalPolicyPreviewAcceptance.objects.get_or_create(
            user=user, document=key, version=document["version"],
            digest=document["digest"],
            defaults={"action": document["action"], "source": source},
        )

