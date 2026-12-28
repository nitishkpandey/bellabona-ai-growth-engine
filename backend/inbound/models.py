"""Requests from the business case form. Test data, separate from researched companies."""

from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models

from crm.models import ValidatedModel

identifier = RegexValidator(r"\A[A-Za-z0-9_-]+\Z", "Use letters, digits, hyphens or underscores.")


MAX_ID = 64


class Lead(ValidatedModel):
    submission_key = models.CharField(max_length=64, unique=True, validators=[identifier])
    name = models.CharField(max_length=120)
    company = models.CharField(max_length=200)
    email = models.EmailField()
    headcount = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(1_000_000)],
        help_text="As entered by the visitor. Not verified.",
    )
    creative_id = models.CharField(max_length=MAX_ID, blank=True, validators=[identifier])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(ValidatedModel.Meta):
        ordering = ["-created_at"]
        verbose_name = "inbound test lead"

    def __str__(self):
        return f"Inbound test lead {self.pk}"  # No personal data in the admin log.


class FollowUpTask(ValidatedModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        DONE = "done", "Done"

    lead = models.OneToOneField(Lead, on_delete=models.CASCADE, related_name="task")
    title = models.CharField(max_length=200, default="Review the request")
    status = models.CharField(max_length=20, choices=Status, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta(ValidatedModel.Meta):
        ordering = ["-created_at"]
        verbose_name = "internal follow-up task"

    def __str__(self):
        return f"{self.title} ({self.lead})"
