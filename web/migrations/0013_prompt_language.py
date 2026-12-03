from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('web', '0012_deploymenthelprequest')]
    operations = [
        migrations.AddField(model_name='specdraft', name='prompt_locale', field=models.CharField(default='en', max_length=5)),
        migrations.AddField(model_name='specdraft', name='interpreted_prompt', field=models.TextField(blank=True, default='')),
        migrations.AddField(model_name='specdraft', name='interpretation_confirmed', field=models.BooleanField(default=False)),
    ]
