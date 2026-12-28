import logging
import uuid
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone, translation
from django.views.decorators.cache import cache_control, never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods

from crm.models import Campaign

from .forms import SETTINGS, CalculatorForm, RequestForm
from .models import Lead, identifier
from .services import KeyReused, TooManyRequests, remove_expired, save_submission
from .visitors import count_request

logger = logging.getLogger(__name__)

# The only files this site hands out. The names in the address never become a path.
FONT_FILES = {
    "figtree.ttf": ("Figtree.ttf", "font/ttf"),
    "figtree-lizenz.txt": ("Figtree-OFL.txt", "text/plain; charset=utf-8"),
}


def in_german(view):
    """Error messages of the public pages. The CRM keeps its own language."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        with translation.override("de"):
            return view(request, *args, **kwargs)

    return wrapped


def _creative_from_link(request) -> str:
    """Ignore a malformed value, so a broken ad link never blocks the visitor."""
    value = request.GET.get("creative_id", "")[:64]
    try:
        identifier(value)
    except ValidationError:
        return ""
    return value


def _calculation(request) -> dict:
    """The calculator and, once its numbers are valid, the comparison. Both come from the link."""
    entered = any(name in request.GET for name in CalculatorForm.base_fields)
    form = CalculatorForm(request.GET if entered else None)
    context = {"calculator": form, "creative_id": _creative_from_link(request), "query": ""}
    if entered:
        values = {name: request.GET.get(name, "") for name in form.fields}
        if context["creative_id"]:
            values["creative_id"] = context["creative_id"]
        context["query"] = urlencode(values)
        if form.is_valid():
            context["result"] = form.comparison()
            context["examples"] = form.unchanged_examples()
    return context


def _campaign_words() -> dict:
    """City and call to action of the campaign. The page also works without one."""
    campaigns = list(Campaign.objects.all()[:2])
    if len(campaigns) != 1:
        return {}
    return {"city": campaigns[0].city, "cta": campaigns[0].offer_cta}


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "HEAD", "POST"])
@in_german
def request_form(request):
    context = {**_calculation(request), **_campaign_words()}
    form, status = None, 200
    if request.method == "POST":
        form, status = RequestForm(request.POST), 400
        if form.is_valid():
            if form.cleaned_data["website"]:
                return redirect("inbound-thanks")  # A program gets no hint that nothing was saved.
            try:
                save_submission(
                    form.details,
                    SETTINGS["new_requests_per_hour"],
                    # On your own computer every request has the same address.
                    lambda: (
                        not settings.HOSTING
                        or count_request(request, SETTINGS["new_requests_per_visitor_per_hour"])
                    ),
                )
                return redirect("inbound-thanks")
            except KeyReused:
                form.add_error(None, "Diese Anfrage wurde schon gespeichert. Bitte neu laden.")
                status = 409
            except TooManyRequests:
                form.add_error(
                    None, "Gerade kommen zu viele Anfragen an. Bitte später noch einmal versuchen."
                )
                status = 429
    elif context["calculator"].is_bound and "result" not in context:
        status = 400
    if form is None:
        start = {"submission_key": uuid.uuid4().hex, "creative_id": context["creative_id"]}
        if "result" in context:
            start["headcount"] = context["result"].workplace.headcount
        form = RequestForm(initial=start)
    return render(request, "inbound/form.html", {**context, "form": form}, status=status)


@never_cache
@require_GET
@in_german
def report(request):
    """The comparison on one printable page. Without valid numbers, back to the calculator."""
    context = _calculation(request)
    if "result" not in context:
        return redirect("inbound-form")
    context["today"] = timezone.localdate()
    return render(request, "inbound/report.html", context)


@never_cache
@require_GET
def health(request):
    """For the hosting provider, which calls this every few seconds.

    It proves that the database answers. It also removes requests past their time, so the
    deadline holds without a scheduler, even when nobody visits the page.
    """
    if settings.HOSTING:
        try:
            remove_expired(settings.HOSTING["keep_days"])
        except DatabaseError:  # Restarting the page would not help. The next check tries again.
            logger.exception("Expired leads could not be removed")
    Lead.objects.exists()
    return HttpResponse("ok", content_type="text/plain")


@require_GET
def thanks(request):
    return render(request, "inbound/thanks.html")


@cache_control(public=True, max_age=86400)
@require_GET
def font(request, name):
    if name not in FONT_FILES:
        raise Http404
    file, kind = FONT_FILES[name]
    return FileResponse(
        (settings.BASE_DIR / "creative" / "assets" / file).open("rb"), content_type=kind
    )
