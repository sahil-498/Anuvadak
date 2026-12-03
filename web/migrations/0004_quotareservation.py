from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("web", "0003_specdraft_generationrequest_draft"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="QuotaReservation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("quota_date", models.DateField()),
                ("slot", models.PositiveIntegerField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("draft", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="quota_reservation", to="web.specdraft")),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="quota_reservations", to=settings.AUTH_USER_MODEL)),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("owner", "quota_date", "slot"), name="web_quota_owner_date_slot"), models.CheckConstraint(condition=models.Q(slot__gte=1), name="web_quota_slot_positive")]},
        ),
    ]
