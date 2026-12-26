from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect, render

from . import orders as flow
from .catalog import FORMS, save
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
from .security import ROLES, require

NAV = {
    "orders": "Заявки",
    "clients": "Клиенты",
    "alerts": "Уведомления",
    "products": "Каталог",
    "categories": "Категории",
    "pages": "Страницы",
    "staff": "Сотрудники",
    "requests": "Удаление",
    "audit": "Аудит",
    "settings": "Настройки",
}
ACCESS = {
    "admin": list(NAV),
    "manager": ["orders", "clients", "alerts"],
    "catalog": ["products", "categories"],
    "auditor": ["audit"],
}


def num(v):
    if not str(v).isascii() or not str(v).isdigit() or len(str(v)) > 15:
        raise ValidationError("Выберите запись.")
    return int(v)


def stamp(t):
    return datetime.fromtimestamp(t).strftime("%d.%m.%Y %H:%M") if t else "—"


def history(table, pk):
    result = rows("SELECT * FROM versions WHERE entity=%s AND ref=%s ORDER BY id DESC", table, pk)
    for v in result:
        v["time"] = stamp(v["at"])
        old = reveal(v["data"])
        if table == "customers":
            v["label"] = " · ".join(reveal(old[k]) for k in ("name", "email", "phone"))
        elif table == "notes":
            v["label"] = reveal(old["body"])
        else:
            v["label"] = " · ".join(str(x) for x in old.values())
    return result


def restore(u, table, pk, version):
    require(table in (*FORMS, "customers", "notes"))
    v = get("versions", version)
    require(v["entity"] == table and v["ref"] == pk)
    old = reveal(v["data"])
    old.pop("id")
    if table == "customers":
        require(not old["archived"] and not get("customers", pk)["archived"])
        run(
            "UPDATE customer_lookup SET email_hmac=%s WHERE customer=%s",
            index(reveal(old["email"])),
            pk,
        )
    if table == "products":
        get("categories", old["category"])
    snapshot(u, table, pk)
    update(table, pk, **old)
    audit(u, "Возврат к версии " + str(version), table, pk)


def staff(r):
    d = r.POST
    group = d.get("role")
    require(group in ROLES)
    if d.get("person"):
        u = User.objects.get(pk=num(d["person"]))
        require(not u.is_superuser and u != r.user)
        u.is_active = "active" in d
        if not u.is_active or group != "manager":
            for o in rows(
                "SELECT * FROM orders WHERE owner=%s AND status NOT IN ('CANCELLED','COMPLETED')",
                u.pk,
            ):
                flow.assign(r.user, o, num(d.get("replacement")), "Передача при изменении роли")
            run("UPDATE grants SET revoked=%s WHERE recipient=%s AND revoked IS NULL", now(), u.pk)
    else:
        u = User(username=d.get("username", "").strip(), is_active=True)
        u.set_unusable_password()
    if d.get("password"):
        validate_password(d["password"], u)
        u.set_password(d["password"])
    elif not u.pk:
        raise ValidationError("Укажите пароль.")
    u.full_clean()
    u.save()
    u.groups.set([Group.objects.get(name=group)])
    audit(r.user, "Роль " + group + (" активен" if u.is_active else " отключён"), "staff", u.pk)


def deletion(r):
    d = r.POST
    item = get("deletion_requests", num(d.get("ref")))
    require(item["actor"] != r.user.pk and not item["decision"])
    table, pk = item["entity"], item["ref"]
    decision = "Отклонено"
    if d.get("decision") == "confirm":
        require(table in ("products", "categories"))
        obj = get(table, pk)
        require(not obj["active"])
        dep = {"products": ("orders", "product"), "categories": ("products", "category")}[table]
        if first(f"SELECT id FROM {dep[0]} WHERE {dep[1]}=%s", pk):
            raise ValidationError("Есть связанные записи. Удаление невозможно.")
        # IDs must never be reused after a physical deletion.
        run(f"DELETE FROM {table} WHERE id=%s", pk)
        decision = "Удалено"
    update("deletion_requests", item["id"], reviewer=r.user.pk, reviewed=now(), decision=decision)
    audit(r.user, decision, table, pk)


