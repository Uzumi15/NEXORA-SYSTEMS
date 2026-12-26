"""Offline rotation into a new dataset. Never modify the source."""

import json
import os
import secrets
import sqlite3
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand

from core.backup import FIELDS, backup, verify
from core.db import index, now, reveal, seal


class Command(BaseCommand):
    def add_arguments(self, p):
        p.add_argument("destination")
        p.add_argument("new_home")

    def handle(self, destination, new_home, **opts):
        home = Path(new_home)
        home.mkdir(mode=0o700, exist_ok=False)
        old = settings.KEYS
        keys = {name: secrets.token_hex(32) for name in old}
        call_command("snapshot", restore=[str(backup()), destination])
        with os.fdopen(
            os.open(home / "keys.json", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
        ) as f:
            json.dump(keys, f)
        db = sqlite3.connect(Path(destination) / "db.sqlite3")

        def transform(raw):
            settings.KEYS = old
            value = reveal(raw)
            settings.KEYS = keys
            return seal(value)

        try:
            with db:
                for table, cols in FIELDS:
                    for col in cols.split(","):
                        for pk, raw in db.execute(
                            f"SELECT id,{col} FROM {table} WHERE {col} IS NOT NULL"
                        ).fetchall():
                            if table == "versions":
                                settings.KEYS = old
                                data = reveal(raw)
                                entity = db.execute(
                                    "SELECT entity FROM versions WHERE id=?", (pk,)
                                ).fetchone()[0]
                                for k in {
                                    "customers": ["name", "email", "phone"],
                                    "notes": ["body"],
                                }.get(entity, []):
                                    data[k] = transform(data[k])
                                settings.KEYS = keys
                                result = seal(data)
                            else:
                                result = transform(raw)
                            db.execute(f"UPDATE {table} SET {col}=? WHERE id=?", (result, pk))
                settings.KEYS = keys
                db.execute("DELETE FROM customer_lookup")
                for pk, email in db.execute("SELECT id,email FROM customers"):
                    db.execute(
                        "INSERT INTO customer_lookup VALUES (?,?)", (index(reveal(email)), pk)
                    )
                db.execute("DELETE FROM attempts")
                db.execute(
                    "INSERT INTO audit(event,entity,at) VALUES ('Ротация ключей','system',?)",
                    (now(),),
                )
                verify(db)
        finally:
            settings.KEYS = old
            db.close()
        return "Новая база и ключи проверены. Исходная установка не изменена."
