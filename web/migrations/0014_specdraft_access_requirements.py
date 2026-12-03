from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("web", "0013_prompt_language")]

    operations = [
        migrations.AddField(
            model_name="specdraft", name="access_requirements",
            field=models.JSONField(default=None, null=True),
        ),
        migrations.AlterField(
            model_name="specdraft", name="access_requirements",
            field=models.JSONField(default=list, null=True),
        ),
    ]
