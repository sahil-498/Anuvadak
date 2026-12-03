import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('web', '0011_emailsignupchallenge'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name='DeploymentHelpRequest', fields=[
        ('reference', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
        ('request_key', models.UUIDField()),
        ('reply_email', models.EmailField(max_length=254)),
        ('issue', models.TextField(max_length=4000)),
        ('platform', models.CharField(blank=True, max_length=80)),
        ('status', models.CharField(choices=[('new', 'New'), ('in_review', 'In review'), ('resolved', 'Resolved')], default='new', max_length=16)),
        ('created_at', models.DateTimeField(auto_now_add=True)),
        ('updated_at', models.DateTimeField(auto_now=True)),
        ('build', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='deployment_help_requests', to='web.generationrequest')),
        ('owner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='deployment_help_requests', to=settings.AUTH_USER_MODEL)),
    ], options={'ordering': ['-created_at'], 'constraints': [models.UniqueConstraint(fields=('owner', 'request_key'), name='web_help_owner_request_key')]})]
