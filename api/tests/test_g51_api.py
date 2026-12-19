import copy
import uuid
from datetime import timedelta

import jsonschema
import pytest
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from api.authentication import issue_token
from api.models import ApiToken
from assessment.models import Card, Deck
from core.models import FeatureFlag, Setting
from core.rbac import assign_owner_role
from learning_logs.collections import add_item, create_collection
from learning_logs.models import Bookmark, Entry, Topic
from learning_logs.tagging import get_or_create_tag

pytestmark = pytest.mark.django_db


def issue_client(user, *, scopes="write"):
    raw, digest, prefix = issue_token()
    token = ApiToken.objects.create(
        user=user,
        name="acceptance client",
        key_hash=digest,
        prefix=prefix,
        scopes=scopes,
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
    return client, raw, token


def _resolve_openapi_schema(schema, components):
    if isinstance(schema, list):
        return [_resolve_openapi_schema(item, components) for item in schema]
    if not isinstance(schema, dict):
        return schema
    schema = copy.deepcopy(schema)
    if "$ref" in schema:
        ref = schema.pop("$ref")
        path = ref.removeprefix("#/components/schemas/").split("/")
        resolved = components
        for part in path:
            resolved = resolved[part]
        merged = _resolve_openapi_schema(resolved, components)
        merged.update(schema)
        schema = merged
    for key, value in list(schema.items()):
        schema[key] = _resolve_openapi_schema(value, components)
    if schema.pop("nullable", False) and "type" in schema:
        current_type = schema["type"]
        schema["type"] = (
            [*current_type, "null"]
            if isinstance(current_type, list)
            else [current_type, "null"]
        )
    return schema


def test_cross_user_route_walk_returns_404_for_every_owned_detail(
    api_user, other_api_user, api_client, owned_content
):
    foreign = owned_content
    collection_item = add_item(
        other_api_user, foreign["collection"].pk, "entry", foreign["entry"].pk
    )
    urls = {
        "topic": f"/api/v1/topics/{foreign['topic'].pk}/",
        "entry": f"/api/v1/entries/{foreign['entry'].pk}/",
        "tag": f"/api/v1/tags/{foreign['tag'].pk}/",
        "collection": f"/api/v1/collections/{foreign['collection'].pk}/",
        "bookmark": f"/api/v1/bookmarks/{foreign['bookmark'].pk}/",
        "deck": f"/api/v1/decks/{foreign['deck'].pk}/",
        "card": f"/api/v1/cards/{foreign['card'].pk}/",
    }
    for resource, route in urls.items():
        assert api_client.get(route).status_code == 404
        if resource != "bookmark":
            assert (
                api_client.patch(route, {"name": "attack"}, format="json").status_code
                == 404
            )
        assert api_client.delete(route).status_code == 404

    assert (
        api_client.get(
            f"/api/v1/collections/{foreign['collection'].pk}/items/"
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            f"/api/v1/collections/{foreign['collection'].pk}/items/",
            {"kind": "entry", "object_id": foreign["entry"].pk},
            format="json",
        ).status_code
        == 404
    )
    assert (
        api_client.delete(
            f"/api/v1/collections/{foreign['collection'].pk}/items/{collection_item.pk}/"
        ).status_code
        == 404
    )
    own_collection_route = "/api/v1/collections/"
    foreign_topic_route = "/api/v1/entries/"
    content_type = ContentType.objects.get_for_model(foreign["topic"])
    owned_collection_for_route = create_collection(api_user, "Owned collection")
    assert (
        api_client.post(
            foreign_topic_route,
            {"topic": foreign["topic"].pk, "title": "IDOR", "body_markdown": "x"},
            format="json",
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            own_collection_route,
            {"name": "Invalid parent", "parent": foreign["collection"].pk},
            format="json",
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            "/api/v1/bookmarks/",
            {"content_type": content_type.pk, "object_id": foreign["topic"].pk},
            format="json",
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            "/api/v1/decks/",
            {"name": "IDOR", "topic": foreign["topic"].pk},
            format="json",
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            f"/api/v1/collections/{owned_collection_for_route.pk}/items/",
            {"kind": "entry", "object_id": foreign["entry"].pk},
            format="json",
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            "/api/v1/cards/",
            {
                "deck": foreign["deck"].pk,
                "kind": "basic",
                "front_md": "x",
                "back_md": "y",
            },
            format="json",
        ).status_code
        == 404
    )

    own_topic = Topic.objects.create(owner=api_user, text="My topic")
    own_entry = Entry.objects.create(
        topic=own_topic, title="My entry", body_markdown="My body"
    )
    own_tag = get_or_create_tag(api_user, "Mine")
    own_collection = create_collection(api_user, "Mine")
    own_deck = Deck.objects.create(owner=api_user, name="Mine")
    own_card = Card.objects.create(
        deck=own_deck,
        front_md="Q",
        back_md="A",
        state=Card.State.REVIEW,
        due_at=timezone.now() - timedelta(minutes=1),
    )
    own_bookmark = Bookmark.objects.create(
        owner=api_user,
        content_type=ContentType.objects.get_for_model(own_topic),
        object_id=own_topic.pk,
    )
    owned_lists = {
        "topics": api_client.get("/api/v1/topics/").json()["results"],
        "entries": api_client.get("/api/v1/entries/").json()["results"],
        "tags": api_client.get("/api/v1/tags/").json()["results"],
        "collections": api_client.get("/api/v1/collections/").json()["results"],
        "bookmarks": api_client.get("/api/v1/bookmarks/").json()["results"],
        "decks": api_client.get("/api/v1/decks/").json()["results"],
        "cards": api_client.get("/api/v1/cards/").json()["results"],
    }
    foreign_resource = {
        "topics": "topic",
        "entries": "entry",
        "tags": "tag",
        "collections": "collection",
        "bookmarks": "bookmark",
        "decks": "deck",
        "cards": "card",
    }
    for resource, rows in owned_lists.items():
        assert foreign[foreign_resource[resource]].pk not in {row["id"] for row in rows}
    due = api_client.get("/api/v1/reviews/due/").json()["results"]
    assert [row["id"] for row in due] == [own_card.pk]
    search = api_client.get("/api/v1/search/", {"q": "Private"}).json()["results"]
    assert not any(
        row["object_id"] in (foreign["topic"].pk, foreign["entry"].pk) for row in search
    )
    assert own_tag.owner_id == api_user.pk and own_entry.topic_id == own_topic.pk
    assert (
        own_collection.owner_id == api_user.pk and own_bookmark.owner_id == api_user.pk
    )


def test_token_screen_shows_key_once_and_revocation_is_immediate(
    api_user, api_enabled, client, caplog
):
    client.force_login(api_user)
    creation_key = uuid.uuid4()
    payload = {
        "name": "CLI token",
        "scopes": "read",
        "expires_days": "",
        "creation_key": str(creation_key),
    }
    response = client.post("/api/tokens/", payload)
    assert response.status_code == 200
    raw = response.context["issued_token"]
    token = ApiToken.objects.get(user=api_user, creation_key=creation_key)
    assert token.key_hash != raw
    import hashlib

    assert token.key_hash == hashlib.sha256(raw.encode()).hexdigest()

    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
    assert api.get("/api/v1/topics/").status_code == 200
    replay = client.post("/api/tokens/", payload)
    assert replay.context["issued_token"] is None
    assert ApiToken.objects.filter(user=api_user).count() == 1

    revoke = client.post(f"/api/tokens/{token.pk}/revoke/")
    assert revoke.status_code == 302
    assert api.get("/api/v1/topics/").status_code == 401
    assert raw not in caplog.text


def test_expired_tokens_are_rejected(api_user, api_client):
    token = ApiToken.objects.get(user=api_user)
    token.expires_at = timezone.now() - timedelta(seconds=1)
    token.save(update_fields=["expires_at"])
    response = api_client.get("/api/v1/topics/")
    assert response.status_code == 401


def test_user_limit_is_dynamic_and_returns_retry_after(api_user, api_client):
    Setting.objects.update_or_create(
        key="api.rate_limit_per_min",
        scope_type="user",
        scope_id=api_user.pk,
        defaults={"value": 1, "value_type": "int"},
    )
    cache.clear()
    assert api_client.get("/api/v1/topics/").status_code == 200
    limited = api_client.get("/api/v1/topics/")
    assert limited.status_code == 429
    assert int(limited["Retry-After"]) >= 1

    Setting.objects.filter(
        key="api.rate_limit_per_min", scope_type="user", scope_id=api_user.pk
    ).update(value=2)
    cache.clear()
    assert api_client.get("/api/v1/topics/").status_code == 200
    assert api_client.get("/api/v1/topics/").status_code == 200
    assert api_client.get("/api/v1/topics/").status_code == 429
    themed = api_client.get("/api/v1/topics/", HTTP_ACCEPT="text/html")
    assert themed.status_code == 429
    assert themed["Content-Type"].startswith("text/html")
    assert b"mf-alert" in themed.content


def test_session_auth_works_and_enforces_csrf(api_user, api_enabled):
    session = APIClient(enforce_csrf_checks=True)
    assert session.login(username=api_user.username, password="strong-pass-123")
    assert session.get("/api/v1/topics/").status_code == 200
    assert (
        session.post("/api/v1/topics/", {"text": "No CSRF"}, format="json").status_code
        == 403
    )
    csrf_page = session.get("/settings/")
    csrf = csrf_page.cookies["csrftoken"].value
    created = session.post(
        "/api/v1/topics/", {"text": "Session API"}, format="json", HTTP_X_CSRFTOKEN=csrf
    )
    assert created.status_code == 201


def test_idempotency_and_entry_etag_prevent_duplicate_or_stale_writes(
    api_user, api_client
):
    key = "topic-create-unique-1"
    first = api_client.post(
        "/api/v1/topics/",
        {"text": "Idempotent topic"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )
    replay = api_client.post(
        "/api/v1/topics/",
        {"text": "Idempotent topic"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )
    assert first.status_code == 201
    assert replay.status_code == 201
    assert first.json()["id"] == replay.json()["id"]
    assert Topic.objects.filter(owner=api_user, text="Idempotent topic").count() == 1
    conflict = api_client.post(
        "/api/v1/topics/",
        {"text": "Different body"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )
    assert conflict.status_code == 400

    topic = Topic.objects.create(owner=api_user, text="Versioned")
    entry = Entry.objects.create(topic=topic, title="Before", body_markdown="Before")
    fetched = api_client.get(f"/api/v1/entries/{entry.pk}/")
    assert fetched.status_code == 200 and fetched["ETag"] == '"1"'
    update = api_client.patch(
        f"/api/v1/entries/{entry.pk}/",
        {"title": "After"},
        format="json",
        HTTP_IF_MATCH='"1"',
    )
    assert update.status_code == 200 and update["ETag"] == '"2"'
    stale = api_client.patch(
        f"/api/v1/entries/{entry.pk}/",
        {"title": "Stale"},
        format="json",
        HTTP_IF_MATCH='"1"',
    )
    assert stale.status_code == 412


def test_topic_list_response_matches_openapi_schema(api_user, api_client):
    Topic.objects.create(owner=api_user, text="Schema topic")
    response = api_client.get("/api/v1/topics/")
    assert response.status_code == 200
    schema = SchemaGenerator().get_schema(request=None, public=True)
    operation = schema["paths"]["/api/v1/topics/"]["get"]
    response_schema = operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ]
    response_schema = _resolve_openapi_schema(
        response_schema, schema["components"]["schemas"]
    )
    jsonschema.validate(response.json(), response_schema)


def _assert_response_matches_schema(spec, path, method, response):
    actual_parts = path.strip("/").split("/")
    schema_path = next(
        candidate
        for candidate in spec["paths"]
        if len(candidate.strip("/").split("/")) == len(actual_parts)
        and all(
            expected == actual or (expected.startswith("{") and expected.endswith("}"))
            for expected, actual in zip(candidate.strip("/").split("/"), actual_parts)
        )
    )
    operation = spec["paths"][schema_path][method.lower()]
    response_schema = operation["responses"][str(response.status_code)]["content"][
        "application/json"
    ]["schema"]
    response_schema = _resolve_openapi_schema(
        response_schema, spec["components"]["schemas"]
    )
    jsonschema.validate(response.json(), response_schema)


def test_all_resource_response_shapes_match_openapi(api_user, api_client):
    topic = Topic.objects.create(owner=api_user, text="Contract topic")
    entry = Entry.objects.create(
        topic=topic, title="Contract entry", body_markdown="Contract body"
    )
    collection = create_collection(api_user, "Contract collection")
    deck = Deck.objects.create(owner=api_user, name="Contract deck")
    card = Card.objects.create(
        deck=deck,
        front_md="Question",
        back_md="Answer",
        state=Card.State.REVIEW,
        due_at=timezone.now() - timedelta(minutes=1),
    )
    content_type = ContentType.objects.get_for_model(topic)
    Bookmark.objects.create(
        owner=api_user, content_type=content_type, object_id=topic.pk
    )
    tag = get_or_create_tag(api_user, "Contract tag")
    spec = SchemaGenerator().get_schema(request=None, public=True)

    responses = [
        ("/api/v1/topics/", "get", api_client.get("/api/v1/topics/")),
        (
            f"/api/v1/topics/{topic.pk}/",
            "get",
            api_client.get(f"/api/v1/topics/{topic.pk}/"),
        ),
        ("/api/v1/entries/", "get", api_client.get("/api/v1/entries/")),
        (
            f"/api/v1/entries/{entry.pk}/",
            "get",
            api_client.get(f"/api/v1/entries/{entry.pk}/"),
        ),
        ("/api/v1/tags/", "get", api_client.get("/api/v1/tags/")),
        (f"/api/v1/tags/{tag.pk}/", "get", api_client.get(f"/api/v1/tags/{tag.pk}/")),
        ("/api/v1/collections/", "get", api_client.get("/api/v1/collections/")),
        (
            f"/api/v1/collections/{collection.pk}/",
            "get",
            api_client.get(f"/api/v1/collections/{collection.pk}/"),
        ),
        ("/api/v1/bookmarks/", "get", api_client.get("/api/v1/bookmarks/")),
        ("/api/v1/decks/", "get", api_client.get("/api/v1/decks/")),
        (
            f"/api/v1/decks/{deck.pk}/",
            "get",
            api_client.get(f"/api/v1/decks/{deck.pk}/"),
        ),
        ("/api/v1/cards/", "get", api_client.get("/api/v1/cards/")),
        (
            f"/api/v1/cards/{card.pk}/",
            "get",
            api_client.get(f"/api/v1/cards/{card.pk}/"),
        ),
        ("/api/v1/reviews/due/", "get", api_client.get("/api/v1/reviews/due/")),
        (
            "/api/v1/search/",
            "get",
            api_client.get("/api/v1/search/", {"q": "Contract"}),
        ),
    ]
    for path, method, response in responses:
        assert response.status_code == 200, (
            path,
            response.status_code,
            response.content,
        )
        _assert_response_matches_schema(spec, path, method, response)

    created_topic = api_client.post(
        "/api/v1/topics/", {"text": "Created from API"}, format="json"
    )
    created_entry = api_client.post(
        "/api/v1/entries/",
        {"topic": topic.pk, "title": "Created note", "body_markdown": "Created body"},
        format="json",
    )
    created_tag = api_client.post(
        "/api/v1/tags/", {"name": "Created tag", "color": "green"}, format="json"
    )
    created_collection = api_client.post(
        "/api/v1/collections/", {"name": "Created collection"}, format="json"
    )
    created_bookmark = api_client.post(
        "/api/v1/bookmarks/",
        {"content_type": content_type.pk, "object_id": topic.pk},
        format="json",
    )
    created_deck = api_client.post(
        "/api/v1/decks/", {"name": "Created deck"}, format="json"
    )
    created_card = api_client.post(
        "/api/v1/cards/",
        {"deck": deck.pk, "kind": "basic", "front_md": "New Q", "back_md": "New A"},
        format="json",
    )
    added_item = api_client.post(
        f"/api/v1/collections/{collection.pk}/items/",
        {"kind": "entry", "object_id": entry.pk},
        format="json",
    )
    writes = [
        ("/api/v1/topics/", "post", created_topic),
        ("/api/v1/entries/", "post", created_entry),
        ("/api/v1/tags/", "post", created_tag),
        ("/api/v1/collections/", "post", created_collection),
        ("/api/v1/bookmarks/", "post", created_bookmark),
        ("/api/v1/decks/", "post", created_deck),
        ("/api/v1/cards/", "post", created_card),
        (f"/api/v1/collections/{collection.pk}/items/", "post", added_item),
    ]
    for path, method, response in writes:
        assert response.status_code == 201, (
            path,
            response.status_code,
            response.content,
        )
        _assert_response_matches_schema(spec, path, method, response)

    entry_etag = api_client.get(f"/api/v1/entries/{entry.pk}/")["ETag"]
    entry_update = api_client.patch(
        f"/api/v1/entries/{entry.pk}/",
        {"title": "Updated title"},
        format="json",
        HTTP_IF_MATCH=entry_etag,
    )
    assert entry_update.status_code == 200
    _assert_response_matches_schema(
        spec, f"/api/v1/entries/{entry.pk}/", "patch", entry_update
    )


def test_login_attempts_are_configurable_audited_and_locked(client, api_enabled):
    Setting.objects.update_or_create(
        key="auth.login_attempts_per_min",
        scope_type="global",
        scope_id=None,
        defaults={"value": 2, "value_type": "int"},
    )
    Setting.objects.update_or_create(
        key="auth.lockout_minutes",
        scope_type="global",
        scope_id=None,
        defaults={"value": 1, "value_type": "int"},
    )
    payload = {"username": "credential-stuffing-target", "password": "wrong"}
    assert client.post("/accounts/login/", payload).status_code == 200
    assert client.post("/accounts/login/", payload).status_code == 200
    locked = client.post("/accounts/login/", payload)
    assert locked.status_code == 429
    assert int(locked["Retry-After"]) >= 1
    from core.models import AuditRecord

    assert AuditRecord.objects.filter(action="auth.login.lockout").exists()


def test_rest_api_flag_is_seeded_off_and_hides_api_and_token_settings(db, client):
    user = User.objects.create_user(
        username=f"api-off-{uuid.uuid4().hex[:10]}", password="strong-pass-123"
    )
    assign_owner_role(user)
    flag = FeatureFlag.objects.get(key="rest_api")
    assert flag.enabled is False
    api, _, _ = issue_client(user)
    assert api.get("/api/v1/topics/").status_code == 404
    assert api.get("/api/schema/").status_code == 404
    client.force_login(user)
    settings_page = client.get("/settings/")
    assert settings_page.status_code == 200
    assert b"Manage API tokens" not in settings_page.content
