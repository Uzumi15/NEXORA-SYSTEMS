"""Consistent snapshots. Media files are immutable and content-addressed."""

import os
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.db import connection

from .db import index, reveal

FIELDS = [
    ("customers", "name,email,phone"),
    ("orders", "message"),
    ("notes", "body"),
    ("reviews", "candidate,reason"),
    ("versions", "data"),
    ("grants", "reason"),
    ("deletion_requests", "reason"),
    ("factors", "seed"),
    ("status_history", "reason"),
    ("assignment_history", "reason"),
]


def verify(db):
    if (
        db.execute("pragma integrity_check").fetchone()[0] != "ok"
        or db.execute("pragma foreign_key_check").fetchone()
    ):
        raise ValueError("Нарушена целостность базы")
    for table, cols in FIELDS:
        for row in db.execute(f"SELECT {cols} FROM {table}"):
            for value in row:
                if value:
                    reveal(value)
    for email, digest in db.execute(
        "SELECT email,email_hmac FROM customers c LEFT JOIN customer_lookup l ON c.id=l.customer"
    ):
        if index(reveal(email)) != digest:
            raise ValueError("Неверный индекс")


def backup(daily=False):
    base = settings.HOME / "backups"
    base.mkdir(exist_ok=True, mode=0o700)
    name = datetime.now().strftime("daily-%Y%m%d.zip" if daily else "manual-%Y%m%d-%H%M%S-%f.zip")
    target = base / name
    if daily and target.exists():
        return target
    connection.ensure_connection()
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        path = Path(tmp) / "db.sqlite3"
        db = sqlite3.connect(path)
        try:
            connection.connection.backup(db)
            db.execute("DELETE FROM django_session")
            db.commit()
            verify(db)
        finally:
            db.close()
        with zipfile.ZipFile(path.with_suffix(".zip"), "w", zipfile.ZIP_DEFLATED) as z:
            z.write(path, "db.sqlite3")
            for img in settings.MEDIA_ROOT.glob("*.webp"):
                z.write(img, "media/" + img.name)
        os.replace(path.with_suffix(".zip"), target)
    for old in sorted(base.glob("daily-*.zip"))[:-7]:
        old.unlink(missing_ok=True)
    return target
