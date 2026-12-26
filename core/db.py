"""SQL identifiers are internal constants, values are bound."""

import base64
import hmac
import json
import os
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.db import connection
from django.http import Http404


def now():
    return int(time.time())


def rows(sql, *args):
    with connection.cursor() as c:
        c.execute(sql, args)
        names = [col[0] for col in c.description]
        return [dict(zip(names, row)) for row in c.fetchall()]


def first(sql, *args):
    return next(iter(rows(sql, *args)), None)


def run(sql, *args):
    with connection.cursor() as c:
        c.execute(sql, args)
        return c.lastrowid


def insert(table, **fields):
    names = ",".join(fields)
    params = ",".join(["%s"] * len(fields))
    return run(f"INSERT INTO {table} ({names}) VALUES ({params})", *fields.values())


def update(table, pk, **fields):
    sets = ",".join(f"{key}=%s" for key in fields)
    run(f"UPDATE {table} SET {sets} WHERE id=%s", *fields.values(), pk)


def get(table, pk):
    row = first(f"SELECT * FROM {table} WHERE id=%s", pk)
    if not row:
        raise Http404
    return row


def audit(user, event, entity="system", ref=None):
    insert("audit", actor=getattr(user, "pk", None), event=event, entity=entity, ref=ref, at=now())


def index(value):
    return hmac.digest(
        bytes.fromhex(settings.KEYS["lookup"]), value.strip().casefold().encode(), "sha256"
    ).hex()


def cipher():
    return AESGCM(bytes.fromhex(settings.KEYS["cipher"]))


def seal(value):
    nonce = os.urandom(12)
    raw = cipher().encrypt(nonce, json.dumps(value, ensure_ascii=False).encode(), b"nexora:v1")
    return "v1." + base64.urlsafe_b64encode(nonce + raw).decode()


def reveal(value):
    version, code = value.split(".", 1)
    if version != "v1":
        raise ValueError("Неизвестный формат")
    raw = base64.urlsafe_b64decode(code)
    return json.loads(cipher().decrypt(raw[:12], raw[12:], b"nexora:v1"))


def snapshot(user, table, pk):
    insert("versions", entity=table, ref=pk, actor=user.pk, at=now(), data=seal(get(table, pk)))
