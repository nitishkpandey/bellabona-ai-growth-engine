"""CRM data model.

Two ideas run through it:
* a value on a Site only earns points when verified Evidence backs it (see services.py);
* a CampaignRun is a frozen copy of the settings and results, never edited afterwards.
"""

import uuid

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, URLValidator
from django.db import models

from .safety import SIMULATION


class DataClass(models.TextChoices):
    RESEARCH = "research", "Research (real company)"
    SYNTHETIC = "synthetic", "Synthetic (test data)"
    INBOUND_TEST = "inbound_test", "Inbound test"


class ValidatedModel(models.Model):
    """Run full validation on every save, so scripts obey the same rules as the admin."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


def web_url(**kwargs):
    return models.URLField(
        max_length=500, validators=[URLValidator(schemes=["http", "https"])], **kwargs
    )


def percent_weight():
    return models.PositiveSmallIntegerField(validators=[MaxValueValidator(100)])


def text_list(value):
    if (
        not isinstance(value, list)
        or not value
        or not all(isinstance(item, str) and item.strip() for item in value)
    ):
        raise ValidationError("Enter a non-empty JSON list of text values.")
    if len(set(value)) != len(value):
        raise ValidationError("Remove the repeated values.")


def creative_settings(value):
    if not isinstance(value, dict):
        raise ValidationError("Enter a JSON object.")
    text_list(value.get("formats"))
    for key in ("angles", "batch_size"):
        if type(value.get(key)) is not int or value[key] < 1:
            raise ValidationError(f"{key} must be a whole number above zero.")


class Campaign(ValidatedModel):
    WEIGHTS = ("local_size", "lunch_gap", "attendance", "signals", "buyer", "delivery")
    PLAIN = (
        "version",
        "city",
        "region",
        "radius_km",
        "candidate_source",
        "regional_extract",
        "min_employees_at_site",
        "max_employees_at_site",
        "industries",
        "persona",
        "locale",
        "creative",
        "mode",
        "source_city",
        "signal_types",
    )
    OFFER = ("min_cents", "max_cents", "currency", "cta")
    # Settings for later builds. Stored and snapshotted now, not acted on yet.
    LATER = ("ai", "source_limits", "source_policy", "inbound", "outreach", "creative_attribution")

    version = models.CharField(max_length=80, unique=True)
    city = models.CharField(max_length=120)
    region = models.CharField(max_length=120)
    source_city = models.CharField(
        max_length=120, help_text="City the research data was collected for."
    )
    source_region = models.CharField(
        max_length=120, help_text="Region the research data was collected for."
    )
    radius_km = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
        help_text="Stored with each run. Not checked yet, because sites have no coordinates.",
    )
    candidate_source = web_url()
    regional_extract = web_url()
    min_employees_at_site = models.PositiveIntegerField()
    max_employees_at_site = models.PositiveIntegerField(null=True, blank=True)
    industries = models.JSONField(validators=[text_list])
    persona = models.CharField(max_length=120)
    locale = models.CharField(max_length=20)
    offer_min_cents = models.PositiveIntegerField(help_text="Whole euro cents.")
    offer_max_cents = models.PositiveIntegerField(help_text="Whole euro cents.")
    offer_currency = models.CharField(max_length=3)
    offer_cta = models.CharField(max_length=200)
    weight_local_size = percent_weight()
    weight_lunch_gap = percent_weight()
    weight_attendance = percent_weight()
    weight_signals = percent_weight()
    weight_buyer = percent_weight()
    weight_delivery = percent_weight()
    signal_types = models.JSONField(validators=[text_list])
    creative = models.JSONField(validators=[creative_settings])
    later_settings = models.JSONField(default=dict, blank=True)
    mode = models.CharField(
        max_length=20, choices=[(SIMULATION, "Simulation")], default=SIMULATION, editable=False
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["version"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(mode=SIMULATION), name="campaign_simulation_only"
            )
        ]

    def __str__(self):
        return f"{self.city}, {self.persona}"

    def clean(self):
        # These settings are merged into the snapshot, so they must not replace a checked one.
        if not isinstance(self.later_settings, dict) or set(self.later_settings) - set(self.LATER):
            raise ValidationError(f"Later settings may only contain: {', '.join(self.LATER)}.")
        # Checked here too, because hidden fields are skipped by admin form validation.
        if self.mode != SIMULATION:
            raise ValidationError("Only simulation mode exists.")
        weights = [getattr(self, f"weight_{name}") for name in self.WEIGHTS]
        if None not in weights and sum(weights) != 100:
            raise ValidationError(f"Scoring weights must add up to 100, not {sum(weights)}.")
        low, high = self.min_employees_at_site, self.max_employees_at_site
        if low is not None and high is not None and low > high:
            raise ValidationError("Minimum employees cannot be above the maximum.")
        low, high = self.offer_min_cents, self.offer_max_cents
        if low is not None and high is not None and low > high:
            raise ValidationError("Minimum price cannot be above the maximum.")

    def as_settings(self) -> dict:
        """The campaign in the same shape as campaigns/campaign.json."""
        return {
            **{name: getattr(self, name) for name in self.PLAIN},
            "offer": {name: getattr(self, f"offer_{name}") for name in self.OFFER},
            "weights": {name: getattr(self, f"weight_{name}") for name in self.WEIGHTS},
            **self.later_settings,
        }


class Company(ValidatedModel):
    data_class = models.CharField(max_length=20, choices=DataClass)
    company_id = models.SlugField(max_length=120)
    name = models.CharField(max_length=200)
    industry = models.CharField(max_length=120, blank=True, help_text="In campaign wording.")
    industry_as_published = models.CharField(max_length=120, blank=True)
    company_staff = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="This legal entity, all sites. Never used as site headcount.",
    )
    global_staff = models.PositiveIntegerField(
        null=True, blank=True, help_text="Whole group worldwide. Never used as site headcount."
    )

    # Django adds these from Site.company and Contact.company. Declared for type checkers only.
    sites: "models.Manager[Site]"
    contacts: "models.Manager[Contact]"

    class Meta:
        verbose_name_plural = "companies"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["data_class", "company_id"], name="unique_company")
        ]

    def __str__(self):
        return self.name

    def clean(self):
        if self.pk and self.sites.exclude(data_class=self.data_class).exists():
            raise ValidationError("A company and its sites must have the same data class.")


class Site(ValidatedModel):
    class Canteen(models.TextChoices):
        UNKNOWN = "unknown", "Unknown"
        YES = "yes", "Yes, at this site"
        NO = "no", "No canteen at this site"
        REPORTED = "reported", "Reported at this site, needs checking"

    data_class = models.CharField(max_length=20, choices=DataClass)
    site_id = models.SlugField(max_length=120)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="sites")
    city = models.CharField(max_length=120, blank=True)
    search_city = models.CharField(
        max_length=120, help_text="Campaign city this site was researched for."
    )
    address = models.CharField(max_length=300, blank=True, help_text="Published company address.")
    agency_listing = models.BooleanField(
        null=True, blank=True, help_text="Is this an advert by an agency for an unnamed client?"
    )
    city_staff_band = models.CharField(
        max_length=60, blank=True, help_text="As published, for the whole city. Context only."
    )
    city_staff = models.PositiveIntegerField(
        null=True, blank=True, help_text="All company sites in this city. Context only."
    )
    site_staff = models.PositiveIntegerField(
        null=True, blank=True, help_text="Employees at this address. Leave empty if unknown."
    )
    daily_attendance = models.PositiveIntegerField(
        null=True, blank=True, help_text="People on site per day. Leave empty if unknown."
    )
    attendance_confirmed = models.BooleanField(
        null=True, blank=True, help_text="Is on-site attendance high enough to matter?"
    )
    canteen = models.CharField(max_length=20, choices=Canteen, default=Canteen.UNKNOWN)
    lunch_dissatisfied = models.BooleanField(null=True, blank=True)
    delivery_confirmed = models.BooleanField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Django adds these from Evidence.site and company. Declared for type checkers only.
    evidence: "models.Manager[Evidence]"
    company_id: int

    class Meta:
        ordering = ["site_id"]
        constraints = [
            models.UniqueConstraint(fields=["data_class", "site_id"], name="unique_site")
        ]

    def __str__(self):
        # The history of the admin keeps this text, so it is always in English.
        return f"{self.site_id} ({DataClass(self.data_class).label})"

    def clean(self):
        if self.company_id and self.company.data_class != self.data_class:
            raise ValidationError("A site and its company must have the same data class.")


class Contact(ValidatedModel):
    """A publicly named person. Kept out of run snapshots so it can be erased on request."""

    company_id: int  # Django adds this from company. Declared for type checkers only.

    class Authority(models.TextChoices):
        UNCONFIRMED = "unconfirmed", "Unconfirmed"
        CONFIRMED = "confirmed", "Confirmed lunch buyer"

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="contacts")
    name = models.CharField(max_length=200)
    role = models.CharField(max_length=200)
    persona = models.CharField(
        max_length=120, blank=True, help_text="Matching campaign persona, once confirmed."
    )
    lunch_authority = models.CharField(
        max_length=20, choices=Authority, default=Authority.UNCONFIRMED
    )
    source_url = web_url()
    checked_on = models.DateField()
    named_in = models.ManyToManyField(
        "Evidence",
        editable=False,
        related_name="people",
        help_text="The evidence that names this person. It shows for which offices.",
    )

    class Meta:
        ordering = ["company", "name"]
        constraints = [
            models.UniqueConstraint(fields=["company", "name", "role"], name="unique_contact")
        ]

    def __str__(self):
        # Django copies this text into its admin log, where a deleted person's name would remain.
        return f"Contact {self.pk}"


class ErasedContact(models.Model):
    """A fingerprint of a deleted or corrected contact name, so that no import brings it back."""

    key = models.CharField(max_length=64, unique=True)
    erased_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Erased contact {self.pk}"


class Evidence(ValidatedModel):
    class Field(models.TextChoices):
        SITE_STAFF = "site_staff", "Staff at this site"
        CANTEEN = "canteen", "Canteen at this site (yes/no)"
        DISSATISFACTION = "lunch_dissatisfaction", "Lunch dissatisfaction (yes/no)"
        ATTENDANCE = "attendance", "Meaningful attendance (yes/no)"
        DELIVERY = "delivery", "Delivery feasible (yes/no)"
        SIGNAL = "signal", "Buying signal (type)"
        GENUINE_INTEREST = "genuine_interest", "Genuine interest (yes/no)"
        SIMULATED_INTEREST = "simulated_interest", "Simulated interest (yes/no)"
        CITY_STAFF_BAND = "city_staff_band", "Published staff band"
        ADDRESS = "listed_address", "Published address"
        EXECUTIVE = "public_executive", "Public executive (role)"
        CONTACT = "public_contact", "Published contact (role)"
        MEAL_NOTE = "meal_note", "Lunch or canteen note"
        CLOSED = "closed", "This office is closed (yes/no)"

    class Scope(models.TextChoices):
        SITE = "site", "This site"
        CITY = "city", "All sites in the city"
        COMPANY = "company", "The company"
        GROUP = "group", "Company or group"
        UNSPECIFIED = "unspecified", "Not stated"

    class Confidence(models.TextChoices):
        VERIFIED = "verified", "Verified by a person"
        REPORTED = "reported", "Reported by the source, not verified"

    class Origin(models.TextChoices):
        IMPORTED = "imported", "Imported or entered by a person"
        READ = "read", "Read automatically from the page"

    YES_NO = (
        "canteen",
        "lunch_dissatisfaction",
        "attendance",
        "delivery",
        "genuine_interest",
        "simulated_interest",
        "closed",
    )

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="evidence")
    site_id: int  # Django adds this from site. Declared for type checkers only.
    field = models.CharField(max_length=40, choices=Field)
    value = models.CharField(max_length=500)
    scope = models.CharField(max_length=20, choices=Scope)
    confidence = models.CharField(max_length=20, choices=Confidence)
    source_url = web_url(blank=True)
    excerpt = models.TextField(blank=True, help_text="Exact words from the source.")
    event_date = models.DateField(null=True, blank=True)
    date_as_published = models.CharField(
        max_length=200, blank=True, help_text="If the source gives no exact day, such as 2026-08."
    )
    checked_on = models.DateField()
    # Reading a page again may only replace what the reader itself found there.
    origin = models.CharField(
        max_length=20, choices=Origin, default=Origin.IMPORTED, editable=False
    )

    class Meta:
        verbose_name_plural = "evidence"
        ordering = ["site", "field", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["site", "field", "value", "scope", "source_url"], name="unique_evidence"
            )
        ]

    def __str__(self):
        # In English like the text of a site.
        return f"{self.Field(self.field).label}: {self.value}"

    def clean(self):
        self.value = self.value.strip()
        if self.field == self.Field.SITE_STAFF:
            if not (self.value.isascii() and self.value.isdigit()):
                raise ValidationError({"value": "Enter a whole number of employees."})
            self.value = str(int(self.value))
        elif self.field in self.YES_NO:
            self.value = self.value.lower()
            if self.value not in ("yes", "no"):
                raise ValidationError({"value": "Enter yes or no."})
        if self.site_id and not self.source_url and self.site.data_class == DataClass.RESEARCH:
            raise ValidationError({"source_url": "Research evidence needs a source link."})


class ImmutableQuerySet(models.QuerySet):
    def delete(self):
        raise ValidationError("Run history cannot be deleted.")


class ImmutableModel(models.Model):
    """Create once. Database triggers also refuse updates and deletions."""

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Run history cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Run history cannot be deleted.")


class CampaignRun(ImmutableModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, related_name="runs")
    campaign_version = models.CharField(max_length=80)
    data_class = models.CharField(max_length=20, choices=DataClass)
    settings = models.JSONField()
    settings_hash = models.CharField(max_length=64)
    coverage_warning = models.TextField(blank=True)
    notes = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    # Django adds these from ScoreResult.run and campaign. Declared for type checkers only.
    results: "models.Manager[ScoreResult]"
    campaign_id: int

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        when = self.created_at.strftime("%Y-%m-%d %H:%M:%S")
        return f"{self.settings['city']}, {self.settings['persona']}, {when} UTC"


class ScoreResult(ImmutableModel):
    run = models.ForeignKey(CampaignRun, on_delete=models.PROTECT, related_name="results")
    run_id: uuid.UUID  # Django adds this from run. Declared for type checkers only.
    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="results")
    site_id: int
    rank = models.PositiveIntegerField()
    site_ref = models.CharField(max_length=120)
    company_name = models.CharField(max_length=200)
    industry = models.CharField(max_length=120, blank=True)
    city = models.CharField(max_length=120, blank=True)
    address = models.CharField(max_length=300, blank=True)
    site_staff = models.PositiveIntegerField(null=True, help_text="Verified value used, if any.")
    canteen = models.CharField(max_length=20)
    size = models.CharField(max_length=20)
    eligibility = models.CharField(max_length=20)
    eligibility_reasons = models.JSONField()
    score = models.DecimalField(max_digits=4, decimal_places=1)
    factors = models.JSONField()
    evidence = models.JSONField()
    low_priority = models.BooleanField()
    qualified = models.BooleanField()

    class Meta:
        ordering = ["run", "rank"]
        constraints = [
            models.UniqueConstraint(fields=["run", "site"], name="unique_result_per_run"),
            models.UniqueConstraint(fields=["run", "rank"], name="unique_rank_per_run"),
        ]

    def __str__(self):
        return f"#{self.rank} {self.site_ref}"
