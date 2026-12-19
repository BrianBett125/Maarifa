from django.http import Http404
from django.utils import timezone
from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import viewsets
from rest_framework.exceptions import (
    APIException,
    NotFound,
    PermissionDenied,
    ValidationError,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiParameter

from core.config import feature_enabled, has, has_all
from learning_logs.models import Bookmark, Collection, CollectionItem, Entry, Tag, Topic
from learning_logs.editing import ConflictError, save_entry
from search.services import search_documents
from assessment.models import Card, Deck, ReviewLog
from .authentication import ApiTokenAuthentication, ApiSessionAuthentication
from .idempotency import replay_or_reserve, store_response
from .permissions import ScopedReadWrite
from .pagination import (
    ApiCursorPagination,
    DueReviewCursorPagination,
    SearchCursorPagination,
)
from .serializers import (
    BookmarkSerializer,
    CardSerializer,
    CollectionSerializer,
    DeckSerializer,
    EntrySerializer,
    TagSerializer,
    TopicSerializer,
)
from .throttling import UserMinuteThrottle


class Conflict(APIException):
    status_code = 409
    default_detail = "The requested change conflicts with existing content."
    default_code = "conflict"


class PreconditionFailed(APIException):
    status_code = 412
    default_detail = "The entry changed since the supplied If-Match version."
    default_code = "stale_version"


class ApiViewSet(viewsets.ModelViewSet):
    authentication_classes = [ApiTokenAuthentication, ApiSessionAuthentication]
    permission_classes = [IsAuthenticated, ScopedReadWrite]
    pagination_class = ApiCursorPagination
    throttle_classes = [UserMinuteThrottle]
    read_permission = None
    write_permission = None
    delete_permission = None
    required_feature_flags = ()

    def initial(self, request, *args, **kwargs):
        if not feature_enabled("rest_api", user=request.user):
            raise Http404
        for flag in self.required_feature_flags:
            if not feature_enabled(flag, user=request.user):
                raise Http404
        super().initial(request, *args, **kwargs)

    def check_permissions(self, request):
        super().check_permissions(request)
        if request.method in ("GET", "HEAD", "OPTIONS"):
            codename = self.read_permission
        elif request.method == "DELETE":
            codename = self.delete_permission or self.write_permission
        else:
            codename = self.write_permission
        if codename and not has(request.user, codename):
            raise PermissionDenied()

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                type=str,
                location=OpenApiParameter.HEADER,
                required=False,
            )
        ]
    )
    @transaction.atomic
    def create(self, request, *args, **kwargs):
        cached, row = replay_or_reserve(request)
        if cached is not None:
            if self.serializer_class is EntrySerializer and "version" in cached.data:
                cached["ETag"] = f'"{cached.data["version"]}"'
            return cached
        response = super().create(request, *args, **kwargs)
        if self.serializer_class is EntrySerializer and "version" in response.data:
            response["ETag"] = f'"{response.data["version"]}"'
        store_response(row, response)
        return response


