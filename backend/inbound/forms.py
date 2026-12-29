import json
import re
from decimal import Decimal
from pathlib import Path

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

from crm.language import is_german, t, t_lazy
from engines.inbound_engine.calculator import Comparison, Option, Workplace, compare

from .models import Lead

SETTINGS = json.loads((Path(__file__).parent / "settings.json").read_text(encoding="utf-8"))
_THOUSANDS = re.compile(r"-?[1-9][0-9]{0,2}(\.[0-9]{3})+(,[0-9]+)?")
_ONE_LINE = RegexValidator(
    r"[\x00-\x1f\x7f-\x9f\u2028\u2029]",
    t_lazy("Please enter a single line of text."),
    inverse_match=True,
)
_PLAIN = re.compile(r"-?[0-9]+([.,][0-9]+)?")


def swap_marks(text: str) -> str:
    """1.000,50 as 1,000.50 and back. Each means in its language what the other one means."""
    return text.translate(str.maketrans(",.", ".,"))


class NumberField(forms.DecimalField):
    """Reads 3,50 and 3.50 as well as 1.000 and 1.000,50 the way a German reader means them.

    No group of thousands starts with a zero, so 0.500 is a half and never five hundred. On an
    English page the two marks have changed places, and nothing else is different.
    """

    widget = forms.TextInput
    option = ""  # What the cost belongs to, where two fields have the same name.

    def __init__(self, **options):
        super().__init__(**options)
        self.widget.attrs["data-number"] = ""  # For language_switch.js.
        self.widget.attrs["inputmode"] = "decimal" if self.decimal_places else "numeric"

    def to_python(self, value):
        text = str(value).strip() if value is not None else ""
        if not is_german():
            text = swap_marks(text)
        if _THOUSANDS.fullmatch(text):
            text = text.replace(".", "")
        elif text and not _PLAIN.fullmatch(text):
            raise ValidationError(self.error_messages["invalid"], code="invalid")
        return super().to_python(text.replace(",", "."))

    def prepare_value(self, value):
        if isinstance(value, Decimal) and is_german():
            return str(value).replace(".", ",")
        return value


class WholeNumberField(NumberField):
    def __init__(self, **options):
        super().__init__(decimal_places=0, **options)

    def clean(self, value):
        found = super().clean(value)
        return None if found is None else int(found)


def _headcount(**options) -> WholeNumberField:
    return WholeNumberField(
        label=t_lazy("Employees at this location"), min_value=1, max_value=1_000_000, **options
    )


def _percent(label: str, help_text: str) -> NumberField:
    return NumberField(
        label=t_lazy(label),
        help_text=t_lazy(help_text),
        min_value=0,
        max_value=100,
        decimal_places=1,
    )


def _fixed(help_text: str) -> NumberField:
    return NumberField(
        label=t_lazy("Fixed cost per month in €"),
        help_text=t_lazy(help_text),
        min_value=0,
        max_value=SETTINGS["highest_fixed_cost"],
        decimal_places=2,
    )


def _per_meal(label: str, help_text: str) -> NumberField:
    return NumberField(
        label=t_lazy(label),
        help_text=t_lazy(help_text),
        min_value=0,
        max_value=SETTINGS["highest_cost_per_meal"],
        decimal_places=2,
    )


class CalculatorForm(forms.Form):
    """The visitor's own numbers. Nothing entered here is stored."""

    OPTIONS = {
        "canteen": "Own canteen",
        "delivery": "Office lunch, delivered",
        "allowance": "Meal allowance",
    }

    headcount = _headcount()
    attendance = _percent("Of these in the office, in %", "Average on a working day")
    participation = _percent("Of these eating along, in %", "Share of the people present")
    working_days = WholeNumberField(
        label=t_lazy("Working days per month"), min_value=1, max_value=31
    )
    canteen_fixed = _fixed("For example staff, rent, equipment, maintenance")
    canteen_per_meal = _per_meal("Cost per meal in €", "After deducting what employees pay")
    delivery_fixed = _fixed("If there is a cost that does not depend on the number of meals")
    delivery_per_meal = _per_meal(
        "Employer subsidy per meal in €", "Employees pay the rest of the price"
    )
    allowance_fixed = _fixed("For example fees of the provider")
    allowance_per_meal = _per_meal(
        "Employer subsidy per meal in €", "Only for days on which the allowance is used"
    )

    def __init__(self, data=None):
        examples = {name: Decimal(value) for name, value in SETTINGS["examples"].items()}
        super().__init__(data, initial=examples, auto_id="calc_%s")
        for name, fields in self.option_fields:
            for field in fields:
                if isinstance(field.field, NumberField):
                    field.field.option = name

    @property
    def people_fields(self) -> list[forms.BoundField]:
        return [self[n] for n in ("headcount", "attendance", "participation", "working_days")]

    # Usually zero, so they wait folded up below the three options.
    RARE = ("delivery_fixed", "allowance_fixed")

    @property
    def usual_fields(self) -> list[tuple[str, list[forms.BoundField]]]:
        return [
            (name, [field for field in fields if field.name not in self.RARE])
            for name, fields in self.option_fields
        ]

    @property
    def rare_fields(self) -> list[tuple[str, forms.BoundField]]:
        return [
            (name, f) for name, fields in self.option_fields for f in fields if f.name in self.RARE
        ]

    @property
    def rare_used(self) -> bool:
        return self.is_bound and any(
            field.errors or self.cleaned_data.get(field.name) for _, field in self.rare_fields
        )

    @property
    def option_fields(self) -> list[tuple[str, list[forms.BoundField]]]:
        return [
            (t(name), [self[f"{key}_fixed"], self[f"{key}_per_meal"]])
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
            Option(t(name), values[f"{key}_fixed"], values[f"{key}_per_meal"])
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
    website = forms.CharField(required=False, label=t_lazy("Please leave empty"))

    class Meta:
        model = Lead
        fields = ("submission_key", "creative_id", "name", "company", "email", "headcount")
        labels = {"name": t_lazy("Name"), "company": t_lazy("Company"), "email": t_lazy("Email")}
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
