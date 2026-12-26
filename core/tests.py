import base64
import io
import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from PIL import Image

from .db import first, get, insert, now, reveal, rows, seal, update
from .desk import ACCESS
from .orders import assign, create, transition

DATA = dict(
    name="Клиент",
    phone="+79990000001",
    email="test@example.org",
    message="Тест",
    product=1,
    consent=True,
)
PASSWORD = "Demo." + os.urandom(12).hex()


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class Cases(TestCase):
    @classmethod
    def setUpTestData(cls):
        for name in (*ACCESS, "other"):
            u = User.objects.create_user(name, password=PASSWORD)
            u.groups.add(Group.objects.get(name="manager" if name == "other" else name))
            setattr(cls, name, u)
        cls.seed = os.urandom(20)
        insert("factors", id=cls.admin.pk, last=0, seed=seal(base64.b32encode(cls.seed).decode()))

    def enter(self, name="admin"):
        self.client.logout()
        code = TOTP(self.seed, 6, SHA1(), 30).generate(now()).decode() if name == "admin" else ""
        self.assertEqual(
            self.client.post(
                "/login/", dict(username=name, password=PASSWORD, otp=code)
            ).status_code,
            302,
        )

    def test_public(self):
        for url in (
            "",
            "about/",
            "contacts/",
            "privacy/",
            "catalog/",
            "catalog/1/",
            "health/",
            "login/",
            "request/",
            "static/stack.svg",
        ):
            self.assertEqual(self.client.get("/" + url).status_code, 200)
        self.assertContains(self.client.get("/catalog/?q=СЕРВЕР+NX"), "NX Core")
        self.assertEqual(self.client.get("/desk/orders/").status_code, 302)

    def test_submit(self):
        self.assertEqual(self.client.post("/request/", DATA).status_code, 302)
        self.assertContains(self.client.get("/request/"), "Заявка принята")
        self.assertNotIn(DATA["email"], str(get("customers", 1)))
        self.assertEqual(reveal(get("orders", 1)["message"]), "Тест")
        self.client.post("/request/", dict(DATA, email="TEST@example.org"))
        self.assertEqual(len(rows("SELECT * FROM customers")), 1)
        self.assertFalse(rows("SELECT * FROM reviews"))

    def test_validation(self):
        for change in (
            dict(phone="123"),
            dict(consent=False),
            dict(email="oops"),
            dict(product=99),
            dict(website="spam"),
            dict(name=""),
        ):
            self.client.post("/request/", dict(DATA, **change))
        self.assertFalse(rows("SELECT * FROM orders"))
        self.assertEqual(self.client.post("/request/", DATA).status_code, 429)
        self.assertEqual(Client(enforce_csrf_checks=True).post("/request/", DATA).status_code, 403)

    def test_roles(self):
        create(DATA)
        for role, allowed in ACCESS.items():
            self.enter(role)
            for section in ACCESS["admin"]:
                self.assertEqual(
                    self.client.get("/desk/" + section + "/").status_code,
                    200 if section in allowed else 403,
                )
            if role != "admin":
                self.assertEqual(self.client.get("/desk/orders/1/").status_code, 403)
                self.assertEqual(
                    self.client.post(
                        "/desk/orders/1/", {"action": "note", "body": "x"}
                    ).status_code,
                    403,
                )
                self.assertNotContains(self.client.get("/desk/" + allowed[0] + "/"), DATA["email"])

    def test_login(self):
        for i in range(4):
            self.assertEqual(
                self.client.post("/login/", dict(username="admin", password=PASSWORD)).status_code,
                200,
            )
        self.assertEqual(self.client.post("/login/", dict(username="admin")).status_code, 429)
        self.enter("manager")
        self.client.post("/logout/")
        self.assertEqual(self.client.get("/desk/").status_code, 302)

    def test_timeout(self):
        self.enter()
        session = self.client.session
        session["start"] = now() - 28801
        session.save()
        self.assertEqual(self.client.get("/desk/").status_code, 302)

    def test_conflict(self):
        create(DATA)
        create(dict(DATA, name="Другой"))
        self.enter()
        path = "/desk/orders/2/"
        self.assertContains(self.client.get(path), "Контакты отличаются")
        self.assertEqual(reveal(get("customers", 1)["name"]), "Клиент")
        self.client.post(path, dict(action="resolve", decision="accept", reason="Проверено"))
        self.assertEqual(reveal(get("customers", 1)["name"]), "Другой")
        self.client.post(path, dict(action="restore", version=1))
        self.assertEqual(reveal(get("customers", 1)["name"]), "Клиент")

    def test_workflow(self):
        self.enter()
        create(DATA)
        path = "/desk/orders/1/"
        self.client.post(path, dict(action="assign", owner=self.manager.pk))
        self.assertEqual(get("orders", 1)["status"], "ASSIGNED")
        self.enter("manager")
        self.assertContains(self.client.get(path), DATA["email"])
        self.assertEqual(
            self.client.post(path, dict(action="status", state="COMPLETED")).status_code, 403
        )
        for state in ("IN_PROGRESS", "COMPLETED"):
            self.client.post(path, dict(action="status", state=state))
            self.assertEqual(get("orders", 1)["status"], state)
        self.assertEqual(len(rows("SELECT * FROM status_history")), 4)
        self.assertEqual(
            self.client.post(
                path, dict(action="status", state="IN_PROGRESS", reason="x")
            ).status_code,
            403,
        )

    def test_archive(self):
        self.enter()
        create(DATA)
        path = "/desk/orders/1/"
        self.client.post(path, dict(action="status", state="CANCELLED", reason="Отказ"))
        self.client.post(path, dict(action="archive"))
        self.assertTrue(get("orders", 1)["archived"])
        self.client.post(path, dict(action="archive"))
        self.assertFalse(get("orders", 1)["archived"])

    def test_grant(self):
        create(DATA)
        self.enter()
        path = "/desk/orders/1/"
        self.client.post(
            path,
            dict(action="grant", recipient=self.manager.pk, power="view", hours=1, reason="test"),
        )
        self.enter("manager")
        self.assertContains(self.client.get(path), DATA["email"])
        self.assertEqual(self.client.post(path, dict(action="note", body="x")).status_code, 403)
        update("grants", 1, expires=now() - 1)
        self.assertEqual(self.client.get(path).status_code, 403)

    def test_notes(self):
        self.enter()
        create(DATA)
        path = "/desk/orders/1/"
        self.client.post(path, dict(action="note", body="Секрет"))
        self.client.post(path, dict(action="edit_note", ref=1, body="Второй"))
        self.assertContains(self.client.get(path), "Второй")
        self.client.post(path, dict(action="restore_note", ref=1, version=1))
        self.assertEqual(reveal(get("notes", 1)["body"]), "Секрет")

    def test_staff(self):
        self.enter()
        create(DATA)
        assign(self.admin, get("orders", 1), self.manager.pk, "")
        transition(self.manager, get("orders", 1), "IN_PROGRESS", "")
        self.client.post(
            "/desk/staff/", dict(person=self.manager.pk, role="manager", replacement=self.other.pk)
        )
        self.manager.refresh_from_db()
        self.assertFalse(self.manager.is_active)
        self.assertEqual(get("orders", 1)["status"], "IN_PROGRESS")
        self.assertEqual(get("orders", 1)["owner"], self.other.pk)
        self.assertEqual(len(rows("SELECT * FROM assignment_history")), 2)

    def test_deadlines(self):
        self.enter()
        create(DATA)
        update("orders", 1, due=now() - 10)
        self.assertContains(self.client.get("/desk/orders/"), "Просрочена")
        self.assertContains(self.client.get("/desk/alerts/"), "Срок истёк", count=1)

    def test_catalog(self):
        self.enter("catalog")
        for path in ("products/1/", "categories/1/", "products/?new=1"):
            self.assertEqual(self.client.get("/desk/" + path).status_code, 200)
        self.client.post("/desk/categories/1/", dict(name="Техника", description="Пример"))
        self.assertEqual(self.client.get("/catalog/1/").status_code, 404)
        self.assertEqual(self.client.post("/desk/pages/1/", {}).status_code, 403)

    def test_page(self):
        self.enter()
        self.client.post("/desk/pages/2/", dict(title="О нас", body="Проверка"))
        self.assertContains(self.client.get("/about/"), "Проверка")
        self.assertContains(self.client.get("/desk/pages/2/"), "Предыдущие версии")
        self.client.post("/desk/pages/2/", dict(action="restore", version=1))
        self.assertNotContains(self.client.get("/about/"), "Проверка")

    def test_image(self):
        self.enter("catalog")
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=Path(tmp)):
            data = dict(name="Узел", category=1, kind="Товар", active=True, description="Пример")
            path = "/desk/products/1/"
            self.client.post(path, dict(data, upload=SimpleUploadedFile("x.jpg", b"<svg/>")))
            self.assertFalse(get("products", 1)["image"])
            buf = io.BytesIO()
            Image.new("RGB", (16, 16)).save(buf, "PNG")
            self.client.post(path, dict(data, upload=SimpleUploadedFile("x.png", buf.getvalue())))
            self.assertEqual(
                self.client.get("/media/" + get("products", 1)["image"]).status_code, 200
            )

    def test_customer_edit(self):
        create(DATA)
        self.enter()
        path = "/desk/clients/1/"
        self.assertContains(self.client.get(path), DATA["email"])
        self.client.post(
            path, dict(action="edit", name="Тест", phone=DATA["phone"], email="new@example.org")
        )
        self.assertContains(
            self.client.post("/desk/clients/", dict(email="new@example.org")), "Тест"
        )
        self.client.post(path, dict(action="restore", version=1))
        self.assertContains(self.client.post("/desk/clients/", dict(email=DATA["email"])), "Клиент")
        self.enter("manager")
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertNotContains(self.client.post("/desk/clients/", dict(email=DATA["email"])), "#1")

    def test_deletion(self):
        self.enter("catalog")
        self.client.post("/desk/categories/?new=1", dict(name="Черновик", description="Пример"))
        self.client.post("/desk/categories/4/", dict(action="delete", reason="Тест"))
        self.enter()
        self.client.post("/desk/requests/", dict(ref=1, decision="confirm"))
        self.assertFalse(first("SELECT * FROM categories WHERE id=4"))

    def test_preferences(self):
        self.enter()
        self.client.post("/desk/settings/", dict(hours=24, warn=2))
        create(DATA)
        self.assertAlmostEqual(get("orders", 1)["due"] - now(), 86400, delta=2)

    def test_seed(self):
        from io import StringIO

        from django.core.management import call_command

        self.admin.is_superuser = True
        self.admin.save()
        for _ in range(2):
            call_command("seed_demo", stdout=StringIO())
        self.assertEqual(len(rows("SELECT id FROM customers")), 20)
        counts = rows("SELECT status,count(*) n FROM orders GROUP BY status")
        self.assertEqual(sorted(row["n"] for row in counts), [6] * 5)
        self.assertEqual(len(rows("SELECT id FROM reviews")), 1)
        demo = User.objects.filter(username__startswith="demo-")
        self.assertEqual(demo.count(), 5)
        self.assertTrue(all(not u.has_usable_password() for u in demo))
        self.enter()
        self.assertContains(self.client.get("/desk/orders/"), "Проверка данных")
        self.assertContains(self.client.get("/desk/clients/"), "Арина")

    def test_seed_protects_existing_records(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        create(DATA)
        with self.assertRaises(CommandError):
            call_command("seed_demo")
        self.assertEqual(len(rows("SELECT id FROM orders")), 1)

    def test_mfa_cancel_keeps_key(self):
        from io import StringIO
        from unittest.mock import patch

        from django.core.management import call_command
        from django.core.management.base import CommandError

        module = "core.management.commands.mfa"
        before = get("factors", self.admin.pk)
        with (
            patch(module + ".getpass", return_value=""),
            patch(module + ".webbrowser.open_new_tab"),
        ):
            with self.assertRaises(CommandError):
                call_command("mfa", username="admin", stdout=StringIO(), stderr=StringIO())
        self.assertEqual(get("factors", self.admin.pk), before)

    def test_mfa_confirm_and_login(self):
        from io import StringIO
        from unittest.mock import patch

        from django.core.management import call_command

        from core.management.commands.mfa import enrollment_page
        from core.security import match_step

        module = "core.management.commands.mfa"
        key = base64.b32encode(os.urandom(20)).decode()
        otp = TOTP(base64.b32decode(key), 6, SHA1(), 30)
        t = now() // 30 * 30
        code = otp.generate(t).decode()
        out = StringIO()
        with (
            patch(module + ".base64.b32encode", return_value=key.encode()),
            patch(module + ".getpass", return_value=code),
            patch(module + ".webbrowser.open_new_tab"),
        ):
            call_command("mfa", username="admin", stdout=out)
        self.assertNotIn(key, out.getvalue())
        self.assertIn("<svg", enrollment_page("admin", key))
        self.assertEqual(reveal(get("factors", self.admin.pk)["seed"]), key)
        self.assertIsNone(match_step(key, code, t // 30))
        with patch("core.security.now", return_value=t + 30):
            response = self.client.post(
                "/login/",
                dict(username="admin", password=PASSWORD, otp=otp.generate(t + 30).decode()),
            )
            self.assertEqual(response.status_code, 302)
            self.assertEqual(self.client.get("/desk/orders/").status_code, 200)
