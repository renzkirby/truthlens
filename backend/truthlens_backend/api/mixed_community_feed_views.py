"""Bounded two-stream keyset pagination with stable global ordering."""
from uuid import UUID

from django.core import signing
from django.db.models import Q
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .organization_post_views import no_store_response, publishing_api, public_posts_with_counts, project_post
from .serializers import CommunityFeedThreadSerializer
from .views import ThreadViewSet

PAGE_SIZE = 20
CURSOR_SALT = "truthlens.community.feed.v1"
THREAD = "THREAD"
POST = "ORGANIZATION_POST"


def _cursor(request, signature):
    token = request.query_params.get("cursor")
    if not token:
        return None
    try:
        data = signing.loads(token, salt=CURSOR_SALT, max_age=86400)
        if data["filters"] != signature or data["kind"] not in {THREAD, POST}:
            raise ValueError()
        timestamp = parse_datetime(data["time"])
        if timestamp is None or timestamp.tzinfo is None:
            raise ValueError()
        return timestamp, data["kind"], UUID(data["id"])
    except (signing.BadSignature, ValueError, TypeError, KeyError, OverflowError) as error:
        raise ValidationError({"cursor": "This feed page is unavailable. Refresh the feed."}) from error


def _stream(qs, field, kind, cursor, descending):
    if cursor:
        time, cursor_kind, pk = cursor
        op = "lt" if descending else "gt"
        boundary = Q(**{f"{field}__{op}": time})
        if kind == cursor_kind:
            boundary |= Q(**{field: time, f"pk__{op}": pk})
        elif (kind < cursor_kind) if descending else (kind > cursor_kind):
            boundary |= Q(**{field: time})
        qs = qs.filter(boundary)
    prefix = "-" if descending else ""
    return [(getattr(row, field), kind, row.pk, row) for row in qs.order_by(prefix + field, prefix + "pk")[:PAGE_SIZE + 1]]


@no_store_response
@api_view(["GET"])
@permission_classes([IsAuthenticated])
@publishing_api
def community_feed(request):
    params = request.query_params
    kind = params.get("content_type", "all")
    sort = params.get("sort", "newest")
    if kind not in {"all", "discussions", "partner_posts"} or sort not in {"newest", "oldest"}:
        raise ValidationError("Select a valid feed filter and sort order.")
    claim_filters = any(params.get(key) for key in ("claim_type", "assessment_source", "topic", "claim_id"))
    if kind == "partner_posts" and claim_filters:
        raise ValidationError("Claim-specific filters apply only to discussions.")
    signature = {key: params.get(key, "") for key in ("search", "claim_type", "assessment_source", "topic", "claim_id")}
    signature.update(content_type=kind, sort=sort)
    cursor = _cursor(request, signature)
    descending = sort == "newest"
    items = []
    if kind != "partner_posts":
        # Reuse existing claim filters, annotations and related-object prefetch.
        view = ThreadViewSet()
        view.request = request
        view.action = "list"
        threads = view.get_queryset()
        items.extend(_stream(threads, "created_at", THREAD, cursor, descending))
    if kind != "discussions" and not claim_filters:
        posts = public_posts_with_counts()
        search = params.get("search", "").strip()[:120]
        if search:
            posts = posts.filter(Q(title__icontains=search) | Q(body__icontains=search) | Q(organization__name__icontains=search))
        items.extend(_stream(posts, "published_at", POST, cursor, descending))
    items.sort(key=lambda row: row[:3], reverse=descending)
    page = items[:PAGE_SIZE]
    results = [{
        "item_type": item_kind, "id": str(pk), "created_at": time,
        "content": CommunityFeedThreadSerializer(row, context={"request": request}).data if item_kind == THREAD else project_post(row, actor=request.user),
    } for time, item_kind, pk, row in page]
    next_url = None
    if len(items) > PAGE_SIZE:
        time, item_kind, pk, _ = page[-1]
        query = params.copy()
        query["cursor"] = signing.dumps({"filters": signature, "time": time.isoformat(), "kind": item_kind, "id": str(pk)}, salt=CURSOR_SALT)
        next_url = request.build_absolute_uri(request.path + "?" + query.urlencode())
    return Response({"results": results, "next": next_url})
