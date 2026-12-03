from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('web', '0008_jobmeasurement')]
    operations = [migrations.CreateModel(name='WorkerHeartbeat', fields=[
        ('worker_id', models.CharField(max_length=32, primary_key=True, serialize=False)),
        ('seen_at', models.DateTimeField(db_index=True)),
    ])]
