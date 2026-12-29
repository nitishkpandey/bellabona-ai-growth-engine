"""What every staff endpoint shares: who may ask, and the frame around each dashboard page."""

from collections.abc import Callable
from functools import wraps

from django.contrib import admin
from django.http import HttpRequest, JsonResponse
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_safe

from planning.navigation import section_url, sections_for


def staff_reads(*permissions: str) -> Callable:
    """A read-only answer for staff who hold these permissions. Otherwise 401, 403 or 405."""

    def wrap(view: Callable[..., JsonResponse]) -> Callable[..., JsonResponse]:
        answer = require_safe(view)

        @csrf_exempt  # Nothing can be written, so a wrong method gets 405, not a CSRF page.
        @never_cache
        @wraps(view)
        def checked(request: HttpRequest, *args, **kwargs) -> JsonResponse:
            if not request.user.is_authenticated:
                return JsonResponse({"error": "Sign in first."}, status=401)
            if not admin.site.has_permission(request):
                return JsonResponse({"error": "Only staff can read this."}, status=403)
            if not all(may(request.user, name) for name in permissions):
                return JsonResponse({"error": "Your account may not read this."}, status=403)
            return answer(request, *args, **kwargs)

        return checked

    return wrap


def may(user, permission: str) -> bool:
    return user.has_perm(permission)


def web_link(address: str) -> str | None:
    """Only a web address may become a link on a page."""
    return address if address.lower().startswith(("https://", "http://")) else None


def frame(user) -> dict:
    return {
        "user": user.get_username(),
        "sections": [
            {"label": section.label, "url": section_url(section)} for section in sections_for(user)
        ],
        "logout_url": reverse("admin:logout"),
    }
