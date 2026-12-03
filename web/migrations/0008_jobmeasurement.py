import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('web', '0007_authenticationwindow')]
    operations = [migrations.CreateModel(name='JobMeasurement', fields=[
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('recorded_at', models.DateTimeField(db_index=True)),
        ('values', models.JSONField(default=dict)),
        ('job', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='measurement', to='web.backgroundjob')),
    ])]
