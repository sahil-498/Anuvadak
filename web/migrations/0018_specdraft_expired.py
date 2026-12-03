from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("web", "0017_terminalqueryattempt")]
    operations = [
        migrations.AddField(
            model_name="backgroundjob",
            name="published_attempt",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AlterField(
            model_name="specdraft",
            name="state",
            field=models.CharField(
                choices=[
                    ("preparing", "Preparing"), ("preparation_failed", "Preparation failed"),
                    ("ready", "Ready for review"), ("building", "Building"), ("built", "Built"),
                    ("expired", "Draft contents expired"), ("failed", "Build failed; retry available"),
                ],
                default="preparing",
                max_length=32,
            ),
        ),
    ]
