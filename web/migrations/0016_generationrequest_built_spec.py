from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("web", "0015_requirementevidence")]
    operations = [
        migrations.AddField(
            model_name="generationrequest",
            name="built_spec",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
