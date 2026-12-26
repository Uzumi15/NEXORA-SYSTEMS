from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db.models import Q

from .db import (
    audit,
    first,
    get,
    index,
    insert,
    now,
    reveal,
    rows,
    run,
    seal,
    snapshot,
    update,
)
from .security import require, role

STATES = {
    "NEW": "Новая",
    "ASSIGNED": "Назначена",
    "IN_PROGRESS": "В работе",
    "COMPLETED": "Завершена",
    "CANCELLED": "Отменена",
}
POWERS = {"view": "Просмотр", "assign": "Переназначение", "reopen": "Открытие завершённой"}
FINAL = ("COMPLETED", "CANCELLED")


def managers():
    return User.objects.filter(is_active=True, groups__name="manager", is_superuser=False)


def notify(o, event, unique=False):
    ids = set(
        User.objects.filter(
            Q(is_superuser=True) | Q(groups__name="admin"), is_active=True
        ).values_list("pk", flat=True)
    )
    if o["owner"]:
        ids.add(o["owner"])
    for pk in ids:
        token = f"{pk}:{o['id']}:{event}:{o['due']}" if unique else None
        run(
            "INSERT OR IGNORE INTO alerts(recipient,ticket,event,at,token) VALUES(%s,%s,%s,%s,%s)",
            pk,
            o["id"],
            event,
            now(),
            token,
        )


def reminders():
    for o in rows(
        "SELECT * FROM orders WHERE archived=0 AND status NOT IN ('CANCELLED','COMPLETED') AND due<=%s",
        now() + get("preferences", 1)["warn"] * 3600,
    ):
        notify(o, "Срок истёк" if o["due"] <= now() else "Срок приближается", True)


def create(data):
    email = data["email"].casefold()
    found = first(
        "SELECT c.* FROM customers c JOIN customer_lookup l ON c.id=l.customer WHERE l.email_hmac=%s",
        index(email),
    )
    values = {k: data[k] for k in ("name", "phone", "email")}
    if found:
        customer = found["id"]
    else:
        customer = insert("customers", created=now(), **{k: seal(v) for k, v in values.items()})
        insert("customer_lookup", customer=customer, email_hmac=index(email))
        audit(None, "Создание", "customers", customer)
    pk = insert(
        "orders",
        customer=customer,
        product=data["product"] or None,
        message=seal(data["message"]),
        created=now(),
        due=now() + get("preferences", 1)["hours"] * 3600,
    )
    insert("status_history", ticket=pk, new="NEW", at=now())
    if found and (
        found["archived"]
        or any(reveal(found[k]).casefold() != data[k].casefold() for k in ("name", "phone"))
    ):
        insert("reviews", ticket=pk, candidate=seal(values), at=now())
        audit(None, "Конфликт контактов", "orders", pk)
    audit(None, "Заявка создана", "orders", pk)
    notify(get("orders", pk), "Новая заявка")
    return pk


def rights(u, o):
    if role(u) == "admin":
        return set(POWERS) | {"edit", "admin"}
    if role(u) != "manager" or o["archived"]:
        return set()
    powers = {
        r["power"]
        for r in rows(
            "SELECT power FROM grants WHERE recipient=%s AND ticket=%s AND expires>%s AND revoked IS NULL",
            u.pk,
            o["id"],
            now(),
        )
    }
    if o["owner"] == u.pk:
        powers.update(("view", "edit"))
    return powers


def choices(o, p):
    if "edit" not in p or o["archived"]:
        return []
    return {
        "NEW": ["ASSIGNED", "CANCELLED"] if o["owner"] else ["CANCELLED"],
        "ASSIGNED": ["IN_PROGRESS", "CANCELLED"],
        "IN_PROGRESS": ["COMPLETED", "CANCELLED"],
        "CANCELLED": ["ASSIGNED" if o["owner"] else "NEW"],
        "COMPLETED": ["IN_PROGRESS"] if "reopen" in p else [],
    }[o["status"]]


def reason(text):
    if not text.strip():
        raise ValidationError("Укажите основание.")
    return seal(text.strip()[:1000])


def transition(u, o, state, why):
    require(state in choices(o, rights(u, o)))
    if o["status"] in FINAL and o["owner"] and not managers().filter(pk=o["owner"]).exists():
        require(role(u) == "admin")
        insert(
            "assignment_history",
            ticket=o["id"],
            actor=u.pk,
            old=o["owner"],
            new=None,
            at=now(),
            reason=seal("Ответственный отключён"),
        )
        update("orders", o["id"], owner=None)
        state = "NEW"
    if state == "CANCELLED" or o["status"] in FINAL:
        reason(why)
    insert(
        "status_history",
        ticket=o["id"],
        old=o["status"],
        new=state,
        actor=u.pk,
        at=now(),
        reason=seal(why),
    )
    update(
        "orders",
        o["id"],
        status=state,
        completed=now() if state == "COMPLETED" else None,
        due=now() + get("preferences", 1)["hours"] * 3600 if o["status"] in FINAL else o["due"],
    )
    audit(u, "Статус → " + state, "orders", o["id"])


def assign(u, o, owner, why):
    require("assign" in rights(u, o) and not o["archived"] and o["status"] not in FINAL)
    require(managers().filter(pk=owner).exists() and owner != o["owner"])
    if first("SELECT id FROM reviews WHERE ticket=%s AND decision IS NULL", o["id"]):
        raise ValidationError("Сначала разрешите конфликт данных.")
    reassigned = bool(o["owner"])
    insert(
        "assignment_history",
        ticket=o["id"],
        actor=u.pk,
        old=o["owner"],
        new=owner,
        at=now(),
        reason=reason(why) if o["owner"] else seal(why),
    )
    update("orders", o["id"], owner=owner)
    if o["status"] == "NEW":
        o["owner"] = owner
        transition(u, o, "ASSIGNED", why)
    notify(get("orders", o["id"]), "Смена ответственного" if reassigned else "Назначение")
    audit(u, "Назначение", "orders", o["id"])


def resolve(u, o, decision, why):
    require(role(u) == "admin" and decision in ("keep", "accept"))
    review = first("SELECT * FROM reviews WHERE ticket=%s AND decision IS NULL", o["id"])
    require(review)
    pk = o["customer"]
    snapshot(u, "customers", pk)
    changes = {"archived": 0}
    if decision == "accept":
        changes.update({k: seal(v) for k, v in reveal(review["candidate"]).items()})
    update("customers", pk, **changes)
    update("reviews", review["id"], actor=u.pk, decision=decision, reason=reason(why), at=now())
    audit(u, "Проверка данных: " + decision, "orders", o["id"])
