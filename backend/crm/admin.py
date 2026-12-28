from urllib.parse import urlencode

from django.contrib import admin, messages
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.http import HttpResponse
from django.urls import reverse
from django.utils.html import format_html, format_html_join

from engines.lead_engine.export import run_to_csv
from engines.lead_engine.verification import run_campaign

from .coverage import same_place
from .models import (
    Campaign,
    CampaignRun,
    Company,
    Contact,
    DataClass,
    Evidence,
    ScoreResult,
    Site,
)

HTTPS_LINKS = {models.URLField: {"assume_scheme": "https"}}


def link(url):
    if not url:
        return "-"
    return format_html('<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>', url, url)


def _score(request, queryset, data_class):
    for campaign in queryset:
        try:
            run = run_campaign(campaign, data_class)
        except ValidationError as error:
            messages.error(request, f"{campaign}: {'; '.join(error.messages)}")
            continue
        if run.coverage_warning:
            messages.warning(request, run.coverage_warning)
        else:
            messages.success(request, f"Scored {run.results.count()} sites. Run {run.pk}")


def _known_area(campaign) -> tuple[str, str, str] | None:
    """Region, source city and source region of the newest usable research in this city."""
    for found in campaign.discoveries.filter(coverage_warning=""):
        if same_place(found.city, campaign.city):
            return found.region, found.city, found.region
    for run in campaign.runs.filter(coverage_warning="", data_class=DataClass.RESEARCH):
        used = run.settings
        if same_place(used["city"], campaign.city):
            return used["region"], used["source_city"], used["source_region"]
    return None


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    formfield_overrides = HTTPS_LINKS
    list_display = (
        "version",
        "city",
        "persona",
        "min_employees_at_site",
        "max_employees_at_site",
        "mode",
        "updated_at",
    )
    readonly_fields = ("mode", "updated_at")
    actions = ("score_research", "score_synthetic")

    def save_model(self, request, obj, form, change):
        """A new city brings its own region and source, if this campaign has research there."""
        areas = {"region", "source_city", "source_region"} & set(form.changed_data)
        if "city" in form.changed_data and not areas and (known := _known_area(obj)):
            obj.region, obj.source_city, obj.source_region = known
            text = f"Region and research source now follow the research on file for {obj.city}."
            messages.info(request, text)
        super().save_model(request, obj, form, change)

    @admin.action(description="Score research companies", permissions=["change"])
    def score_research(self, request, queryset):
        _score(request, queryset, DataClass.RESEARCH)

    @admin.action(description="Score synthetic test records", permissions=["change"])
    def score_synthetic(self, request, queryset):
        _score(request, queryset, DataClass.SYNTHETIC)


class ContactInline(admin.TabularInline):
    formfield_overrides = HTTPS_LINKS
    model = Contact
    extra = 0


class EvidenceInline(admin.StackedInline):
    formfield_overrides = HTTPS_LINKS
    model = Evidence
    extra = 0


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "industry", "company_staff", "global_staff", "data_class")
    list_filter = ("data_class", "industry")
    search_fields = ("name", "company_id")
    inlines = (ContactInline,)


