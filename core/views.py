import re

from django import forms
from django.conf import settings
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import redirect, render

from .catalog import PUBLIC
from .db import first, get, rows
from .orders import create
from .security import limit


class Inquiry(forms.Form):
    name = forms.CharField(label="Имя", max_length=120, min_length=2)
    email = forms.EmailField(label="Электронная почта", max_length=254)
    phone = forms.CharField(label="Телефон", max_length=30)
    product = forms.TypedChoiceField(label="Решение", coerce=int, required=False)
    message = forms.CharField(
        label="Задача", widget=forms.Textarea, max_length=4000, required=False
    )
    consent = forms.BooleanField(label="Согласен на обработку персональных данных")
    website = forms.CharField(widget=forms.HiddenInput, required=False)

    def clean_phone(self):
        value = re.sub(r"[ ()-]", "", self.cleaned_data["phone"])
        if not re.fullmatch(r"\+?[0-9]{10,15}", value):
            raise forms.ValidationError("Введите от 10 до 15 цифр.")
        return value


def public(r, page="home", pk=None):
    ctx = {"page": page, "categories": rows("SELECT * FROM categories WHERE active=1")}
    if page == "home":
        hero = get("pages", 1)
        hero["start"], _, hero["end"] = hero["title"].partition(" ")
        ctx.update(hero=hero, steps=get("pages", 5), items=rows(PUBLIC + " AND p.featured=1"))
    elif page == "catalog":
        q = r.GET.get("q", "").strip().casefold()
        cat = r.GET.get("category", "")
        kind = r.GET.get("kind", "")
        ctx["items"] = [
            p
            for p in rows(PUBLIC)
            if (not cat or str(p["category"]) == cat)
            and (not kind or p["kind"] == kind)
            and q in (p["name"] + " " + p["description"]).casefold()
        ]
    elif page == "item":
        ctx["item"] = first(PUBLIC + " AND p.id=%s", pk)
        if not ctx["item"]:
            raise Http404
    else:
        ctx["info"] = get("pages", {"about": 2, "contacts": 3, "privacy": 4}[page])
    return render(r, "public.html", ctx)


@transaction.atomic
def inquiry(r):
    form = Inquiry(
        r.POST if r.method == "POST" else None, initial={"product": r.GET.get("product")}
    )
    form.fields["product"].choices = [("", "Общий вопрос")] + [
        (p["id"], p["name"]) for p in rows(PUBLIC)
    ]
    if r.method == "POST":
        if not limit(r, "inquiry", 6, 600):
            form.add_error(None, "Слишком много запросов. Повторите через 10 минут.")
            return render(r, "inquiry.html", {"form": form}, status=429)
        if form.is_valid():
            if not form.cleaned_data["website"]:
                create(form.cleaned_data)
            r.session["sent"] = True
            return redirect("/request/")
    return render(r, "inquiry.html", {"form": form, "sent": r.session.pop("sent", False)})


def media(r, name):
    if not first(PUBLIC + " AND p.image=%s", name):
        raise Http404
    try:
        return FileResponse((settings.MEDIA_ROOT / name).open("rb"), content_type="image/webp")
    except FileNotFoundError:
        raise Http404


def health_check(r):
    first("SELECT id FROM pages LIMIT 1")
    return JsonResponse({"system": "NEXORA SYSTEMS", "version": "2.1.0", "status": "operational"})
