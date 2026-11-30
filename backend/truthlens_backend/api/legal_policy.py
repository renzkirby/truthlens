"""Public draft policy review, separate from adoption of legally effective terms."""
import hashlib
import json
from pathlib import Path

from django.conf import settings
from django.db import transaction
from rest_framework.exceptions import ValidationError

from .models import LegalPolicyPreviewAcceptance


def legal_preview_enabled():
    # Automatic in deployed environments; isolated regression tests can
    # explicitly select an environment to exercise draft review.
    return getattr(settings, "APP_ENV", None) in {"development", "staging", "production"}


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
        raise ValidationError({"detail": "Acknowledge both draft documents before continuing.", "code": "LEGAL_AGREEMENT_REQUIRED"})
    if data.get("documents") != expected_agreement(documents):
        raise ValidationError({"detail": "The draft documents have changed. Reload and review them again.", "code": "LEGAL_DOCUMENTS_CHANGED"})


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