class TopicViewSet(ApiViewSet):
    queryset = Topic.objects.none()
    serializer_class = TopicSerializer
    read_permission = "topic.view"
    write_permission = "topic.edit"
    delete_permission = "topic.delete"

    def get_queryset(self):
        return Topic.objects.filter(owner=self.request.user).order_by(
            "-date_added", "-pk"
        )

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class EntryViewSet(ApiViewSet):
    queryset = Entry.objects.none()
    serializer_class = EntrySerializer
    read_permission = "entry.view"
    write_permission = "entry.edit"
    delete_permission = "entry.delete"

    def get_queryset(self):
        return (
            Entry.objects.filter(
                topic__owner=self.request.user, topic__deleted_at__isnull=True
            )
            .select_related("topic")
            .order_by("-date_added", "-pk")
        )

    def perform_create(self, serializer):
        topic = serializer.validated_data["topic"]
        if topic.owner_id != self.request.user.pk or topic.deleted_at:
            raise NotFound()
        if not has(self.request.user, "entry.create"):
            raise PermissionDenied()
        serializer.save()

    def retrieve(self, request, *args, **kwargs):
        entry = self.get_object()
        response = Response(self.get_serializer(entry).data)
        response["ETag"] = f'"{entry.version}"'
        return response

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="If-Match",
                type=str,
                location=OpenApiParameter.HEADER,
                required=True,
            )
        ],
        responses={200: EntrySerializer, 412: dict},
    )
    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        entry = self.get_object()
        header = request.headers.get("If-Match", "").strip().strip('"')
        try:
            expected = int(header)
        except (ValueError, TypeError):
            raise PreconditionFailed("A numeric If-Match version is required.")
        if expected != entry.version:
            raise PreconditionFailed()
        serializer = self.get_serializer(entry, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        topic = values.get("topic", entry.topic)
        if topic.owner_id != request.user.pk:
            raise NotFound()
        if topic.pk != entry.topic_id:
            raise ValidationError(
                {"topic": "Changing an entry topic through the API is not supported."}
            )
        try:
            entry = save_entry(
                entry_id=entry.pk,
                owner=request.user,
                expected_version=expected,
                title=values.get("title", entry.title),
                body_markdown=values.get("body_markdown", entry.body_markdown),
            )
        except ConflictError as exc:
            raise PreconditionFailed() from exc
        response = Response(self.get_serializer(entry).data)
        response["ETag"] = f'"{entry.version}"'
        return response

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="If-Match",
                type=str,
                location=OpenApiParameter.HEADER,
                required=True,
            )
        ],
        responses={200: EntrySerializer, 412: dict},
    )
    def partial_update(self, request, *args, **kwargs):
        kwargs["partial"] = True
        return self.update(request, *args, **kwargs)


class TagViewSet(ApiViewSet):
    queryset = Tag.objects.none()
    required_feature_flags = ("tags",)
    serializer_class = TagSerializer
    read_permission = "tag.manage"
    write_permission = "tag.manage"

    def get_queryset(self):
        return Tag.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        from learning_logs.tagging import get_or_create_tag

        serializer.instance = get_or_create_tag(
            self.request.user, serializer.validated_data["name"]
        )
        serializer.instance.color = serializer.validated_data.get("color", "")
        serializer.instance.save(update_fields=["color"])

    def perform_update(self, serializer):
        from learning_logs.tagging import rename_tag

        instance = self.get_object()
        if "name" in serializer.validated_data:
            instance = rename_tag(
                self.request.user, instance.pk, serializer.validated_data["name"]
            )
        instance.color = serializer.validated_data.get("color", instance.color)
        instance.save(update_fields=["color"])
        serializer.instance = instance


class CollectionViewSet(ApiViewSet):
    queryset = Collection.objects.none()
    required_feature_flags = ("collections",)
    serializer_class = CollectionSerializer
    read_permission = "collection.view"
    write_permission = "collection.manage"

    def get_queryset(self):
        return Collection.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        from learning_logs.collections import create_collection

        parent = serializer.validated_data.get("parent")
        try:
            serializer.instance = create_collection(
                self.request.user, serializer.validated_data["name"], parent
            )
        except (Collection.DoesNotExist, DjangoValidationError) as exc:
            raise NotFound() from exc

    def perform_update(self, serializer):
        from learning_logs.collections import move_collection

        instance = self.get_object()
        parent = serializer.validated_data.get("parent", instance.parent)
        if parent and parent.owner_id != self.request.user.pk:
            raise NotFound()
        if parent != instance.parent:
            if parent is None:
                instance.parent = None
                instance.position = (
                    Collection.objects.filter(
                        owner=self.request.user, parent__isnull=True
                    )
                    .order_by("-position")
                    .values_list("position", flat=True)
                    .first()
                    or 0
                ) + 1
                instance.save(update_fields=["parent", "position"])
            else:
                try:
                    move_collection(self.request.user, instance.pk, "into", parent.pk)
                except (Collection.DoesNotExist, DjangoValidationError) as exc:
                    raise ValidationError(str(exc)) from exc
            instance.refresh_from_db()
        for field, value in serializer.validated_data.items():
            if field != "parent":
                setattr(instance, field, value)
        instance.save()


