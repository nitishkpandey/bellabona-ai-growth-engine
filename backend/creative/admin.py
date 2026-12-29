from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.urls import path, reverse
from django.utils.html import format_html_join

from crm.admin import ReadOnlyAdmin, TranslatedValues, shown
from crm.language import t
from engines.creative_engine.copywriter import registered_texts_without_source
from engines.creative_engine.export import find_file
from engines.creative_engine.feedback import SettingsProblem
from engines.creative_engine.report import judged

from .models import CreativeVersion, PerformanceResult


@admin.register(CreativeVersion)
class CreativeVersionAdmin(ReadOnlyAdmin):
    """Read only. A person releases one ad at a time, on its own page of the dashboard."""

    list_display = (
        "creative_id",
        "variant_id",
        "story",
        "persona",
        "format_name",
        "platform_name",
        "review",
    )
    list_filter = (("platform", TranslatedValues), ("format", TranslatedValues), "persona")
    format_name = shown("format")
    platform_name = shown("platform")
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
    related = {"recommendation": "creative.view_performanceresult"}

    @admin.display(description="Review")
    def review(self, obj):
        if not hasattr(obj, "release"):
            return t("Needs review")
        return t(
            "Released by {name} on {date}",
            name=obj.release.released_by,
            date=t(f"{obj.release.created_at:%Y-%m-%d}"),
        )

    @admin.display(description="Texts without a source, to be checked by a person")
    def texts_to_check(self, obj):
        texts = registered_texts_without_source(obj.content["words"])
        return format_html_join("", "<p>{}</p>", ((text,) for text in texts))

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
        ) or t("The files are no longer in var/creatives. Render the batch again.")

    @admin.display(description="Brief")
    def brief(self, obj):
        rows = ((t(k), v) for k, v in obj.content.items() if k != "words" and v)
        return format_html_join("", "<p>{}: {}</p>", rows)

    @admin.display(description="Results and recommendation for this variant")
    def recommendation(self, obj):
        """Judged with the other ads of the same source, but only this variant's line is shown."""
        try:
            results = judged(obj)
        except SettingsProblem as problem:
            return str(problem)
        lines = []
        for item in results:
            counts = t("{impressions} impressions, {clicks} clicks, {leads} leads".format(**item))
            title = f"{item['source']}, {obj.creative_id} ({obj.variant_id})"
            lines.append(
                (title, t(item["note"]), counts, t(item["recommendation"]), t(item["reason"]))
            )
        line = "<p>{}<br>{}<br>{}<br><strong>{}</strong>. {}</p>"
        return format_html_join("", line, lines) or t("No results yet.")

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


@admin.register(PerformanceResult)
class PerformanceResultAdmin(ReadOnlyAdmin):
    list_display = ("version", "source", "simulated", "period_start", "impressions", "clicks")
    list_filter = ("simulated", "source")
    list_select_related = ("version",)
