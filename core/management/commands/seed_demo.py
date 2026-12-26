"""Populate a fresh installation with fictional records through the CRM services."""

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core import orders
from core.db import audit, first, get, insert, now, rows, seal, update

STAFF = (
    ("demo-anna", "manager"),
    ("demo-oleg", "manager"),
    ("demo-ira", "manager"),
    ("demo-editor", "catalog"),
    ("demo-audit", "auditor"),
)
NAMES = ("Арина", "Глеб", "Дарья", "Егор", "Лилия", "Матвей", "Майя", "Лев", "Яна", "Роман")
FAMILIES = (("Орлова", "Орлов"), ("Лесная", "Лесной"))
MESSAGES = (
    "Нужна консультация по конфигурации для нового офиса.",
    "Подготовьте предложение для команды из 40 человек.",
    "Хотим оценить срок внедрения и стоимость обслуживания.",
    "Можно запланировать передачу данных на выходные?",
    "Просим уточнить требования к размещению в серверной.",
)


class Command(BaseCommand):
    help = "Добавить демонстрационные данные в пустую CRM один раз"

    @transaction.atomic
    def handle(self, **options):
        if first("SELECT id FROM audit WHERE event=%s", "Демонстрационная база создана"):
            self.stdout.write("Демонстрационные записи уже добавлены.")
            return
        if first("SELECT id FROM customers") or first("SELECT id FROM orders"):
            raise CommandError("В CRM уже есть данные. Используйте отдельную чистую установку.")
        admin = User.objects.filter(is_active=True, is_superuser=True).first()
        if not admin:
            raise CommandError("Сначала создайте администратора.")
        products = rows("SELECT id FROM products WHERE active=1 ORDER BY id")
        if not products or User.objects.filter(username__in=[name for name, _ in STAFF]).exists():
            raise CommandError("Нужен непустой каталог и свободные имена демосотрудников.")
        team = []
        for name, role in STAFF:
            member = User.objects.create_user(username=name, password=None)
            member.groups.add(Group.objects.get(name=role))
            team.append(member)
        for i in range(30):
            c = i % 20
            data = dict(
                name=f"{NAMES[c % 10]} {FAMILIES[c // 10][c % 2]}",
                email=f"client{c + 1:02d}@example.invalid",
                phone=f"+7000000{c + 1:04d}",
                product=products[i % len(products)]["id"],
                message=MESSAGES[i % 5],
            )
            if i == 29:
                data["phone"] = "+70000009999"
            pk = orders.create(data)
            stage = (i + 1) % 5
            if stage == 0:
                continue
            manager = team[i % 3]
            orders.assign(admin, get("orders", pk), manager.pk, "Назначение по направлению")
            if stage in (2, 3):
                orders.transition(manager, get("orders", pk), "IN_PROGRESS", "")
                insert(
                    "notes",
                    ticket=pk,
                    body=seal("Согласовали состав работ. Подготовить расчёт."),
                    author=manager.pk,
                    at=now(),
                )
            if stage in (3, 4):
                orders.transition(
                    manager,
                    get("orders", pk),
                    "COMPLETED" if stage == 3 else "CANCELLED",
                    "Консультация проведена" if stage == 3 else "Клиент отложил проект",
                )
            elif i < 12:
                update(
                    "orders", pk, created=now() - 86400, due=now() + (-3600 if stage == 1 else 3600)
                )
        orders.reminders()
        audit(admin, "Демонстрационная база создана")
        self.stdout.write("Добавлены 5 сотрудников, 20 клиентов и 30 заявок.")
