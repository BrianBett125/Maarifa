"""Phase 12: the append-only ``AuditRecord`` table.

Every configuration write, every rejected config read, and every login or logout
writes one row here through ``core.audit``. The table is append-only by
contract: ``AuditRecord.save``/``delete`` and the manager's ``update``/``delete``
all raise ``AuditRecordImmutable``, so no application code path can rewrite or
remove a row.

``actor`` is ``SET_NULL`` rather than ``CASCADE`` on purpose: removing a user
must not erase the record of what that user did.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0011_seed_notifications_schedules'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AuditRecord',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('action', models.CharField(db_index=True, help_text="The operation, for example 'setting.write' or 'auth.login'.", max_length=100)),
                ('target', models.CharField(blank=True, help_text='The object acted on, named by its key, name, or codename.', max_length=300)),
                ('before', models.JSONField(blank=True, help_text='The event fields before a delete; null for a write.', null=True)),
                ('after', models.JSONField(blank=True, help_text='The event fields after a write; null for a delete.', null=True)),
                ('request_id', models.CharField(blank=True, db_index=True, help_text='Correlates every row written by one request.', max_length=64)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('actor', models.ForeignKey(blank=True, help_text='The authenticated user who acted, when there was one.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='audit_records', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-created_at', '-id'],
                'indexes': [models.Index(fields=['action', 'created_at'], name='auditrecord_action_time_idx')],
            },
        ),
    ]
