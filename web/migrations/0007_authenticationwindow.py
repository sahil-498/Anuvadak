from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('web', '0006_backgroundjob')]

    operations = [migrations.CreateModel(
        name='AuthenticationWindow',
        fields=[('key', models.CharField(max_length=64, primary_key=True, serialize=False)),
                ('started_at', models.DateTimeField(db_index=True)),
                ('attempts', models.PositiveIntegerField())],
    )]
