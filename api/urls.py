from django.urls import include, path
from rest_framework.routers import DefaultRouter
from . import views, token_views
from .schema_views import FlaggedSchemaView, FlaggedSwaggerView

router = DefaultRouter()
router.register("topics", views.TopicViewSet, basename="api-topic")
router.register("entries", views.EntryViewSet, basename="api-entry")
router.register("tags", views.TagViewSet, basename="api-tag")
router.register("collections", views.CollectionViewSet, basename="api-collection")
router.register("bookmarks", views.BookmarkViewSet, basename="api-bookmark")
router.register("decks", views.DeckViewSet, basename="api-deck")
router.register("cards", views.CardViewSet, basename="api-card")

urlpatterns = [
    path("schema/", FlaggedSchemaView.as_view(), name="api-schema"),
    path("docs/", FlaggedSwaggerView.as_view(url_name="api-schema"), name="api-docs"),
    path("v1/", include(router.urls)),
    path("v1/search/", views.SearchView.as_view(), name="api-search"),
    path("v1/reviews/due/", views.DueReviewsView.as_view(), name="api-reviews-due"),
    path(
        "v1/collections/<int:collection_id>/items/",
        views.CollectionItemsView.as_view(),
        name="api-collection-items",
    ),
    path(
        "v1/collections/<int:collection_id>/items/<int:item_id>/",
        views.CollectionItemDeleteView.as_view(),
        name="api-collection-item",
    ),
    path("tokens/", token_views.tokens, name="api-tokens"),
    path(
        "tokens/<int:token_id>/revoke/",
        token_views.revoke_token,
        name="api-token-revoke",
    ),
]