def ticket_action(r, o, p):
    d, u = r.POST, r.user
    pk = o["id"]
    action = d.get("action")
    why = d.get("reason", "")[:1000]
    if action == "archive":
        if first("SELECT id FROM reviews WHERE ticket=%s AND decision IS NULL", pk):
            raise ValidationError("Сначала рассмотрите конфликт данных.")
        require("admin" in p and o["status"] in flow.FINAL)
        if o["archived"] and get("customers", o["customer"])["archived"]:
            raise ValidationError("Сначала верните клиента из архива.")
        update("orders", pk, archived=0 if o["archived"] else now())
        audit(u, "Из архива" if o["archived"] else "Архив", "orders", pk)
        return
    require(not o["archived"])
    if action == "status":
        flow.transition(u, o, d.get("state"), why)
    elif action == "assign":
        flow.assign(u, o, num(d.get("owner")), why)
    elif action == "resolve":
        flow.resolve(u, o, d.get("decision"), why)
    elif action == "grant":
        require("admin" in p and d.get("power") in flow.POWERS)
        target = num(d.get("recipient"))
        hours = num(d.get("hours"))
        require(flow.managers().filter(pk=target).exists() and 1 <= hours <= 168)
        insert(
            "grants",
            ticket=pk,
            recipient=target,
            actor=u.pk,
            power=d["power"],
            at=now(),
            expires=now() + hours * 3600,
            reason=flow.reason(why),
        )
        audit(u, f"Доступ {d['power']} для №{target}", "orders", pk)
    elif action == "revoke":
        g = get("grants", num(d.get("ref")))
        require("admin" in p and g["ticket"] == pk)
        update("grants", g["id"], revoked=now())
        audit(u, "Отзыв доступа", "grants", g["id"])
    elif action == "note":
        require("edit" in p)
        text = d.get("body", "").strip()[:4000]
        if not text:
            raise ValidationError("Введите заметку.")
        values = {"customer": o["customer"]} if d.get("scope") == "client" else {"ticket": pk}
        ref = insert("notes", **values, author=u.pk, at=now(), body=seal(text))
        audit(u, "Заметка", "notes", ref)
    elif action in ("edit_note", "hide_note", "restore_note"):
        n = get("notes", num(d.get("ref")))
        require(n["ticket"] == pk or n["customer"] == o["customer"])
        if action == "restore_note":
            require("admin" in p)
            restore(u, "notes", n["id"], num(d.get("version")))
            return
        snapshot(u, "notes", n["id"])
        if action == "hide_note":
            require("admin" in p)
            update("notes", n["id"], archived=int(not n["archived"]))
        else:
            require("edit" in p and n["author"] == u.pk and not n["archived"])
            update("notes", n["id"], body=flow.reason(d.get("body", "")), at=now())
        audit(u, action, "notes", n["id"])
    elif action == "restore":
        require("admin" in p)
        restore(u, "customers", o["customer"], num(d.get("version")))
    else:
        require(False)


def ticket(r, pk, ctx):
    o = get("orders", pk)
    p = flow.rights(r.user, o)
    require("view" in p)
    if r.method == "POST":
        ticket_action(r, o, p)
        return
    c = get("customers", o["customer"])
    review = first("SELECT * FROM reviews WHERE ticket=%s AND decision IS NULL", pk)
    if review and "admin" in p:
        ctx["candidate"] = reveal(review["candidate"])
    notes = rows("SELECT * FROM notes WHERE ticket=%s OR customer=%s ORDER BY id DESC", pk, c["id"])
    notes = [n for n in notes if not n["archived"] or "admin" in p]
    for n in notes:
        n.update(
            text=reveal(n["body"]),
            time=stamp(n["at"]),
            versions=history("notes", n["id"]) if "admin" in p else [],
        )
    if "admin" in p:
        ctx["versions"] = history("customers", c["id"])
        ctx["grants"] = rows(
            "SELECT * FROM grants WHERE ticket=%s AND revoked IS NULL AND expires>%s", pk, now()
        )
        for g in ctx["grants"]:
            g["until"] = stamp(g["expires"])
    for table in ("status_history", "assignment_history"):
        ctx[table] = rows(f"SELECT * FROM {table} WHERE ticket=%s ORDER BY id DESC", pk)
        for h in ctx[table]:
            h.update(time=stamp(h["at"]), why=reveal(h["reason"]) if h["reason"] else "")
    ctx.update(
        o=o,
        p=p,
        notes=notes,
        customer={k: reveal(c[k]) for k in ("name", "email", "phone")},
        body=reveal(o["message"]),
        state=flow.STATES[o["status"]],
        due=stamp(o["due"]),
        product=get("products", o["product"]) if o["product"] else None,
        choices={k: flow.STATES[k] for k in flow.choices(o, p)},
        powers=flow.POWERS,
    )
    audit(r.user, "Просмотр", "orders", pk)


