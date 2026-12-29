import logging
import uuid
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.formats import date_format
from django.views.decorators.cache import cache_control, never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods

from crm.language import asked_for, is_german, t
from crm.models import Campaign
from engines.inbound_engine.lead_capture import (
    KeyReused,
    TooManyRequests,
    remove_expired,
    save_submission,
)

from .forms import SETTINGS, CalculatorForm, RequestForm, swap_marks
from .models import MAX_ID, Lead, identifier
from .visitors import count_request

logger = logging.getLogger(__name__)

# The only files this site hands out. The names in the address never become a path.
FONT_FILES = {
    "figtree.ttf": ("Figtree.ttf", "font/ttf"),
    "figtree-lizenz.txt": ("Figtree-OFL.txt", "text/plain; charset=utf-8"),
}


def _creative_from_link(request) -> str:
    """Ignore a malformed value, so a broken ad link never blocks the visitor."""
    value = request.GET.get("creative_id", "")
    try:
        if len(value) > MAX_ID:  # Cut short, it could be another ad's identifier.
            return ""
        identifier(value)
    except ValidationError:
        return ""
    return value


def _calculation(request) -> dict:
    """The calculator and, once its numbers are valid, the comparison. Both come from the link."""
    entered = any(name in request.GET for name in CalculatorForm.base_fields)
    values = {name: request.GET.get(name, "") for name in CalculatorForm.base_fields if entered}
    if not _written_as_shown(request):
        values = {name: swap_marks(text) for name, text in values.items()}
    form = CalculatorForm(values if entered else None)
    creative = _creative_from_link(request)
    extra = {"creative_id": creative} if creative else {}
    here = {} if is_german() else {"lang": "en"}
    other = {name: swap_marks(text) for name, text in values.items()}
    context = {
        "calculator": form,
        "creative_id": creative,
        "english": not is_german(),
        "query": urlencode({**values, **extra, **here}),
        "other_query": urlencode({**other, **extra}),
    }
    if entered and form.is_valid():
        context["result"] = form.comparison()
        context["examples"] = form.unchanged_examples()
    return context


def _written_as_shown(request) -> bool:
    """An address or form without "lang" has German numbers, also when it is shown in English."""
    return is_german() or bool(asked_for(request))


def _campaign_words() -> dict:
    """City and call to action of the campaign. The page also works without one."""
    wanted = settings.FORM_CAMPAIGN
    chosen = Campaign.objects.filter(version=wanted) if wanted else Campaign.objects.all()
    campaigns = list(chosen[:2])
    if len(campaigns) == 1:
        return {"city": campaigns[0].city, "cta": campaigns[0].offer_cta}
    if wanted or campaigns:  # Guessing could promise the wrong city.
        logger.warning("The page names no city: set FORM_CAMPAIGN to an existing campaign version")
    return {}


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "HEAD", "POST"])
def request_form(request):
    context = {**_calculation(request), **_campaign_words()}
    form, status = None, 200
    if request.method == "POST":
        entries = request.POST.copy()
        if not _written_as_shown(request):
            entries["headcount"] = swap_marks(entries.get("headcount", ""))
        form, status = RequestForm(entries), 400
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
                form.add_error(None, t("This request was saved already. Please reload the page."))
                status = 409
            except TooManyRequests:
                form.add_error(
                    None, t("Too many requests are coming in right now. Please try again later.")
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
def report(request):
    """The comparison on one printable page. Without valid numbers, back to the calculator."""
    context = _calculation(request)
    if "result" not in context:
        return redirect("inbound-form")
    context["today"] = date_format(timezone.localdate(), "d.m.Y" if is_german() else "j F Y")
    return render(request, "inbound/report.html", context)


@never_cache
@require_GET
def health(request):
    """For the hosting provider, which calls this every few seconds.

    It proves that the database answers, and shows whether requests past their time could be
    removed. The page also removes them every hour by itself, see public_wsgi.py.
    """
    state = "ok"
    if settings.HOSTING:
        try:
            remove_expired(settings.HOSTING["keep_days"])
        except DatabaseError:  # Status 200, because restarting the page would not help.
            logger.exception("Expired leads could not be removed")
            state = "ok, but cleanup failed"
    Lead.objects.exists()
    return HttpResponse(state, content_type="text/plain")


@never_cache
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
