from django.contrib import admin

from .models import CreativeVersion, PerformanceResult


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CreativeVersion)
class CreativeVersionAdmin(ReadOnlyAdmin):
    list_display = ("creative_id", "variant_id", "story", "persona", "format", "platform", "parent")
    list_filter = ("platform", "format", "persona")
    list_select_related = ("parent",)


@admin.register(PerformanceResult)
class PerformanceResultAdmin(ReadOnlyAdmin):
    list_display = ("version", "source", "simulated", "period_start", "impressions", "clicks")
    list_filter = ("simulated", "source")
    list_select_related = ("version",)
