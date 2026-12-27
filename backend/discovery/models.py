"""Discovered places, kept apart from the CRM until a sample is chosen for research."""

from django.db import models

from crm.models import Campaign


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

    candidate_id = models.SlugField(max_length=60, unique=True)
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

    def __str__(self):
        return f"{self.candidate_id} {self.name}"

    @property
    def source_url(self) -> str:
        kinds = {"n": "node", "w": "way", "r": "relation"}
        ref = self.candidate_id.removeprefix("osm-")
        return f"https://www.openstreetmap.org/{kinds[ref[0]]}/{ref[1:]}"
