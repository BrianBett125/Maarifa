import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name='OfflineChange', fields=[
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('device_id', models.UUIDField()), ('client_op_id', models.UUIDField()),
        ('payload', models.JSONField()), ('base_version', models.PositiveIntegerField(blank=True, null=True)),
        ('status', models.CharField(choices=[('applied', 'Applied'), ('conflict_copy', 'Conflict copy created'), ('rejected', 'Rejected')], max_length=20)),
        ('result', models.JSONField(default=dict)), ('applied_at', models.DateTimeField(blank=True, null=True)),
        ('created_at', models.DateTimeField(auto_now_add=True)),
        ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
    ], options={'indexes': [models.Index(fields=['user', 'created_at'], name='offline_off_user_id_1b9d25_idx')], 'constraints': [models.UniqueConstraint(fields=('user', 'client_op_id'), name='offlinechange_user_op_unique')]})]
