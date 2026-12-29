"""The staff dashboard: the files that Vite built from frontend/apps/dashboard, behind the login.

The page itself holds no records. It asks GET /api/v1/overview/ with the same session.
"""

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.views import redirect_to_login
from django.contrib.messages import get_messages
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import translation
from django.utils.html import json_script
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_safe
from django.views.static import serve

from crm.language import current, t


def _in_german(text: str) -> str:
    with translation.override("de"):
        return t(text)


def _to_login(destination: str) -> HttpResponse:
    return redirect_to_login(destination, reverse("admin:login"))


@require_safe
@never_cache
@ensure_csrf_cookie  # Its forms read the token from the cookie.
def page(request: HttpRequest, **_names) -> HttpResponse:
    """The same file for every address. The page reads from its address what to ask for."""
    if not admin.site.has_permission(request):
        return _to_login(request.get_full_path())
    try:
        html = (settings.DASHBOARD_DIST / "index.html").read_text(encoding="utf-8")
    except FileNotFoundError:
        return redirect("admin:index")  # Not built. The admin's start page has the same numbers.
    told = [
        {"level": m.level_tag, "en": str(m), "de": _in_german(str(m))}
        for m in get_messages(request)
    ]
    data = json_script(told, "messages")  # What the last action reported.
    html = html.replace('<html lang="en">', f'<html lang="{current()}">', 1)
    return HttpResponse(html.replace("</head>", f"{data}</head>", 1))


@require_safe
def asset(request: HttpRequest, name: str) -> HttpResponseBase:
    if not admin.site.has_permission(request):
        return _to_login(reverse("dashboard"))
    response = serve(request, name, document_root=settings.DASHBOARD_DIST / "assets")
    response["Cache-Control"] = "private, max-age=31536000, immutable"  # The names hold a hash.
    return response