class BookmarkViewSet(ApiViewSet):
    queryset = Bookmark.objects.none()
    required_feature_flags = ("bookmarks",)
    serializer_class = BookmarkSerializer
    read_permission = "bookmark.manage"
    write_permission = "bookmark.manage"
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        return Bookmark.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        content_type = serializer.validated_data["content_type"]
        object_id = serializer.validated_data["object_id"]
        from learning_logs.collections import TARGET_MODELS, target_for

        kind = content_type.model
        if kind not in TARGET_MODELS:
            raise ValidationError(
                {"content_type": "Only topics and entries can be bookmarked."}
            )
        try:
            target = target_for(self.request.user, kind, object_id)
        except (DjangoValidationError, Topic.DoesNotExist, Entry.DoesNotExist) as exc:
            raise NotFound() from exc
        serializer.instance, _ = Bookmark.objects.get_or_create(
            owner=self.request.user, content_type=content_type, object_id=target.pk
        )


class DeckViewSet(ApiViewSet):
    queryset = Deck.objects.none()
    required_feature_flags = ("flashcards",)
    serializer_class = DeckSerializer
    read_permission = "quiz.view"
    write_permission = "deck.manage"

    def get_queryset(self):
        return Deck.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        topic = serializer.validated_data.get("topic")
        if topic and topic.owner_id != self.request.user.pk:
            raise NotFound()
        serializer.save(owner=self.request.user)

    def perform_update(self, serializer):
        topic = serializer.validated_data.get("topic")
        if topic and (topic.owner_id != self.request.user.pk or topic.deleted_at):
            raise NotFound()
        serializer.save()

    def perform_destroy(self, instance):
        from assessment.services import DeckNotEmpty, delete_empty_deck

        try:
            delete_empty_deck(owner=self.request.user, deck_id=instance.pk)
        except DeckNotEmpty as exc:
            raise Conflict("A deck must be empty before it can be deleted.") from exc


class CardViewSet(ApiViewSet):
    queryset = Card.objects.none()
    required_feature_flags = ("flashcards",)
    serializer_class = CardSerializer
    read_permission = "quiz.view"
    write_permission = "deck.manage"

    def get_queryset(self):
        return Card.objects.filter(deck__owner=self.request.user)

    def perform_create(self, serializer):
        from assessment.services import CardLimitReached, create_cards

        values = serializer.validated_data
        deck = values["deck"]
        if deck.owner_id != self.request.user.pk:
            raise NotFound()
        try:
            cards = create_cards(
                deck=deck,
                kind=values["kind"],
                front_md=values["front_md"],
                back_md=values["back_md"],
                source_entry=values.get("source_entry"),
            )
        except (CardLimitReached, DjangoValidationError) as exc:
            raise ValidationError(str(exc)) from exc
        serializer.instance = cards[0]

    def perform_update(self, serializer):
        deck = serializer.validated_data.get("deck")
        if deck and deck.owner_id != self.request.user.pk:
            raise NotFound()
        source_entry = serializer.validated_data.get("source_entry")
        if source_entry and (
            source_entry.topic.owner_id != self.request.user.pk
            or source_entry.deleted_at
            or source_entry.topic.deleted_at
        ):
            raise NotFound()
        serializer.save()

    def perform_destroy(self, instance):
        if ReviewLog.objects.filter(card=instance).exists():
            raise Conflict("A card with review history cannot be deleted.")
        instance.delete()


class CollectionItemsAccess:
    authentication_classes = [ApiTokenAuthentication, ApiSessionAuthentication]

    def _collection(self, request, collection_id):
        if not feature_enabled("rest_api", user=request.user) or not feature_enabled(
            "collections", user=request.user
        ):
            raise Http404
        try:
            return Collection.objects.get(pk=collection_id, owner=request.user)
        except Collection.DoesNotExist as exc:
            raise NotFound() from exc


