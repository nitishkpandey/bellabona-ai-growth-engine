"""Finished ads and their results. Neither can change, so results never move to other content."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from crm.models import ValidatedModel
from inbound.models import identifier


class FixedQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("These records cannot be changed.")

    def delete(self):
        raise ValidationError("These records cannot be deleted.")


class FixedRecord(ValidatedModel):
    """Written once. A correction is a new record."""

    created_at = models.DateTimeField(auto_now_add=True)
    objects = FixedQuerySet.as_manager()

    class Meta(ValidatedModel.Meta):
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("These records cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("These records cannot be deleted.")


class CreativeVersion(FixedRecord):
    creative_id = models.CharField(max_length=64, unique=True, validators=[identifier])
    variant_id = models.CharField(max_length=16, unique=True, validators=[identifier])
    story = models.CharField(max_length=100)
    persona = models.CharField(max_length=100)
    format = models.CharField(max_length=20)
    platform = models.CharField(max_length=20)
    content = models.JSONField(help_text="Everything the ad shows, as in the brief.")
    files = models.JSONField(help_text="Finished files with their checksums.")
    # Only for ads made from results.
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="variants"
    )
    experiment = models.JSONField(default=dict, blank=True)
    # Only for a corrected ad: the earlier one, which is no longer shown or released.
    replaces = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="replaced_by"
    )

    class Meta(FixedRecord.Meta):
        ordering = ["creative_id"]

    def __str__(self):
        return f"{self.creative_id} ({self.variant_id})"

    @property
    def language(self) -> str:
        return self.content.get("language", "de")

    @property
    def translation(self) -> "CreativeVersion | None":
        """The same ad in the other language. Its ID differs only in the ending."""
        german = self.creative_id.removesuffix("-EN")
        other = german if self.language == "en" else f"{german}-EN"
        found = CreativeVersion.objects.filter(creative_id=other).first()
        return found if found and found.language != self.language else None

    @property
    def is_released(self) -> bool:
        return CreativeRelease.objects.filter(version=self).exists()

    @classmethod
    def current(cls) -> "models.QuerySet[CreativeVersion]":
        """Without ads that a corrected one has replaced. Those stay on record."""
        return cls.objects.filter(replaced_by=None)

    @property
    def is_replaced(self) -> bool:
        return CreativeVersion.objects.filter(replaces=self).exists()


class CreativeRelease(FixedRecord):
    """A person read every text of this ad and vouches for it. No program creates this record."""

    version = models.OneToOneField(
        CreativeVersion, on_delete=models.PROTECT, related_name="release"
    )
    released_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    def __str__(self):
        return f"Release of {self.version.creative_id}"


class PerformanceResult(FixedRecord):
    version = models.ForeignKey(CreativeVersion, on_delete=models.PROTECT, related_name="results")
    source = models.CharField(max_length=64, validators=[identifier])
    simulated = models.BooleanField()
    period_start = models.DateField()
    period_end = models.DateField()
    impressions = models.PositiveIntegerField()
    # Empty means not reported, which is not the same as zero.
    clicks = models.PositiveIntegerField(null=True, blank=True)
    spend_cents = models.PositiveIntegerField(null=True, blank=True)
    leads = models.PositiveIntegerField(null=True, blank=True)
    qualified_leads = models.PositiveIntegerField(null=True, blank=True)

    class Meta(FixedRecord.Meta):
        ordering = ["source", "version__creative_id", "period_start"]
        constraints = [
            models.UniqueConstraint(
                fields=["version", "source", "period_start", "period_end"],
                name="one_result_per_ad_source_and_period",
            ),
            models.CheckConstraint(
                condition=Q(period_start__lte=F("period_end")), name="period_in_order"
            ),
            models.CheckConstraint(
                condition=Q(clicks__isnull=True) | Q(clicks__lte=F("impressions")),
                name="clicks_within_impressions",
            ),
            models.CheckConstraint(
                condition=Q(leads__isnull=True) | Q(leads__lte=F("clicks")),
                name="leads_within_clicks",
            ),
            models.CheckConstraint(
                condition=Q(qualified_leads__isnull=True) | Q(qualified_leads__lte=F("leads")),
                name="qualified_within_leads",
            ),
        ]

    def __str__(self):
        kind = "simulated" if self.simulated else "reported"
        return f"{self.version.creative_id}, {self.source} ({kind})"
