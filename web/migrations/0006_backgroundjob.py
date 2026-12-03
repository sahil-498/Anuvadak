from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('web', '0005_terminal_access'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(
            name='BackgroundJob',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('operation', models.CharField(choices=[('prepare', 'Prepare specification'), ('build', 'Build approved revision')], max_length=16)),
                ('revision', models.PositiveIntegerField()),
                ('status', models.CharField(choices=[('queued', 'Queued'), ('running', 'Running'), ('succeeded', 'Succeeded'), ('failed', 'Failed'), ('interrupted', 'Interrupted')], db_index=True, default='queued', max_length=16)),
                ('attempts', models.PositiveIntegerField(default=0)),
                ('claim_token', models.CharField(blank=True, default='', max_length=64)),
                ('request_key', models.CharField(blank=True, max_length=64, null=True)),
                ('heartbeat_at', models.DateTimeField(blank=True, null=True)),
                ('lease_until', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('error_code', models.CharField(blank=True, default='', max_length=64)),
                ('draft', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='background_jobs', to='web.specdraft')),
                ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='background_jobs', to=settings.AUTH_USER_MODEL)),
                ('result', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='background_jobs', to='web.generationrequest')),
            ],
            options={'constraints': [models.UniqueConstraint(condition=models.Q(('status__in', ['queued', 'running', 'interrupted'])), fields=('draft', 'operation', 'revision'), name='web_one_active_revision_job'), models.UniqueConstraint(condition=models.Q(('request_key__isnull', False)), fields=('owner', 'request_key'), name='web_unique_job_request_key')]},
        ),
    ]
