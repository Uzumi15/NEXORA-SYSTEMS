import re
import sqlite3
import zipfile
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from core.backup import backup, verify


class Command(BaseCommand):
    def add_arguments(self, p):
        p.add_argument("--restore", nargs=2, metavar=("ZIP", "NEW_DIR"))

    def handle(self, restore, **opts):
        if not restore:
            return str(backup())
        src, dest = restore
        root = Path(dest)
        root.mkdir(mode=0o700, exist_ok=False)
        with zipfile.ZipFile(src) as z:
            for n in z.namelist():
                if n != "db.sqlite3" and not re.fullmatch(r"media/[a-f0-9]{64}\.webp", n):
                    raise CommandError("Недопустимый путь")
                z.extract(n, root)
        db = sqlite3.connect(root / "db.sqlite3")
        try:
            verify(db)
            for (image,) in db.execute("SELECT image FROM products WHERE image!=''"):
                if not (root / "media" / image).is_file():
                    raise CommandError("Отсутствует изображение")
        finally:
            db.close()
        return "Копия проверена в " + dest
