from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.contrib.postgres.indexes import GinIndex, GistIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models


class SearchDocument(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    title = models.CharField(max_length=200)
    body_text = models.TextField(blank=True)
    tsv = SearchVectorField(null=True, editable=False)
    updated_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['owner', 'content_type', 'object_id'], name='search_document_owner_object_uniq'
        )]
        indexes = [
            GinIndex(fields=['tsv'], name='search_document_tsv_gin'),
            GistIndex(fields=['title'], opclasses=['gist_trgm_ops'], name='search_document_title_trgm'),
            GistIndex(fields=['body_text'], opclasses=['gist_trgm_ops'], name='search_document_body_trgm'),
            models.Index(fields=['owner', 'updated_at'], name='search_document_owner_updated'),
        ]
