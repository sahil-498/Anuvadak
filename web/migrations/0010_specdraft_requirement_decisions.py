from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('web', '0009_workerheartbeat')]
    operations = [migrations.AddField(model_name='specdraft', name='requirement_decisions',
                                      field=models.JSONField(default=dict))]
