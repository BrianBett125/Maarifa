from django.contrib import admin

from .models import Attachment, Entry, EntryTemplate, Topic

admin.site.register(Topic)
admin.site.register(Entry)
admin.site.register(Attachment)
admin.site.register(EntryTemplate)

# Register your models here.
