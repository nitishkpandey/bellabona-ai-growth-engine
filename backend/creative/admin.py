from django.contrib import admin
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import PermissionDenied
from django.utils.html import format_html_join

from .models import CreativeRelease, CreativeVersion, PerformanceResult
from .rules import Creative, texts_without_source


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CreativeVersion)
class CreativeVersionAdmin(ReadOnlyAdmin):
    list_display = ("creative_id", "variant_id", "story", "persona", "format", "platform", "review")
    list_filter = ("platform", "format", "persona")
    list_select_related = ("parent", "release__released_by")
    readonly_fields = ("review", "texts_to_check")
    actions = ("release",)

    @admin.display(description="Review")
    def review(self, obj):
        if not hasattr(obj, "release"):
            return "Needs review"
        return f"Released by {obj.release.released_by} on {obj.release.created_at:%Y-%m-%d}"

    @admin.display(description="Texts without a source, to be checked by a person")
    def texts_to_check(self, obj):
        texts = {name: value for name, value in obj.content.items() if name != "words"}
        ad = Creative(creative_id=obj.creative_id, **texts)
        return format_html_join("", "<p>{}</p>", ((text,) for text in texts_without_source(ad)))

    def has_release_permission(self, request):
        user = request.user
        return isinstance(user, PermissionsMixin) and user.has_perm("creative.add_creativerelease")

    @admin.action(
        description="Release: I read every text and every claim is true", permissions=["release"]
    )
    def release(self, request, queryset):
        if not self.has_release_permission(request):
            raise PermissionDenied
        open_ads = queryset.filter(release__isnull=True)
        for version in open_ads:
            CreativeRelease(version=version, released_by=request.user).save()
        self.message_user(request, "The selected ads are released. Nothing was published.")


@admin.register(PerformanceResult)
class PerformanceResultAdmin(ReadOnlyAdmin):
    list_display = ("version", "source", "simulated", "period_start", "impressions", "clicks")
    list_filter = ("simulated", "source")
    list_select_related = ("version",)
