"""The settings of a campaign that a person may change. Saving starts no run and sends nothing.

GET  /api/v1/campaigns/<campaign>/   the values, and what can be chosen
POST /api/v1/campaigns/<campaign>/save/
     the same fields, seen=<"seen">, user=<the "user" of the page>

Prices are in euros with the decimal mark of the page's language. "industries" and "signal_types"
may come several times. Answers: 400 with one sentence for each mistake, 401 without a login, 403
without the right, 404 for an unknown campaign, 409 if somebody else changed it meanwhile or
another account is signed in than the page shows.
"""

from typing import Any, cast

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.messages import success
from django.db import transaction
from django.http import HttpRequest, JsonResponse

from crm.coverage import main_name, same_place
from crm.examples import without_examples
from crm.forms import AREA, CampaignForm, follow_city
from crm.language import t
from crm.models import Campaign
from discovery.models import DiscoveryRun
from planning.navigation import overview_url

from .staff import frame, may, staff_reads, staff_writes

SEE = "crm.view_campaign"
CHANGE_IT = "crm.change_campaign"


class SettingsForm(CampaignForm):
    """Without the sources of the research: they follow the city."""

    class Meta(CampaignForm.Meta):
        fields = tuple(name for name in CampaignForm.Meta.fields if name not in AREA)


@staff_reads(SEE)
def campaign_settings(request: HttpRequest, campaign: int) -> JsonResponse:
    found = Campaign.objects.filter(pk=campaign).first()
    if not found:
        return _missing()
    form = SettingsForm(instance=found)
    values = {name: field.prepare_value(form.initial[name]) for name, field in form.fields.items()}
    values |= {name: getattr(found, name) for name in ("industries", "signal_types")}
    return JsonResponse(
        {
            **frame(request.user),
            "may_change": may(request.user, CHANGE_IT),
            "campaign": {"id": found.pk, "seen": found.updated_at.isoformat(), **values},
            "choices": {
                "cities": _cities(found),
                "personas": [name for name, _ in _choices(form, "persona")],
                "industries": _named(_industries(found)),
                "signal_types": [
                    {"value": name, "label": str(label)}
                    for name, label in _choices(form, "signal_types")
                ],
            },
        }
    )


@staff_writes(SEE, CHANGE_IT)
def save_campaign(request: HttpRequest, campaign: int) -> JsonResponse:
    with transaction.atomic():
        found = Campaign.objects.filter(pk=campaign).first()
        if not found:
            return _missing()
        if request.POST.get("seen") != found.updated_at.isoformat():
            error = t("Somebody changed this campaign in the meantime. Reload the page.")
            return JsonResponse({"error": error}, status=409)
        data = request.POST.copy()
        data["industries"] = ", ".join(request.POST.getlist("industries"))
        form = SettingsForm(data, instance=found)
        if not form.is_valid():
            return JsonResponse({"error": " ".join(_mistakes(form))}, status=400)
        follow_city(form)
        form.save()
        LogEntry.objects.log_actions(
            str(request.user.pk),
            Campaign.objects.filter(pk=found.pk),
            CHANGE,
            "Changed on the dashboard",
            single_object=True,
        )
    success(request, f"Saved. The campaign is now for {found.city}, {found.persona}.")
    return JsonResponse({"status": "saved", "next": overview_url(found.pk)})


def _mistakes(form: SettingsForm) -> list[str]:
    return [
        f"{form.fields[name].label}: {error}" if name in form.fields else str(error)
        for name, errors in form.errors.items()
        for error in errors
    ]


def _cities(campaign: Campaign) -> list[str]:
    """The cities with research on file and the present one, each once and under one name."""
    found = {main_name(campaign.city): campaign.city}
    usable = DiscoveryRun.objects.filter(campaign=campaign, coverage_warning="")
    usable = without_examples(usable, "candidates__candidate_id")
    for city in usable.values_list("city", flat=True).distinct():
        if not any(same_place(city, known) for known in found.values()):
            found[main_name(city)] = city
    return sorted(found.values())


def _industries(campaign: Campaign) -> list[str]:
    names = [*CampaignForm.usual_industries(), *campaign.industries]  # In a lasting order.
    names += [name for row in Campaign.objects.all() for name in row.industries]
    return list(dict.fromkeys(names))


def _choices(form: CampaignForm, name: str) -> list[tuple[str, str]]:
    return list(cast(Any, form.fields[name]).choices)


def _named(values: list[str]) -> list[dict]:
    return [{"value": value, "label": t(value)} for value in values]


def _missing() -> JsonResponse:
    return JsonResponse({"error": t("This campaign does not exist.")}, status=404)
