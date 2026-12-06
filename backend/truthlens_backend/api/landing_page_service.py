"""Platform-owned Landing Page draft and publication lifecycle."""
from django.contrib.auth import get_user_model
from django.db import transaction

from .accountability_service import record_accountability_event
from .landing_page_schema import (
    SCHEMA_VERSION, default_landing_page_content, normalize_landing_page_content,
    content_for_current_schema,
)
from .management_permissions import can_access_management_console
from .landing_page_media_schema import SLOT_RATIOS, media_payload, media_references_match
from .models import AccountabilityEvent, LandingPageRevision, LandingPageState

MANAGE_PLATFORM_CONTENT = "MANAGE_PLATFORM_CONTENT"


class LandingPageConflict(Exception):
    pass


class LandingPageAuthorizationError(Exception):
    pass


def _require_admin(actor):
    if not can_access_management_console(actor):
        raise LandingPageAuthorizationError("Platform management administrator access is required.")


def _locked_admin(actor):
    _require_admin(actor)
    current = get_user_model().objects.select_for_update().filter(pk=actor.pk).first()
    _require_admin(current)
    return current


def _public_payload(revision):
    if revision is None:
        return {
            "version": 0, "schema_version": SCHEMA_VERSION,
            "content": default_landing_page_content(), "published_at": None,
            "media": media_payload(None),
        }
    return {
        "version": revision.version, "schema_version": SCHEMA_VERSION,
        "content": content_for_current_schema(revision.content, revision.schema_version), "published_at": revision.published_at,
        "media": media_payload(revision, version=revision.version),
    }


def get_public_landing_page():
    state = LandingPageState.objects.select_related("published_revision").filter(pk=1).first()
    return _public_payload(state.published_revision if state else None)


def _management_payload(state):
    revision = state.published_revision if state else None
    published = _public_payload(revision)
    content = state.draft_content if state else default_landing_page_content()
    return {
        "generation": state.generation if state else 0,
        "schema_version": state.schema_version if state else SCHEMA_VERSION,
        "draft": content,
        "has_unpublished_changes": content != published["content"] or not media_references_match(state, revision),
        "draft_media": media_payload(state, draft=True),
        "updated_at": state.updated_at if state else None,
        "updated_by": state.updated_by_username if state else "",
        "published": {
            **published,
            "published_by": revision.published_by_username if revision else "",
        },
    }


def get_landing_page_management(*, actor):
    _require_admin(actor)
    state = LandingPageState.objects.select_related("published_revision").filter(pk=1).first()
    return _management_payload(state)


def _locked_state(expected_generation):
    # The singleton PK also serializes concurrent initial draft creation.
    LandingPageState.objects.get_or_create(
        pk=1, defaults={"draft_content": default_landing_page_content()},
    )
    state = LandingPageState.objects.select_for_update().get(pk=1)
    if state.generation != expected_generation:
        raise LandingPageConflict("Landing Page content has changed. Reload it before trying again.")
    if state.schema_version != SCHEMA_VERSION:
        raise LandingPageConflict("The draft uses an unsupported content schema.")
    return state


def _record(actor, action, previous, current):
    record_accountability_event(
        action_type=action,
        resource_type=AccountabilityEvent.ResourceType.LANDING_PAGE,
        resource_id="landing-page",
        authority_scope=AccountabilityEvent.AuthorityScope.PLATFORM,
        actor=actor,
        capability=MANAGE_PLATFORM_CONTENT,
        previous_state=previous,
        new_state=current,
    )


@transaction.atomic
def save_landing_page_draft(*, actor, expected_generation, content, remove_media=()):
    actor = _locked_admin(actor)
    content = normalize_landing_page_content(content)
    state = _locked_state(expected_generation)
    if not isinstance(remove_media, (list, tuple)) or any(
        not isinstance(slot, str) or slot not in SLOT_RATIOS for slot in remove_media
    ) or len(set(remove_media)) != len(remove_media):
        from django.core.exceptions import ValidationError
        raise ValidationError({"remove_media": "Choose distinct supported image slots."})
    removed_slots = [slot for slot in remove_media if getattr(state, slot + "_media_id") is not None]
    if state.draft_content == content and not removed_slots:
        return _management_payload(state)
    previous_generation = state.generation
    changed_sections = [key for key in content if state.draft_content.get(key) != content[key] or key in removed_slots]
    previous_media = {slot: str(getattr(state, slot + "_media_id")) for slot in removed_slots}
    for slot in removed_slots:
        setattr(state, slot + "_media", None)
    state.draft_content = content
    state.generation += 1
    state.updated_by = actor
    state.updated_by_username = actor.username
    state.save(update_fields=[
        "draft_content", "generation", "updated_by", "updated_by_username", "updated_at",
        *[slot + "_media" for slot in removed_slots],
    ])
    _record(
        actor, AccountabilityEvent.ActionType.LANDING_PAGE_DRAFT_UPDATED,
        {"generation": previous_generation, **({"removed_media": previous_media} if removed_slots else {})},
        {"generation": state.generation, "changed_sections": changed_sections,
         **({"removed_media": {slot: None for slot in removed_slots}, "media_operation": "REMOVE"} if removed_slots else {})},
    )
    return _management_payload(state)


@transaction.atomic
def publish_landing_page(*, actor, expected_generation):
    actor = _locked_admin(actor)
    state = _locked_state(expected_generation)
    previous = state.published_revision
    content = normalize_landing_page_content(state.draft_content)
    if content["showcase"]["enabled"] and state.showcase_media_id is None:
        from django.core.exceptions import ValidationError
        raise ValidationError({"content.showcase.enabled": "Add a Showcase image or hide the Showcase before publishing."})
    if previous and content_for_current_schema(previous.content, previous.schema_version) == content and media_references_match(state, previous):
        return _management_payload(state)
    previous_version = previous.version if previous else 0
    revision = LandingPageRevision.objects.create(
        version=previous_version + 1, schema_version=SCHEMA_VERSION, content=content,
        published_by=actor, published_by_username=actor.username,
        hero_media_id=state.hero_media_id, showcase_media_id=state.showcase_media_id,
    )
    state.published_revision = revision
    state.generation += 1
    state.save(update_fields=["published_revision", "generation"])
    _record(
        actor, AccountabilityEvent.ActionType.LANDING_PAGE_PUBLISHED,
        {"version": previous_version},
        {"version": revision.version, "generation": state.generation},
    )
    return _management_payload(state)
