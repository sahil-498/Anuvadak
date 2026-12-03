from django.core.management.base import BaseCommand, CommandError
from web.terminal_sql import initialize

class Command(BaseCommand):
    help = "Initialize the separate Terminal.SQL demo database."

    def handle(self, *args, **options):
        try:
            initialize()
        except Exception as exc:
            raise CommandError("The demo database could not be initialized.") from exc
        self.stdout.write("Terminal.SQL demo database initialized.")
