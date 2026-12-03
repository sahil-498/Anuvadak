from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("web", "0002_generationrequest_owner"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SpecDraft",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("original_prompt", models.TextField()),
                ("selected_theme", models.CharField(max_length=32)),
                ("spec", models.JSONField(blank=True, null=True)),
                ("client_ip", models.CharField(db_index=True, max_length=64)),
                ("source", models.CharField(blank=True, default="", max_length=32)),
                ("usage", models.JSONField(default=dict)),
                ("state", models.CharField(choices=[("preparing", "Preparing"), ("preparation_failed", "Preparation failed"), ("ready", "Ready for review"), ("building", "Building"), ("built", "Built"), ("failed", "Build failed; retry available")], default="preparing", max_length=32)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("error_message", models.CharField(blank=True, default="", max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="spec_drafts", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddField(
            model_name="generationrequest", name="draft",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="builds", to="web.specdraft"),
        ),
        migrations.AddField(
            model_name="generationrequest", name="draft_revision",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