class CollectionItemsView(CollectionItemsAccess, APIView):
    authentication_classes = [ApiTokenAuthentication, ApiSessionAuthentication]
    permission_classes = [IsAuthenticated, ScopedReadWrite]
    throttle_classes = [UserMinuteThrottle]

    @extend_schema(responses={200: dict})
    def get(self, request, collection_id):
        collection = self._collection(request, collection_id)
        if not has(request.user, "collection.view"):
            raise PermissionDenied()
        from learning_logs.collections import TARGET_MODELS, target_for

        queryset = (
            CollectionItem.objects.filter(collection=collection)
            .select_related("content_type")
            .order_by("-pk")
        )
        paginator = ApiCursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        rows = []
        for item in page:
            kind = item.content_type.model
            if kind not in TARGET_MODELS:
                continue
            try:
                target = target_for(request.user, kind, item.object_id)
            except (DjangoValidationError, Topic.DoesNotExist, Entry.DoesNotExist):
                continue
            rows.append(
                {
                    "id": item.pk,
                    "kind": kind,
                    "object_id": item.object_id,
                    "title": getattr(target, "text", "")
                    or getattr(target, "display_title", "")
                    or getattr(target, "title", ""),
                }
            )
        return paginator.get_paginated_response(rows)

    @extend_schema(request=dict, responses={201: dict})
    @transaction.atomic
    def post(self, request, collection_id):
        collection = self._collection(request, collection_id)
        if not has(request.user, "collection.manage"):
            raise PermissionDenied()
        cached, idempotency_row = replay_or_reserve(request)
        if cached is not None:
            return cached
        from learning_logs.collections import add_item

        try:
            item = add_item(
                request.user,
                collection.pk,
                request.data.get("kind", ""),
                request.data.get("object_id"),
            )
        except (Topic.DoesNotExist, Entry.DoesNotExist, Collection.DoesNotExist) as exc:
            raise NotFound() from exc
        except DjangoValidationError as exc:
            raise ValidationError(str(exc)) from exc
        except (ValueError, TypeError) as exc:
            raise ValidationError(
                {"object_id": "Choose an owned topic or entry."}
            ) from exc
        response = Response(
            {
                "id": item.pk,
                "kind": item.content_type.model,
                "object_id": item.object_id,
            },
            status=201,
        )
        store_response(idempotency_row, response)
        return response


class CollectionItemDeleteView(CollectionItemsAccess, APIView):
    authentication_classes = [ApiTokenAuthentication, ApiSessionAuthentication]
    permission_classes = [IsAuthenticated, ScopedReadWrite]
    throttle_classes = [UserMinuteThrottle]

    @extend_schema(responses={204: None})
    def delete(self, request, collection_id, item_id=None):
        if item_id is None:
            raise NotFound()
        collection = self._collection(request, collection_id)
        if not has(request.user, "collection.manage"):
            raise PermissionDenied()
        try:
            item = CollectionItem.objects.get(pk=item_id, collection=collection)
        except CollectionItem.DoesNotExist as exc:
            raise NotFound() from exc
        item.delete()
        return Response(status=204)


class SearchView(APIView):
    authentication_classes = [ApiTokenAuthentication, ApiSessionAuthentication]
    permission_classes = [IsAuthenticated, ScopedReadWrite]
    throttle_classes = [UserMinuteThrottle]

    @extend_schema(
        parameters=[OpenApiParameter("q", str, required=True)], responses={200: dict}
    )
    def get(self, request):
        if not feature_enabled("rest_api", user=request.user):
            raise Http404
        if not feature_enabled("search", user=request.user):
            raise Http404
        if not has_all(request.user, ("topic.view", "entry.view")):
            raise PermissionDenied()
        query = request.query_params.get("q", "")[:200]
        results = search_documents(request.user, query)
        paginator = SearchCursorPagination()
        page = paginator.paginate_queryset(results, request, view=self)
        rows = [
            {
                "title": row.title,
                "kind": row.content_type.model,
                "object_id": row.object_id,
                "snippet": (row.body_text or "")[:240],
            }
            for row in page
        ]
        return paginator.get_paginated_response(rows)


class DueReviewsView(APIView):
    authentication_classes = [ApiTokenAuthentication, ApiSessionAuthentication]
    permission_classes = [IsAuthenticated, ScopedReadWrite]
    throttle_classes = [UserMinuteThrottle]

    @extend_schema(responses={200: dict})
    def get(self, request):
        if not feature_enabled("rest_api", user=request.user):
            raise Http404
        if not feature_enabled("flashcards", user=request.user):
            raise Http404
        if not has(request.user, "quiz.view"):
            raise PermissionDenied()
        now = timezone.now()
        cards = Card.objects.filter(
            deck__owner=request.user,
            due_at__lte=now,
            state__in=[Card.State.LEARNING, Card.State.REVIEW],
        ).order_by("due_at", "pk")
        paginator = DueReviewCursorPagination()
        page = paginator.paginate_queryset(cards, request, view=self)
        return paginator.get_paginated_response(CardSerializer(page, many=True).data)
