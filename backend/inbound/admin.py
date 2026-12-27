from django.contrib import admin

from .models import FollowUpTask, Lead


@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ("company", "name", "email", "headcount", "creative_id", "created_at")
    readonly_fields = ("submission_key", "created_at")

    def has_add_permission(self, request):
        return False


@admin.register(FollowUpTask)
class FollowUpTaskAdmin(admin.ModelAdmin):
    list_display = ("title", "company", "status", "created_at")
    list_filter = ("status",)
    list_select_related = ("lead",)
    readonly_fields = ("lead", "created_at")

    def has_add_permission(self, request):
        return False

    @admin.display(description="Company")
    def company(self, obj):
        return obj.lead.company
