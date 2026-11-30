"""Use the existing append-only accountability ledger for institutional publishing."""
from .accountability_service import record_accountability_event
from .models import AccountabilityEvent
from .organization_service import PartnerCapability


def record_partner_post_action(*, post, actor, action):
    # No draft text, storage keys or article contents in the general audit ledger.
    return record_accountability_event(
        action_type=AccountabilityEvent.ActionType.PARTNER_POST_CHANGED,
        resource_type=AccountabilityEvent.ResourceType.PARTNER_POST,
        resource_id=post.pk,
        authority_scope=AccountabilityEvent.AuthorityScope.ORGANIZATION,
        authority_organization=post.organization,
        actor=actor,
        capability=PartnerCapability.PUBLISH_ORGANIZATION_POST,
        reason_code=action,
        new_state={
            "revision": post.revision,
            "content_type": post.content_type,
            "published": post.published_at is not None,
            "withdrawn": post.withdrawn_at is not None,
            "has_image": bool(post.image_object_key),
        },
    )


def was_partner_post_actor(*, post, user):
    return AccountabilityEvent.objects.filter(
        resource_type=AccountabilityEvent.ResourceType.PARTNER_POST,
        resource_id=str(post.pk),
        actor_id_snapshot=str(user.pk),
        action_type=AccountabilityEvent.ActionType.PARTNER_POST_CHANGED,
    ).exists()
