def preserve_unavailable_entry_link(sender, instance, **kwargs):
    """Remember that a purged source once existed before SET_NULL clears the FK."""
    from .models import Lesson

    Lesson.objects.filter(entry_id=instance.pk).update(entry_unavailable=True)
