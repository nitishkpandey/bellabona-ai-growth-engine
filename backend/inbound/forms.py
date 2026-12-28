import json
import re
from decimal import Decimal
from pathlib import Path

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

from engines.inbound_engine.calculator import Comparison, Option, Workplace, compare

from .models import Lead

SETTINGS = json.loads((Path(__file__).parent / "settings.json").read_text(encoding="utf-8"))
_THOUSANDS = re.compile(r"-?[1-9][0-9]{0,2}(\.[0-9]{3})+(,[0-9]+)?")
_ONE_LINE = RegexValidator(
    r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", "Bitte nur eine Zeile Text eingeben.", inverse_match=True
)
_PLAIN = re.compile(r"-?[0-9]+([.,][0-9]+)?")


class GermanNumberField(forms.DecimalField):
    """Reads 3,50 and 3.50 as well as 1.000 and 1.000,50 the way a German reader means them.

    No group of thousands starts with a zero, so 0.500 is a half and never five hundred.
    """

    widget = forms.TextInput

    def __init__(self, **options):
        super().__init__(**options)
        self.widget.attrs["inputmode"] = "decimal" if self.decimal_places else "numeric"

    def to_python(self, value):
        text = str(value).strip() if value is not None else ""
        if _THOUSANDS.fullmatch(text):
            text = text.replace(".", "")
        elif text and not _PLAIN.fullmatch(text):
            raise ValidationError(self.error_messages["invalid"], code="invalid")
        return super().to_python(text.replace(",", "."))

    def prepare_value(self, value):
        return str(value).replace(".", ",") if isinstance(value, Decimal) else value


class WholeNumberField(GermanNumberField):
    def __init__(self, **options):
        super().__init__(decimal_places=0, **options)

    def clean(self, value):
        found = super().clean(value)
        return None if found is None else int(found)


def _headcount(**options) -> WholeNumberField:
    return WholeNumberField(
        label="Mitarbeitende am Standort", min_value=1, max_value=1_000_000, **options
    )


def _percent(label: str, help_text: str) -> GermanNumberField:
    return GermanNumberField(
        label=label, help_text=help_text, min_value=0, max_value=100, decimal_places=1
    )


def _fixed(help_text: str) -> GermanNumberField:
    return GermanNumberField(
        label="Fixkosten pro Monat in €",
        help_text=help_text,
        min_value=0,
        max_value=SETTINGS["highest_fixed_cost"],
        decimal_places=2,
    )


def _per_meal(label: str, help_text: str) -> GermanNumberField:
    return GermanNumberField(
        label=label,
        help_text=help_text,
        min_value=0,
        max_value=SETTINGS["highest_cost_per_meal"],
        decimal_places=2,
    )


class CalculatorForm(forms.Form):
    """The visitor's own numbers. Nothing entered here is stored."""

    OPTIONS = {
        "canteen": "Eigene Kantine",
        "delivery": "Office Lunch, geliefert",
        "allowance": "Essenszuschuss",
    }

    headcount = _headcount()
    attendance = _percent("Davon im Büro in %", "Durchschnitt an einem Arbeitstag")
    participation = _percent("Davon essen mit in %", "Anteil der Anwesenden")
    working_days = WholeNumberField(label="Arbeitstage pro Monat", min_value=1, max_value=31)
    canteen_fixed = _fixed("Zum Beispiel Personal, Miete, Geräte, Wartung")
    canteen_per_meal = _per_meal(
        "Kosten pro Essen in €", "Nach Abzug dessen, was Mitarbeitende zahlen"
    )
    delivery_fixed = _fixed("Falls etwas unabhängig von der Zahl der Essen anfällt")
    delivery_per_meal = _per_meal(
        "Arbeitgeberzuschuss pro Essen in €", "Den Rest des Preises zahlen die Mitarbeitenden"
    )
    allowance_fixed = _fixed("Zum Beispiel Gebühren des Anbieters")
    allowance_per_meal = _per_meal(
        "Arbeitgeberzuschuss pro Essen in €", "Nur für Tage, an denen der Zuschuss genutzt wird"
    )

    def __init__(self, data=None):
        examples = {name: Decimal(value) for name, value in SETTINGS["examples"].items()}
        super().__init__(data, initial=examples, auto_id="calc_%s")

    @property
    def people_fields(self) -> list[forms.BoundField]:
        return [self[n] for n in ("headcount", "attendance", "participation", "working_days")]

    @property
    def option_fields(self) -> list[tuple[str, list[forms.BoundField]]]:
        return [
            (name, [self[f"{key}_fixed"], self[f"{key}_per_meal"]])
            for key, name in self.OPTIONS.items()
        ]

    def comparison(self) -> Comparison:
        values = self.cleaned_data
        workplace = Workplace(
            values["headcount"],
            values["attendance"],
            values["participation"],
            values["working_days"],
        )
        options = [
            Option(name, values[f"{key}_fixed"], values[f"{key}_per_meal"])
            for key, name in self.OPTIONS.items()
        ]
        return compare(workplace, options)

    def unchanged_examples(self) -> list[str]:
        """Cost fields that still hold our example, so that nobody takes them for facts."""
        return [
            f"{name}: {field.label}"
            for name, fields in self.option_fields
            for field in fields
            if self.cleaned_data[field.name] == self.initial[field.name]
        ]


class RequestForm(forms.ModelForm):
    headcount = _headcount()
    # Invisible to people. Programs that fill in every field give themselves away.
    website = forms.CharField(required=False, label="Bitte leer lassen")

    class Meta:
        model = Lead
        fields = ("submission_key", "creative_id", "name", "company", "email", "headcount")
        labels = {"name": "Name", "company": "Unternehmen", "email": "E-Mail"}
        widgets = {
            "submission_key": forms.HiddenInput,
            "creative_id": forms.HiddenInput,
            "name": forms.TextInput({"autocomplete": "name"}),
            "company": forms.TextInput({"autocomplete": "organization"}),
            "email": forms.EmailInput({"autocomplete": "email"}),
        }

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        for name in ("name", "company"):
            self.fields[name].validators.append(_ONE_LINE)

    def validate_unique(self):
        """A repeated key is a retry, which save_submission handles."""

    @property
    def details(self) -> dict:
        return {name: self.cleaned_data[name] for name in self.Meta.fields}
