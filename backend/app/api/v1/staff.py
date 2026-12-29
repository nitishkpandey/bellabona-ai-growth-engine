"""What every staff endpoint shares: who may ask, and the frame around each dashboard page."""

from collections.abc import Callable
from functools import wraps

from django.contrib import admin
from django.http import HttpRequest, JsonResponse
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_safe

from crm.language import t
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
                return JsonResponse({"error": t("Sign in first.")}, status=401)
            if not admin.site.has_permission(request):
                return JsonResponse({"error": t("Only staff can read this.")}, status=403)
            if not all(may(request.user, name) for name in permissions):
                return JsonResponse({"error": t("Your account may not read this.")}, status=403)
            return answer(request, *args, **kwargs)

        return checked

    return wrap


def staff_writes(*permissions: str) -> Callable:
    """A change by staff who hold these permissions, with a CSRF token and a POST.

    "user" must be the account that the page shows, so that nothing is credited to somebody who
    signed in later in another window.
    """

    def wrap(view: Callable[..., JsonResponse]) -> Callable[..., JsonResponse]:
        @never_cache
        @require_POST
        @wraps(view)
        def checked(request: HttpRequest, *args, **kwargs) -> JsonResponse:
            if not request.user.is_authenticated:
                return JsonResponse({"error": t("Sign in first.")}, status=401)
            staff = admin.site.has_permission(request)
            if not (staff and all(may(request.user, name) for name in permissions)):
                return JsonResponse({"error": t("Your account may not do this.")}, status=403)
            if request.POST.get("user") != request.user.get_username():
                error = t("Another account is signed in now. Reload the page.")
                return JsonResponse({"error": error}, status=409)
            return view(request, *args, **kwargs)

        return checked

    return wrap


def may(user, permission: str) -> bool:
    return user.has_perm(permission)


def shown_name(user) -> str:
    return user.get_short_name() or user.get_username()


def web_link(address: str) -> str | None:
    """Only a web address may become a link on a page."""
    return address if address.lower().startswith(("https://", "http://")) else None


def answers(fit: str) -> list[dict]:
    """The questions about a place, saved as "size: yes; office days: unknown"."""
    pairs = [part.rpartition(": ") for part in fit.split("; ") if part]
    return [{"name": t(name), "answer": answer} for name, _, answer in pairs]


def frame(user) -> dict:
    return {
        "user": user.get_username(),  # Who a change is credited to.
        "name": shown_name(user),
        "sections": [
            {"key": section.key, "label": t(section.label), "url": section_url(section)}
            for section in sections_for(user)
        ],
        "logout_url": reverse("admin:logout"),
    }
