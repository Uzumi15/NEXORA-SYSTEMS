import hashlib
import io

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from PIL import Image, ImageOps

from .db import audit, insert, rows, snapshot, update

PUBLIC = "SELECT p.*,c.name section FROM products p JOIN categories c ON c.id=p.category WHERE p.active=1 AND c.active=1"


class Page(forms.Form):
    title = forms.CharField(label="Заголовок", max_length=100)
    body = forms.CharField(label="Текст", widget=forms.Textarea, max_length=10000)


class Category(forms.Form):
    name = forms.CharField(label="Название", max_length=100)
    description = forms.CharField(label="Описание", widget=forms.Textarea, max_length=5000)
    active = forms.BooleanField(label="Опубликовано", required=False, initial=True)


class Product(Category):
    category = forms.TypedChoiceField(label="Категория", coerce=int)
    kind = forms.ChoiceField(label="Тип", choices=[("Товар", "Товар"), ("Услуга", "Услуга")])
    specs = forms.CharField(
        label="Характеристики", widget=forms.Textarea, required=False, max_length=5000
    )
    featured = forms.BooleanField(label="На главной", required=False)
    upload = forms.FileField(label="Изображение до 15 МБ (JPEG, PNG, WebP)", required=False)
    clear = forms.BooleanField(label="Снять изображение", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [
            (c["id"], c["name"]) for c in rows("SELECT * FROM categories")
        ]

    def clean_upload(self):
        f = self.cleaned_data.get("upload")
        if not f:
            return ""
        if f.size > 15 * 1024**2:
            raise ValidationError("Размер превышает 15 МБ.")
        try:
            with Image.open(f, formats=["JPEG", "PNG", "WEBP"]) as img:
                if img.width * img.height > 25000000:
                    raise ValidationError("Предел — 25 мегапикселей.")
                img.thumbnail((1800, 1800))
                buf = io.BytesIO()
                ImageOps.exif_transpose(img).convert("RGB").save(buf, "WEBP", quality=88)
                return buf.getvalue()
        except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
            raise ValidationError("Повреждённое или неподдерживаемое изображение.")


FORMS = {"pages": Page, "categories": Category, "products": Product}


def save(u, table, pk, fields):
    data = fields.copy()
    if table == "products":
        raw = data.pop("upload")
        if data.pop("clear"):
            data["image"] = ""
        if raw:
            settings.MEDIA_ROOT.mkdir(exist_ok=True)
            data["image"] = hashlib.sha256(raw).hexdigest() + ".webp"
            (settings.MEDIA_ROOT / data["image"]).write_bytes(raw)
    if pk:
        snapshot(u, table, pk)
        update(table, pk, **data)
    else:
        pk = insert(table, **data)
    audit(u, "Сохранение", table, pk)
    return pk
