from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [("web", "0004_quotareservation"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(name="TerminalAccess", fields=[("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID"))], options={"managed": False, "default_permissions": (), "permissions": [("can_query_terminal", "Can query the SQL demo"), ("can_modify_terminal", "Can modify the SQL demo")]}),
        migrations.CreateModel(name="TerminalPending", fields=[("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")), ("session_key", models.CharField(db_index=True, max_length=64)), ("token_hash", models.CharField(max_length=64, unique=True)), ("sql", models.TextField()), ("expires_at", models.DateTimeField()), ("claimed", models.BooleanField(default=False)), ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL))], options={"constraints": [models.UniqueConstraint(fields=["user", "session_key"], name="web_terminal_pending_session")]}),
    ]
