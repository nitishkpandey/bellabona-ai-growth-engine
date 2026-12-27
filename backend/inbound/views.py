import uuid

from django.core.exceptions import ValidationError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from .forms import RequestForm
from .models import identifier
from .services import KeyReused, save_submission


def _creative_from_link(request) -> str:
    """Ignore a malformed value, so a broken ad link never blocks the visitor."""
    value = request.GET.get("creative_id", "")[:64]
    try:
        identifier(value)
    except ValidationError:
        return ""
    return value


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def request_form(request):
    if request.method != "POST":
        start = {"submission_key": uuid.uuid4().hex, "creative_id": _creative_from_link(request)}
        return render(request, "inbound/form.html", {"form": RequestForm(initial=start)})
    form = RequestForm(request.POST)
    status = 400
    if form.is_valid():
        try:
            save_submission(form.cleaned_data)
            return redirect("inbound-thanks")
        except KeyReused:
            form.add_error(None, "Diese Anfrage wurde schon gespeichert. Bitte neu laden.")
            status = 409
    return render(request, "inbound/form.html", {"form": form}, status=status)


@require_GET
def thanks(request):
    return render(request, "inbound/thanks.html")
