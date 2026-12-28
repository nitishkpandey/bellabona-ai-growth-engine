from datetime import timedelta

from django.contrib import admin
from django.utils import timezone

from engines.inbound_engine.lead_capture import current_leads, keep_days, remove_expired

from .models import FollowUpTask, Lead


class OnlyCurrentAdmin(admin.ModelAdmin):
    """Requests past their promised date are deleted when a list opens, and never shown."""

    def changelist_view(self, request, extra_context=None):
        remove_expired(keep_days())
        return super().changelist_view(request, extra_context)

    def has_add_permission(self, request):
        return False


@admin.register(Lead)
class LeadAdmin(OnlyCurrentAdmin):
    list_display = (
        "company",
        "name",
        "email",
        "headcount",
        "creative_id",
        "created_at",
        "delete_on",
    )
    readonly_fields = ("submission_key", "created_at", "delete_on")

    def get_queryset(self, request):
        return super().get_queryset(request).filter(pk__in=current_leads())

    @admin.display(description="Delete on")
    def delete_on(self, obj):
        return timezone.localdate(obj.created_at) + timedelta(days=keep_days())


@admin.register(FollowUpTask)
class FollowUpTaskAdmin(OnlyCurrentAdmin):
    list_display = ("title", "company", "status", "created_at")
    list_filter = ("status",)
    list_select_related = ("lead",)
    readonly_fields = ("lead", "created_at")

    def get_queryset(self, request):
        return super().get_queryset(request).filter(lead__in=current_leads())

    @admin.display(description="Company")
    def company(self, obj):
        return obj.lead.company
