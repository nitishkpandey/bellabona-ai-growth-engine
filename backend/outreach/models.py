"""Message drafts for human review. Nothing here can send, and approval does not change that."""

from django.conf import settings
from django.db import models
from django.utils import timezone

from crm.models import ScoreResult, ValidatedModel
from crm.services import is_verified_buyer


def _normalise(text: str) -> str:
    return text.replace("\r\n", "\n")  # Browsers submit text areas with Windows line endings.


class Draft(ValidatedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Needs review"
        APPROVED = "approved", "Approved (not sent)"
        REJECTED = "rejected", "Rejected"

    CONTENT = ("subject", "body")

    # Same facts, persona, step and template always give the same key, so reruns find the draft.
    input_key = models.CharField(max_length=64, unique=True, editable=False)
    result = models.ForeignKey(ScoreResult, on_delete=models.PROTECT, related_name="drafts")
    persona = models.CharField(max_length=120)
    channel = models.CharField(max_length=20)
    step = models.PositiveSmallIntegerField()
    template_version = models.CharField(max_length=40)
    provenance = models.JSONField(help_text="Where each stated fact comes from.")
    subject = models.CharField(max_length=200)
    body = models.TextField()
    status = models.CharField(max_length=20, choices=Status, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("review_draft", "Can approve or reject drafts")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    status="pending", reviewed_by__isnull=True, reviewed_at__isnull=True
                )
                | models.Q(
                    status__in=["approved", "rejected"],
                    reviewed_by__isnull=False,
                    reviewed_at__isnull=False,
                ),
                name="draft_review_is_attributed",
            )
        ]

    def __str__(self):
        return f"{self.result.site_ref}, {self.persona}, {self.channel} step {self.step}"

    @property
    def is_internal_preview(self) -> bool:
        return not self.result.qualified

    @property
    def has_verified_buyer(self) -> bool:
        contacts = self.result.site.company.contacts.all()
        return any(is_verified_buyer(c, self.persona) for c in contacts)

    def save(self, *args, **kwargs):
        """Any change to the text withdraws the approval, whatever status came with it."""
        for name in self.CONTENT:
            setattr(self, name, _normalise(getattr(self, name)))
        stored = type(self).objects.filter(pk=self.pk).values(*self.CONTENT).first()
        if stored and any(stored[name] != getattr(self, name) for name in self.CONTENT):
            self.status, self.reviewed_by, self.reviewed_at = self.Status.PENDING, None, None
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {
                    *kwargs["update_fields"],
                    *("status", "reviewed_by", "reviewed_at"),
                }
        super().save(*args, **kwargs)

    def review(self, user, *, approve: bool) -> None:
        self.status = self.Status.APPROVED if approve else self.Status.REJECTED
        self.reviewed_by, self.reviewed_at = user, timezone.now()
        self.save()