def queue(r, ctx):
    flow.reminders()
    q = r.GET
    sql = "SELECT o.*,u.username,v.id conflict FROM orders o LEFT JOIN auth_user u ON o.owner=u.id LEFT JOIN reviews v ON v.ticket=o.id AND v.decision IS NULL WHERE "
    sql += "o.archived>0" if q.get("archive") else "o.archived=0"
    args = []
    if q.get("status"):
        sql += " AND o.status=%s"
        args.append(q["status"])
    result = []
    for o in rows(sql + " ORDER BY o.id DESC", *args):
        if "view" not in flow.rights(r.user, o):
            continue
        label = (
            ""
            if o["status"] in flow.FINAL
            else (
                "Просрочена"
                if o["due"] <= now()
                else "Скоро"
                if o["due"] <= now() + get("preferences", 1)["warn"] * 3600
                else ""
            )
        )
        if q.get("deadline") and label != q["deadline"]:
            continue
        o.update(
            label=label,
            time=stamp(o["due"]),
            state=flow.STATES[o["status"]],
            name=reveal(get("customers", o["customer"])["name"]),
        )
        result.append(o)
    ctx.update(items=result, states=flow.STATES)


@login_required
def desk(r, section=None, pk=None):
    require(r.role in ACCESS)
    allowed = ACCESS[r.role]
    if not section:
        return redirect("/desk/" + allowed[0] + "/")
    require(section in allowed)
    if pk and section not in (*FORMS, "orders", "clients"):
        raise Http404
    ctx = dict(
        section=section,
        pk=pk,
        nav={s: NAV[s] for s in allowed},
        title=NAV[section],
        admin=r.role == "admin",
        roles=ROLES,
    )
    if r.role in ("admin", "manager"):
        ctx["managers"] = flow.managers()
    try:
        with transaction.atomic():
            response = dispatch(r, section, pk, ctx)
            if response:
                return response
    except (ValidationError, IntegrityError, User.DoesNotExist) as exc:
        messages.error(
            r,
            " ".join(exc.messages)
            if isinstance(exc, ValidationError)
            else "Проверьте уникальность и связи записи.",
        )
        return redirect(r.path)
    if r.method == "POST" and "form" not in ctx and not (section == "clients" and not pk):
        messages.success(r, "Изменения сохранены.")
        return redirect(r.path)
    return render(r, "desk.html", ctx)


def dispatch(r, s, pk, ctx):
    post = r.method == "POST"
    d = r.POST
    if s == "settings":
        if post:
            hours, warn = num(d.get("hours")), num(d.get("warn"))
            if not 1 <= warn < hours <= 720:
                raise ValidationError(
                    "Предупреждение должно быть раньше срока. Максимум 720 часов."
                )
            old = get("preferences", 1)
            update("preferences", 1, hours=hours, warn=warn)
            audit(
                r.user,
                f"Срок {old['hours']} → {hours} ч, предупреждение {old['warn']} → {warn} ч",
                "settings",
                1,
            )
        ctx["prefs"] = get("preferences", 1)
        return
    if s == "clients":
        return clients(r, pk, ctx)
    if s in FORMS:
        if pk or "new" in r.GET or post:
            require(pk or s != "pages")
            obj = get(s, pk) if pk else {}
            if post and d.get("action") == "restore":
                require(r.role == "admin")
                restore(r.user, s, pk, num(d.get("version")))
                return
            if post and d.get("action") == "delete":
                require(pk and s != "pages" and not obj["active"])
                insert(
                    "deletion_requests",
                    entity=s,
                    ref=pk,
                    actor=r.user.pk,
                    at=now(),
                    reason=flow.reason(d.get("reason", "")),
                )
                audit(r.user, "Запрос удаления", s, pk)
                return
            form = FORMS[s](d if post else None, r.FILES, initial=obj)
            if post and form.is_valid():
                save(r.user, s, pk, form.cleaned_data)
                messages.success(r, "Сохранено.")
                return redirect("/desk/" + s + "/")
            ctx.update(
                form=form, obj=obj, versions=history(s, pk) if pk and r.role == "admin" else []
            )
        else:
            ctx["items"] = rows(f"SELECT * FROM {s} ORDER BY id")
    elif s == "orders":
        if pk:
            return ticket(r, pk, ctx)
        require(not post)
        queue(r, ctx)
    elif s == "staff":
        if post:
            staff(r)
        else:
            ctx["people"] = [
                (u, next(iter(u.groups.all()), None))
                for u in User.objects.filter(is_superuser=False).exclude(pk=r.user.pk)
            ]
    elif s == "alerts":
        flow.reminders()
        if post:
            run("UPDATE alerts SET seen=%s WHERE recipient=%s AND seen IS NULL", now(), r.user.pk)
        ctx["entries"] = [
            a
            for a in rows("SELECT * FROM alerts WHERE recipient=%s ORDER BY id DESC", r.user.pk)
            if "view" in flow.rights(r.user, get("orders", a["ticket"]))
        ]
    elif s == "requests":
        if post:
            deletion(r)
        ctx["entries"] = rows("SELECT * FROM deletion_requests ORDER BY id DESC")
        for a in ctx["entries"]:
            a["why"] = reveal(a["reason"])
    elif s == "audit":
        require(not post)
        ctx["entries"] = rows("SELECT * FROM audit ORDER BY id DESC")
    for a in ctx.get("entries", []):
        a["time"] = stamp(a["at"])


