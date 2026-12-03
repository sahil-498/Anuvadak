import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('web', '0014_specdraft_access_requirements')]
    operations = [migrations.CreateModel(
        name='RequirementEvidence',
        fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('revision', models.PositiveIntegerField()),
            ('input_hash', models.CharField(max_length=64)),
            ('spec_hash', models.CharField(max_length=64)),
            ('requirement_id', models.CharField(max_length=32)),
            ('check_id', models.CharField(max_length=64)),
            ('outcome', models.CharField(max_length=16)),
            ('scope', models.CharField(max_length=240)),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('draft', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='requirement_evidence', to='web.specdraft')),
        ],
    )]
