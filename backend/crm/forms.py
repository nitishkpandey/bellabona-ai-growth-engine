"""The campaign as a person fills it in: words, euros and boxes to tick instead of raw settings."""

import json
from decimal import Decimal
from typing import cast

from django import forms
from django.conf import settings
from django.utils.text import slugify

from .coverage import same_place, use_map_of
from .examples import without_examples
from .importers import campaign_values
from .language import decimal_mark, t_lazy
from .models import Campaign, CampaignRun, DataClass

AREA = ("region", "source_city", "source_region", "candidate_source", "regional_extract")


class EuroField(forms.DecimalField):
    """Shown in euros, stored in whole cents."""

    def __init__(self, **options):
        super().__init__(min_value=0, max_value=100_000, decimal_places=2, localize=True, **options)
        self.widget = forms.TextInput({"inputmode": "decimal", "data-number": ""})

    def prepare_value(self, value):
        return decimal_mark(f"{Decimal(value) / 100:.2f}") if isinstance(value, int) else value

    def clean(self, value):
        return int(super().clean(value) * 100)

    def has_changed(self, initial, data):
        return self.prepare_value(initial) != data


class WordsField(forms.CharField):
    """A list, written with commas."""

    def prepare_value(self, value):
        return ", ".join(value) if isinstance(value, list) else value

    def clean(self, value):
        return [word.strip() for word in super().clean(value).split(",") if word.strip()]

    def has_changed(self, initial, data):
        return self.prepare_value(initial) != data


def known_area(campaign: Campaign) -> tuple[str, str, str] | None:
    """Region, source city and source region of the newest usable research in this city."""
    usable = campaign.discoveries.filter(coverage_warning="")
    for found in without_examples(usable, "candidates__candidate_id"):
        if same_place(found.city, campaign.city):
            return found.region, found.city, found.region
    runs = CampaignRun.objects.filter(
        campaign=campaign, coverage_warning="", data_class=DataClass.RESEARCH
    )
    for run in without_examples(runs, "results__site_ref"):
        used = run.settings
        if same_place(used["city"], campaign.city):
            return used["region"], used["source_city"], used["source_region"]
    return None


def follow_city(form: forms.ModelForm) -> bool:
    """A new city brings its own region and source, if this campaign has research there."""
    campaign, given = form.instance, {"region", "source_city", "source_region"}
    if "city" not in form.changed_data or given & set(form.changed_data):
        return False
    if known := known_area(campaign):
        campaign.region, campaign.source_city, campaign.source_region = known
        if not {"regional_extract", "candidate_source"} & set(form.changed_data):
            use_map_of(campaign, campaign.city)
    return bool(known)


class CampaignForm(forms.ModelForm):
    persona = forms.ChoiceField(
        label=t_lazy("Persona"), help_text=t_lazy("Who the drafts are written for.")
    )
    industries = WordsField(
        label=t_lazy("Industries"),
        help_text=t_lazy("Separate them with commas."),
        widget=forms.Textarea({"rows": 2}),
    )
    signal_types = forms.MultipleChoiceField(
        label=t_lazy("Buying signals"), widget=forms.CheckboxSelectMultiple
    )
    offer_min_cents = EuroField(label=t_lazy("Lowest price per meal in €"))
    offer_max_cents = EuroField(label=t_lazy("Highest price per meal in €"))

    class Meta:
        model = Campaign
        # The rest is for the programs. It comes from campaigns/campaign.json and stays as it is.
        fields = (
            *("city", "persona", "min_employees_at_site", "max_employees_at_site", "industries"),
            *("signal_types", "offer_min_cents", "offer_max_cents", "offer_cta"),
            *(f"weight_{name}" for name in Campaign.WEIGHTS),
            *AREA,
        )
        labels = {
            "min_employees_at_site": t_lazy("Employees at the office, at least"),
            "max_employees_at_site": t_lazy("Employees at the office, at most"),
            "offer_cta": t_lazy("Button text in ads and on the calculator"),
            "source_city": t_lazy("Researched city"),
            "source_region": t_lazy("Researched region"),
            "candidate_source": t_lazy("Source of the companies"),
            "regional_extract": t_lazy("Source of the map"),
            "weight_local_size": t_lazy("Size of the office"),
            "weight_lunch_gap": t_lazy("Lunch gap"),
            "weight_attendance": t_lazy("Office days"),
            "weight_signals": t_lazy("Buying signals"),
            "weight_buyer": t_lazy("Known buyer"),
            "weight_delivery": t_lazy("Delivery"),
        }
        help_texts = {
            "max_employees_at_site": t_lazy("Leave empty for no limit."),
            "source_city": "",
            "source_region": "",
        }

    def __init__(self, *args, instance=None, **options):
        if instance is None:  # A new campaign starts with the settings of the file.
            path = settings.CAMPAIGNS_DIR / "campaign.json"
            values = campaign_values(json.loads(path.read_text(encoding="utf-8")))
            instance = Campaign(**values | dict.fromkeys(AREA, ""))  # These differ by city.
        super().__init__(*args, instance=instance, **options)
        if "persona" not in self.fields:
            return  # This person may only read it.
        from engines.outreach_engine.sequences import COPY  # Needs the models of other apps.

        written_for = json.loads(COPY.read_text(encoding="utf-8"))["personas"]
        personas = dict.fromkeys([*written_for, instance.persona])
        persona = cast(forms.ChoiceField, self.fields["persona"])
        persona.choices = [(name, name) for name in personas]
        signals = dict.fromkeys([*settings.SIGNAL_MAX_AGE_DAYS, *instance.signal_types])
        signal_types = cast(forms.MultipleChoiceField, self.fields["signal_types"])
        signal_types.choices = [(name, t_lazy(name.replace("_", " "))) for name in signals]

    @staticmethod
    def usual_industries() -> list[str]:
        path = settings.CAMPAIGNS_DIR / "campaign.json"
        return campaign_values(json.loads(path.read_text(encoding="utf-8")))["industries"]

    def clean(self):
        super().clean()
        values = self.cleaned_data
        if not self.instance.pk and values.get("city"):
            name = slugify(f"{values['city']} {values.get('persona', '')}")[:70].strip(
                "-"
            )  # It holds 80.
            taken = set(Campaign.objects.values_list("version", flat=True))
            more = (f"{name}-{number}" for number in range(2, len(taken) + 3))
            free = (option for option in (name, *more) if option not in taken)
            self.instance.version = next(free)
        return values
