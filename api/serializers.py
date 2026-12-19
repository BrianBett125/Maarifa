from rest_framework import serializers
from learning_logs.models import Bookmark, Collection, Entry, Tag, Topic
from assessment.models import Card, Deck


class TopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = Topic
        fields = ["id", "text", "version", "date_added", "workflow_state_id"]
        read_only_fields = ["id", "version", "date_added", "workflow_state_id"]


class EntrySerializer(serializers.ModelSerializer):
    topic = serializers.PrimaryKeyRelatedField(queryset=Topic.objects.all())

    class Meta:
        model = Entry
        fields = [
            "id",
            "topic",
            "title",
            "body_markdown",
            "body_html",
            "version",
            "date_added",
            "updated_at",
        ]
        read_only_fields = ["id", "body_html", "version", "date_added", "updated_at"]


class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "slug", "color", "created_at"]
        read_only_fields = ["id", "slug", "created_at"]


class CollectionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Collection
        fields = ["id", "name", "parent", "position", "created_at"]
        read_only_fields = ["id", "created_at"]


class BookmarkSerializer(serializers.ModelSerializer):
    class Meta:
        model = Bookmark
        fields = ["id", "content_type", "object_id", "created_at"]
        read_only_fields = ["id", "created_at"]


class DeckSerializer(serializers.ModelSerializer):
    class Meta:
        model = Deck
        fields = ["id", "name", "topic", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class CardSerializer(serializers.ModelSerializer):
    class Meta:
        model = Card
        fields = [
            "id",
            "deck",
            "kind",
            "front_md",
            "back_md",
            "source_entry",
            "state",
            "due_at",
            "reps",
            "lapses",
        ]
        read_only_fields = ["id", "state", "due_at", "reps", "lapses"]
