"""Initial migration for the core app.

The core app owns the database-driven configuration engine (settings, feature
flags, workflows). No models exist yet -- Phase 7a introduces ``Setting`` -- but
this migration anchors the app in Django's migration history so every later
migration depends on a stable ``0001_initial``.
"""

from django.db import migrations


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = []
