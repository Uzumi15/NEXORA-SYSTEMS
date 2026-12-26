"""Offline MFA enrollment. Commit only after the user verifies the new seed."""

import base64
import os
import tempfile
import webbrowser
from getpass import getpass
from pathlib import Path
from urllib.parse import quote, urlencode

from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from reportlab.graphics.barcode.qrencoder import QR8bitByte, QRCode, QRErrorCorrectLevel

from core.db import audit, run, seal
from core.security import match_step


def enrollment_page(login, key):
    label = quote("NEXORA SYSTEMS") + ":" + quote(login, safe="")
    query = urlencode(
        {"secret": key, "issuer": "NEXORA SYSTEMS", "algorithm": "SHA1", "digits": 6, "period": 30},
        quote_via=quote,
    )
    qr = QRCode(None, QRErrorCorrectLevel.M)
    qr.addData(QR8bitByte(f"otpauth://totp/{label}?{query}"))
    qr.make()
    size = qr.getModuleCount()
    dots = "".join(
        f"M{x + 4},{y + 4}h1v1h-1z" for y in range(size) for x in range(size) if qr.isDark(y, x)
    )
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>NEXORA · Вход с телефона</title>
<style>body{{margin:6vh auto;width:min(92%,560px);background:#101315;color:#edeff0;
font:18px/1.5 system-ui;text-align:center}}b{{color:#bdf951;letter-spacing:3px}}
svg{{width:min(90%,400px);display:block;margin:auto}}p{{color:#d4d7da}}</style>
<b>NEXORA SYSTEMS</b><h1>Подключите приложение</h1>
<p>Откройте приложение для одноразовых кодов и отсканируйте QR-код.</p>
<svg xmlns="http://www.w3.org/2000/svg" shape-rendering="crispEdges" viewBox="0 0 {size + 8} {size + 8}">
<rect width="100%" height="100%" fill="white"/><path d="{dots}"/></svg>
<p>Закройте эту вкладку и введите шесть цифр в терминале. Не пересылайте QR-код.</p></html>"""


class Command(BaseCommand):
    help = "Подключить или заменить TOTP. Старый ключ действует до подтверждения."

    def add_arguments(self, parser):
        parser.add_argument("--username")
        parser.add_argument("--manual", action="store_true")

    def handle(self, username, manual, **options):
        user = User.objects.filter(
            username=username or input("Логин: ").strip(), is_active=True
        ).first()
        if not user:
            raise CommandError("Активный сотрудник не найден.")
        key = base64.b32encode(os.urandom(20)).decode()
        with tempfile.TemporaryDirectory(prefix="nexora-") as tmp:
            if manual:
                self.stdout.write("Приватный ключ TOTP (SHA1, 6 цифр, 30 с): " + key)
            else:
                page = Path(tmp) / "setup.html"
                page.write_text(enrollment_page(user.username, key), encoding="utf-8")
                self.stdout.write("Откройте QR-код на этом компьютере: " + page.as_uri())
                self.stdout.write(
                    "Не отправляйте снимки этой страницы. После сканирования закройте вкладку."
                )
                if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
                    try:
                        webbrowser.open_new_tab(page.as_uri())
                    except (OSError, webbrowser.Error):
                        pass
            for _ in range(3):
                code = getpass("Код из приложения (ввод скрыт): ").strip()
                step = match_step(key, code, 0)
                if step:
                    break
                self.stderr.write("Код не совпал. Проверьте автоматическую настройку времени.")
            else:
                raise CommandError("Настройка отменена. Действующий ключ не менялся.")
            with transaction.atomic():
                run("INSERT OR REPLACE INTO factors VALUES (%s,%s,%s)", user.pk, seal(key), step)
                Session.objects.all().delete()
                audit(None, "Настройка MFA, сброс сеансов", "staff", user.pk)
        self.stdout.write("Готово. Для входа используйте следующий код после смены цифр.")