def clients(r, pk, ctx):
    """Expose only customers related to accessible tickets."""
    import re

    from django.core.validators import validate_email

    query = r.POST.get("email", "").strip()
    if not pk:
        selected = []
        sql = "SELECT c.* FROM customers c JOIN customer_lookup l ON c.id=l.customer"
        if query:
            candidates = rows(sql + " WHERE l.email_hmac=%s", index(query))
        else:
            candidates = rows(sql + " ORDER BY c.id DESC")
        for c in candidates:
            if bool(c["archived"]) != bool(r.GET.get("archive")):
                continue
            if r.role != "admin" and not any(
                "view" in flow.rights(r.user, x)
                for x in rows("SELECT * FROM orders WHERE customer=%s", c["id"])
            ):
                continue
            selected.append(dict(id=c["id"], name=reveal(c["name"]), created=stamp(c["created"])))
        ctx.update(clients=selected, query=query)
        return
    c = get("customers", pk)
    tickets = [
        o
        for o in rows("SELECT * FROM orders WHERE customer=%s ORDER BY id DESC", pk)
        if "view" in flow.rights(r.user, o)
    ]
    require(r.role == "admin" or (tickets and not c["archived"]))
    if r.method == "POST":
        require(r.role == "admin")
        action = r.POST.get("action")
        if action == "restore":
            restore(r.user, "customers", pk, num(r.POST.get("version")))
        elif action == "archive":
            if not c["archived"] and any(not o["archived"] for o in tickets):
                raise ValidationError("Сначала архивируйте все заявки клиента.")
            update("customers", pk, archived=0 if c["archived"] else now())
            audit(r.user, "Из архива" if c["archived"] else "Архив", "customers", pk)
        else:
            require(action == "edit" and not c["archived"])
            if first(
                "SELECT v.id FROM reviews v JOIN orders o ON o.id=v.ticket WHERE o.customer=%s AND v.decision IS NULL",
                pk,
            ):
                raise ValidationError("Сначала рассмотрите конфликты данных.")
            name = r.POST.get("name", "").strip()
            phone = r.POST.get("phone", "").strip()
            validate_email(query)
            if not 2 <= len(name) <= 120 or not re.fullmatch(r"\+?[0-9]{10,15}", phone):
                raise ValidationError("Проверьте имя и телефон.")
            snapshot(r.user, "customers", pk)
            run("UPDATE customer_lookup SET email_hmac=%s WHERE customer=%s", index(query), pk)
            update("customers", pk, name=seal(name), phone=seal(phone), email=seal(query))
            audit(r.user, "Правка контактов", "customers", pk)
        return
    audit(r.user, "Просмотр", "customers", pk)
    ctx.update(
        client={k: reveal(c[k]) for k in ("name", "email", "phone")},
        archived=c["archived"],
        tickets=tickets,
        versions=history("customers", pk) if r.role == "admin" else [],
    )
