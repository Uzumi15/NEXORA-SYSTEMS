"""Interactive setup, safe to resume after Ctrl+C."""

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from core.db import audit, first


class Command(BaseCommand):
    help = "Первичная настройка администратора и выбор набора данных"

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--demo", action="store_true")
        mode.add_argument("--empty", action="store_true")

    def handle(self, demo=False, empty=False, **options):
        admins = User.objects.filter(is_superuser=True, is_active=True).order_by("id")
        if not admins.exists():
            self.stdout.write("Создайте своего администратора. Почту можно пропустить.")
            call_command("createsuperuser", interactive=True)
        admin = admins.first()
        if not admin:
            raise CommandError("Администратор не создан.")
        if not first("SELECT id FROM factors WHERE id=%s", admin.pk):
            call_command("mfa", username=admin.username)
        fresh = not first("SELECT id FROM customers") and not first(
            "SELECT id FROM audit WHERE event=%s", "Выбрана пустая CRM"
        )
        if fresh and not demo and not empty:
            reply = input("Добавить 20 учебных клиентов и 30 заявок? [Д/н] ").strip().lower()
            demo = reply in ("", "y", "yes", "д", "да")
        if demo:
            call_command("seed_demo")
        elif fresh:
            audit(admin, "Выбрана пустая CRM")
