import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('web', '0010_specdraft_requirement_decisions')]
    operations = [migrations.CreateModel(name='EmailSignupChallenge', fields=[
        ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
        ('username', models.CharField(max_length=150)),
        ('email', models.EmailField(max_length=254)),
        ('password_hash', models.CharField(max_length=128)),
        ('code_digest', models.CharField(max_length=64)),
        ('expires_at', models.DateTimeField()),
        ('last_sent_at', models.DateTimeField()),
        ('attempts', models.PositiveSmallIntegerField(default=0)),
        ('send_count', models.PositiveSmallIntegerField(default=1)),
        ('consumed', models.BooleanField(default=False)),
        ('decoy', models.BooleanField(default=False)),
    ])]
