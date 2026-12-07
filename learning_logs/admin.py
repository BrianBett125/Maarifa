from django.contrib import admin

from .models import Attachment, Entry, Topic

admin.site.register(Topic)
admin.site.register(Entry)
admin.site.register(Attachment)

# Register your models here.