@admin.register(Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ("site_id", "company", "city", "site_staff", "canteen", "data_class")
    list_filter = ("data_class", "city", "company__industry", "canteen", "agency_listing")
    search_fields = ("site_id", "company__name", "address")
    list_select_related = ("company",)
    inlines = (EvidenceInline,)

    def save_formset(self, request, form, formset, change):
        for row in formset.save(commit=False):
            row.origin = Evidence.Origin.IMPORTED  # A person's row now, so the reader keeps it.
        super().save_formset(request, form, formset, change)


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    formfield_overrides = HTTPS_LINKS
    list_display = ("name", "role", "company", "lunch_authority", "source")
    list_filter = ("company__data_class", "lunch_authority")
    search_fields = ("name", "role", "company__name")
    list_select_related = ("company",)

    @admin.display(description="Source")
    def source(self, obj):
        return link(obj.source_url)


@admin.register(Evidence)
class EvidenceAdmin(admin.ModelAdmin):
    formfield_overrides = HTTPS_LINKS
    list_display = ("site", "field", "value", "scope", "confidence", "source", "checked_on")
    list_filter = ("site__data_class", "field", "scope", "confidence")
    search_fields = ("site__site_id", "site__company__name", "value")
    list_select_related = ("site",)

    def save_model(self, request, obj, form, change):
        obj.origin = Evidence.Origin.IMPORTED  # A person's row now, so the reader keeps it.
        super().save_model(request, obj, form, change)

    @admin.display(description="Source")
    def source(self, obj):
        return link(obj.source_url)


class ReadOnlyAdmin(admin.ModelAdmin):
    """Saved results can be read, never edited."""

    # Fields filled from another table, and the right to open that table.
    related: dict[str, str] = {}

    def get_fields(self, request, obj=None):
        user = request.user
        rights = user.get_all_permissions() if isinstance(user, PermissionsMixin) else set()
        return [
            name
            for name in super().get_fields(request, obj)
            if name not in self.related or self.related[name] in rights
        ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CampaignRun)
class CampaignRunAdmin(ReadOnlyAdmin):
    list_display = (
        "created_at",
        "campaign_version",
        "city",
        "persona",
        "data_class",
        "minimum",
        "sites",
        "coverage_warning",
    )
    list_filter = ("data_class", "campaign_version")
    fields = (
        "contents",
        "city",
        "persona",
        "campaign_version",
        "data_class",
        "coverage_warning",
        "notes",
        "settings",
        "created_at",
    )
    readonly_fields = fields
    related = {"contents": "outreach.view_draft"}
    actions = ("export_csv",)

    def has_export_permission(self, request):
        """The export contains contact names, so seeing runs alone is not enough."""
        return self.has_view_permission(request) and request.user.has_perm("crm.view_contact")

    @admin.display(description="City")
    def city(self, obj):
        return obj.settings["city"]

    @admin.display(description="Persona")
    def persona(self, obj):
        return obj.settings["persona"]

    @admin.display(description="Employers and drafts of this run")
    def contents(self, obj):
        sites = ("crm_scoreresult", "run__id__exact", "sites", obj.results.count())
        # Ranking the same target again keeps a draft with the run that first wrote it.
        written = obj.results.filter(drafts__isnull=False).count()
        links = [
            sites,
            (
                "outreach_draft",
                "result__run__id__exact",
                "drafts first written in this run",
                written,
            ),
        ]
        return format_html_join(
            ", ",
            '<a href="{}?{}={}">{} {}</a>',
            (
                (reverse(f"admin:{page}_changelist"), name, obj.pk, number, kind)
                for page, name, kind, number in links
            ),
        )

    @admin.display(description="Minimum staff")
    def minimum(self, obj):
        return obj.settings["min_employees_at_site"]

    @admin.display(description="Sites")
    def sites(self, obj):
        return obj.results.count()

    @admin.action(description="Export one run as ranked CSV", permissions=["export"])
    def export_csv(self, request, queryset):
        if queryset.count() != 1:
            messages.error(request, "Select exactly one run to export.")
            return None
        run = queryset.get()
        response = HttpResponse(run_to_csv(run), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = (
            f'attachment; filename="{run.data_class}-run-{run.pk}.csv"'
        )
        return response


@admin.register(ScoreResult)
class ScoreResultAdmin(ReadOnlyAdmin):
    list_display = (
        "rank",
        "company_name",
        "site_ref",
        "city",
        "industry",
        "score",
        "eligibility",
        "why",
        "low_priority",
        "qualified",
        "run",
    )
    list_filter = ("eligibility", "industry", "city", "run__data_class", "run")
    search_fields = ("company_name", "site_ref", "address")
    list_select_related = ("run",)
    fields = (
        "run",
        "rank",
        "company_name",
        "site_ref",
        "address",
        "city",
        "industry",
        "site_staff",
        "canteen",
        "eligibility",
        "why",
        "score",
        "score_reasons",
        "evidence_used",
        "low_priority",
        "qualified",
        "target",
        "research_order",
        "people",
        "drafts",
    )
    readonly_fields = fields

    related = {
        "research_order": "discovery.view_researchrank",
        "people": "crm.view_contact",
        "drafts": "outreach.view_draft",
    }

    @admin.display(description="City and persona of this run")
    def target(self, obj):
        return f"{obj.run.settings['city']}, {obj.run.settings['persona']}"

    @admin.display(description="Estimated research order, not verified")
    def research_order(self, obj):
        rank = getattr(obj, "research_rank", None)
        if not rank:
            return "This run has none."
        names = ("rank", "group", "points", "fit", "evidence_quality", "reasons", "missing")
        return format_html_join(
            "", "<p>{}: {}</p>", ((n.replace("_", " "), getattr(rank, n) or "none") for n in names)
        )

    @admin.display(description="Contacts on file today")
    def people(self, obj):
        """From the live company record, because a run never keeps names."""
        page = reverse("admin:crm_company_change", args=[obj.site.company_id])
        people = obj.site.company.contacts
        return format_html('<a href="{}">{} on the company page</a>', page, people.count())

    @admin.display(description="Drafts for this place and persona")
    def drafts(self, obj):
        query = urlencode({"q": obj.site_ref, "persona": obj.run.settings["persona"]})
        page = reverse("admin:outreach_draft_changelist")
        return format_html('<a href="{}?{}">Open the drafts</a>', page, query)

    @admin.display(description="Eligibility reasons")
    def why(self, obj):
        return "; ".join(obj.eligibility_reasons)

    @admin.display(description="Points and reasons")
    def score_reasons(self, obj):
        return format_html_join(
            "",
            "<p>{}: {} of {}. {}</p>",
            ((f["factor"], f["points"], f["max"], f["reason"]) for f in obj.factors),
        )

    @admin.display(description="Evidence used in this run")
    def evidence_used(self, obj):
        return format_html_join(
            "",
            "<p>{} ({}, {}): {}<br>{}</p>",
            (
                (e["field"], e["scope"], e["confidence"], e["value"], link(e["source_url"]))
                for e in obj.evidence
            ),
        )
