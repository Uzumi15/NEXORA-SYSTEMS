import base64
import hmac

from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .backup import backup
from .db import audit, first, index, insert, now, reveal, run, update

ROLES = {
    "admin": "Администратор",
    "manager": "Менеджер",
    "catalog": "Редактор каталога",
    "auditor": "Аудитор",
}


def role(u):
    if not u.is_authenticated or not u.is_active:
        return ""
    return (
        "admin"
        if u.is_superuser
        else u.groups.filter(name__in=ROLES).values_list("name", flat=True).first() or ""
    )


def require(ok):
    if not ok:
        raise PermissionDenied


class LocalPolicy:
    def __init__(self, get_response):
        self.respond = get_response

    def __call__(self, r):
        if not connection.in_atomic_block and not r.path.startswith(("/static/", "/media/")):
            backup(True)
        r.role = role(r.user)
        if r.user.is_authenticated and (
            not r.role
            or now() - r.session.get("start", 0) >= 28800
            or r.session.get("role") != r.role
            or (r.role == "admin" and not r.session.get("mfa"))
        ):
            logout(r)
            r.role = ""
        response = self.respond(r)
        response["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        if not r.path.startswith(("/static/", "/media/")):
            response["Cache-Control"] = "no-store"
        return response


def limit(r, name, count, seconds):
    token = index(name + "|" + r.META.get("REMOTE_ADDR", ""))
    run("DELETE FROM attempts WHERE at<=%s", now() - 3600)
    if (
        first("SELECT count(*) n FROM attempts WHERE token=%s AND at>%s", token, now() - seconds)[
            "n"
        ]
        >= count
    ):
        return False
    insert("attempts", token=token, at=now())
    return True


def match_step(key, code, last):
    otp = TOTP(base64.b32decode(key), 6, SHA1(), 30)
    step = now() // 30
    for t in (step, step - 1, step + 1):
        if t > last and hmac.compare_digest(otp.generate(t * 30), code.encode()):
            return t
    return None


def check_code(factor, code):
    step = match_step(reveal(factor["seed"]), code.strip(), factor["last"])
    if step is None:
        return False
    update("factors", factor["id"], last=step)
    return True


@transaction.atomic
def signin(r):
    if r.method == "POST":
        name = r.POST.get("username", "").strip()[:150]
        key = "login:" + name
        if not limit(r, "source", 30, 900) or not limit(r, key, 4, 900):
            audit(None, "Блокировка входа")
            return render(r, "login.html", {"blocked": True}, status=429)
        u = authenticate(r, username=name, password=r.POST.get("password", ""))
        group = role(u) if u else ""
        factor = first("SELECT * FROM factors WHERE id=%s", u.pk) if u else None
        if group and (check_code(factor, r.POST.get("otp", "")) if factor else group != "admin"):
            run(
                "DELETE FROM attempts WHERE token=%s",
                index(key + "|" + r.META.get("REMOTE_ADDR", "")),
            )
            login(r, u)
            r.session.update(dict(start=now(), role=group, mfa=bool(factor)))
            audit(u, "Вход")
            return redirect("/desk/")
        audit(None, "Отказ во входе")
        messages.error(r, "Проверьте логин, пароль и одноразовый код.")
    return render(r, "login.html")


@require_POST
def signout(r):
    if r.user.is_authenticated:
        audit(r.user, "Выход")
    logout(r)
    return redirect("/")
