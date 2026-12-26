from django.contrib.staticfiles.views import serve
from django.urls import path, re_path

from core import desk, security, views

urlpatterns = [
    path("", views.public),
    *[
        path(page + "/", views.public, {"page": page})
        for page in ("about", "contacts", "privacy", "catalog")
    ],
    path("catalog/<int:pk>/", views.public, {"page": "item"}),
    path("request/", views.inquiry),
    path("health/", views.health_check),
    path("login/", security.signin),
    path("logout/", security.signout),
    path("admin/", desk.desk),
    path("desk/", desk.desk),
    path("desk/<str:section>/", desk.desk),
    path("desk/<str:section>/<int:pk>/", desk.desk),
    re_path(r"^static/(?P<path>[\w.-]+)$", serve, {"insecure": True}),
    re_path(r"^media/(?P<name>[a-f0-9]{64}\.webp)$", views.media),
]
