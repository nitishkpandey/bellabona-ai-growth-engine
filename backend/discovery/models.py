"""Discovered places, kept apart from the CRM until a sample is chosen for research."""

import uuid

from django.db import models

from crm.models import Campaign, CampaignRun, ImmutableModel, ScoreResult


class DiscoveryRun(models.Model):
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, related_name="discoveries")
    city = models.CharField(max_length=120)
    region = models.CharField(max_length=120)
    radius_km = models.PositiveSmallIntegerField()
    source = models.JSONField()
    coverage_warning = models.TextField(blank=True)
    counts = models.JSONField(default=dict)
    sample = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    # Django adds this from Candidate.run. Declared for type checkers only.
    candidates: "models.Manager[Candidate]"

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return f"Discovery {self.pk}, {self.city}"


class Candidate(models.Model):
    class Status(models.TextChoices):
        EMPLOYER = "employer", "Distinct local employer site"
        DUPLICATE = "duplicate", "Duplicate of another row"
        MATCH_REVIEW = "match_review", "Possible duplicate, needs review"
        KNOWN = "known", "Already in the CRM"
        AGENCY = "agency", "Staffing agency"
        NON_TARGET = "non_target", "Not a target type of organisation"
        NEARBY_CITY = "nearby_city", "In range, but in another city"
        OUTSIDE_AREA = "outside_area", "Outside the radius"
        UNRESOLVED = "unresolved", "Address or location missing"

    # Each campaign keeps its own candidates per city, so a second one takes nothing away.
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, related_name="candidates")
    campaign_id: int | None  # Django adds this from campaign. Declared for type checkers only.
    search_city = models.CharField(max_length=120)
    candidate_id = models.SlugField(max_length=60)
    run = models.ForeignKey(DiscoveryRun, on_delete=models.CASCADE, related_name="candidates")
    name = models.CharField(max_length=200)
    industry = models.CharField(max_length=120, blank=True)
    office_type = models.CharField(max_length=80)
    address = models.CharField(max_length=300, blank=True)
    city = models.CharField(max_length=120, blank=True)
    lat = models.FloatField(null=True)
    lon = models.FloatField(null=True)
    distance_km = models.FloatField(null=True, help_text="Straight line. Not proof of delivery.")
    website = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=20, choices=Status)
    match_of = models.CharField(max_length=60, blank=True)
    audit = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["candidate_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "search_city", "candidate_id"], name="unique_candidate"
            )
        ]

    def __str__(self):
        return f"{self.candidate_id} {self.name}"

    def save(self, *args, **kwargs):
        if self._state.adding and self.campaign_id is None:
            self.campaign, self.search_city = self.run.campaign, self.run.city
        super().save(*args, **kwargs)

    @property
    def source_url(self) -> str:
        kinds = {"n": "node", "w": "way", "r": "relation"}
        ref = self.candidate_id.removeprefix("osm-")
        return f"https://www.openstreetmap.org/{kinds[ref[0]]}/{ref[1:]}"


class ResearchRank(ImmutableModel):
    """One company's place in the estimated research order of a run.

    It rests on reported facts and only orders research and internal previews. The official
    score, the qualification and the buyer's authority are decided elsewhere, from verified
    evidence. City and persona are those in the settings of the run.
    """

    LABEL = "estimated research order, not verified"

    run = models.ForeignKey(CampaignRun, on_delete=models.PROTECT, related_name="research_ranks")
    result = models.OneToOneField(
        ScoreResult, on_delete=models.PROTECT, related_name="research_rank"
    )
    # Django adds these two. Declared for type checkers only.
    run_id: uuid.UUID
    result_id: int
    rank = models.PositiveIntegerField()
    group = models.CharField(max_length=20)
    points = models.DecimalField(max_digits=5, decimal_places=2)
    points_by_part = models.TextField(blank=True)
    tied = models.PositiveIntegerField(help_text="Companies with the same estimate, this included.")
    contact_kind = models.CharField(max_length=40)
    persona_contact = models.BooleanField(help_text="A named contact fits the run's persona.")
    fit = models.TextField(blank=True, help_text="Each question about the place, answered.")
    evidence_quality = models.TextField(blank=True, help_text="How much of the fit is known.")
    reasons = models.TextField(blank=True)
    missing = models.TextField(blank=True)
    why = models.JSONField(default=dict, blank=True, help_text="Facts and gaps with their points.")
    as_of = models.DateField(help_text="Day that decided whether a fact was current.")

    class Meta(ImmutableModel.Meta):
        ordering = ["run", "rank"]
        constraints = [
            models.UniqueConstraint(fields=["run", "rank"], name="unique_research_rank_per_run")
        ]

    def __str__(self):
        return f"Research rank {self.rank} ({self.LABEL})"
