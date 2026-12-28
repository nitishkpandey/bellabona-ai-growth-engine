from django.contrib import admin
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.urls import path, reverse
from django.utils.html import format_html_join

from .experiments.metrics import SettingsProblem, load_settings, recommend
from .experiments.report import REPORTED, SIMULATED
from .experiments.results import load_performance
from .models import CreativeRelease, CreativeVersion, PerformanceResult
from .rules import Creative, texts_without_source
from .studio import find_file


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
    fields = (
        "creative_id",
        "variant_id",
        "review",
        "rendered",
        "brief",
        "texts_to_check",
        "recommendation",
        "parent",
        "experiment",
        "files",
        "created_at",
    )
    readonly_fields = fields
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

    def get_fields(self, request, obj=None):
        """Results need the right to open the results themselves."""
        user, right = request.user, "creative.view_performanceresult"
        may_see = isinstance(user, PermissionsMixin) and user.has_perm(right)
        fields = super().get_fields(request, obj)
        return [name for name in fields if may_see or name != "recommendation"]

    @admin.display(description="Rendered ad")
    def rendered(self, obj):
        def address(name):
            return reverse("admin:creative_creativeversion_file", args=[obj.pk, name])

        found = [name for name in obj.files if find_file(obj, name)]
        videos = [(address(n),) for n in found if n.endswith(".mp4")]
        pictures = [(address(n), obj.content["hook"]) for n in found if not n.endswith(".mp4")]
        return (
            format_html_join("", '<img src="{}" alt="{}" height="480"> ', pictures)
            + format_html_join("", '<video src="{}" height="480" controls muted></video>', videos)
        ) or "The files are no longer in var/creatives. Render the batch again."

    @admin.display(description="Brief")
    def brief(self, obj):
        rows = ((k, v) for k, v in obj.content.items() if k != "words" and v)
        return format_html_join("", "<p>{}: {}</p>", rows)

    @admin.display(description="Results and recommendation for this variant")
    def recommendation(self, obj):
        """Judged with the other ads of the same source, but only this variant's line is shown."""
        lines = []
        for source in sorted(set(obj.results.values_list("source", flat=True))):
            ads, simulated = load_performance(source)
            try:
                rows = recommend(ads, load_settings())
            except SettingsProblem as problem:
                return str(problem)
            row = next(row for row in rows if row["ad"].variant_id == obj.variant_id)
            ad, note = row["ad"], SIMULATED if simulated else REPORTED
            counts = f"{ad.impressions} impressions, {ad.clicks} clicks, {ad.leads} leads"
            title = f"{source}, {ad.creative_id} ({ad.variant_id})"
            lines.append((title, note, counts, row["recommendation"], row["reason"]))
        shown = "<p>{}<br>{}<br>{}<br><strong>{}</strong>. {}</p>"
        return format_html_join("", shown, lines) or "No results yet."

    def get_urls(self):
        view = self.admin_site.admin_view(self.file)
        name = "creative_creativeversion_file"
        return [path("<int:pk>/file/<str:name>", view, name=name), *super().get_urls()]

    def file(self, request, pk, name):
        if not self.has_view_permission(request):
            raise PermissionDenied
        version = self.get_object(request, pk)
        found = find_file(version, name) if version else None
        if not found:
            raise Http404
        return FileResponse(found.open("rb"))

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
