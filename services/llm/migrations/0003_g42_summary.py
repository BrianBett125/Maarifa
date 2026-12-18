from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('llm_gateway', '0002_embedding_llm_embedding_vector_hnsw'),
        ('learning_logs', '0019_merge_20261216_2309'),
    ]

    operations = [
        migrations.CreateModel(
            name='Summary',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('text', models.TextField()),
                ('key_points', models.JSONField(default=list)),
                ('prompt_version', models.CharField(default='1', max_length=24)),
                ('model', models.CharField(blank=True, max_length=120)),
                ('content_hash', models.CharField(max_length=64)),
                ('request_id', models.UUIDField(blank=True, null=True, unique=True)),
                ('status', models.CharField(choices=[('pending', 'Pending'), ('ready', 'Ready'), ('failed', 'Failed')], default='pending', max_length=12)),
                ('error_code', models.CharField(blank=True, max_length=32)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('entry', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='ai_summary', to='learning_logs.entry')),
            ],
        ),
    ]
