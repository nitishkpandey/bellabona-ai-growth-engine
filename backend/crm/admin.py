from collections.abc import Iterator
from typing import Any
from urllib.parse import urlencode

from django.contrib import admin, messages
from django.contrib.admin.views.main import ChangeList
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html, format_html_join

from engines.lead_engine.export import run_to_csv
from engines.lead_engine.verification import run_campaign
from planning.navigation import overview_url

from .coverage import same_place
from .forms import CampaignForm
from .history import with_counts
from .language import t, t_lazy, word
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


def shown(name: str):
    """A column for a value that is saved as an English word, in the language of the page."""

    @admin.display(description=name, ordering=name)
    def column(self, obj):
        return t(str(getattr(obj, name) or "")) or "-"

    return column


class TranslatedValues(admin.AllValuesFieldListFilter):
    """The filter for such a value."""

    def choices(self, changelist: ChangeList) -> Iterator[Any]:
        for choice in super().choices(changelist):
            yield {**choice, "display": t(str(choice["display"]))}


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
    form = CampaignForm
    formfield_overrides = HTTPS_LINKS
    list_display = ("city", "persona", "min_employees_at_site", "updated_at")
    fieldsets = (
        (None, {"fields": (("city", "persona"),)}),
        (
            t_lazy("Which companies fit"),
            {
                "fields": (
                    ("min_employees_at_site", "max_employees_at_site"),
                    "industries",
                    "signal_types",
                )
            },
        ),
        (
            t_lazy("Offer"),
            {"fields": (("offer_min_cents", "offer_max_cents"), "offer_cta")},
        ),
        (
            t_lazy("Points for the qualification, 100 in total"),
            {
                "classes": ["collapse"],
                "fields": (
                    ("weight_local_size", "weight_lunch_gap", "weight_attendance"),
                    ("weight_signals", "weight_buyer", "weight_delivery"),
                ),
            },
        ),
        (
            t_lazy("Where the research comes from"),
            {
                "classes": ["collapse"],
                "fields": (
                    "region",
                    ("source_city", "source_region"),
                    "candidate_source",
                    "regional_extract",
                ),
            },
        ),
    )
    actions = ("score_research", "score_synthetic")

    def get_fieldsets(self, request, obj=None):
        """A new campaign needs its own region and sources, so they are open there."""
        parts = list(super().get_fieldsets(request, obj))
        name, area = parts[-1]
        return parts if obj else [*parts[:-1], (name, {"fields": area["fields"]})]

    def render_change_form(self, request, context, *args, obj=None, **kwargs):
        title = t("Change city or persona") if obj else t("New campaign")
        context |= {"title": title, "subtitle": None}
        context |= {"show_save_and_add_another": False, "show_save_and_continue": False}
        context |= {"show_delete": False}  # Saved runs belong to it.
        return super().render_change_form(request, context, *args, obj=obj, **kwargs)

    def response_post_save_change(self, request, obj):
        """Back to the overview, where the next step is to rank for the new choice."""
        return redirect(overview_url(obj.pk))

    response_post_save_add = response_post_save_change

    def save_model(self, request, obj, form, change):
        """A new city brings its own region and source, if this campaign has research there."""
        areas = {"region", "source_city", "source_region"} & set(form.changed_data)
        if change and "city" in form.changed_data and not areas and (known := _known_area(obj)):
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
    list_display = ("name", "industry_name", "company_staff", "global_staff", "data_class")
    list_filter = ("data_class", ("industry", TranslatedValues))
    industry_name = shown("industry")
    search_fields = ("name", "company_id")
    inlines = (ContactInline,)


@admin.register(Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ("site_id", "company", "city", "site_staff", "canteen", "data_class")
    list_filter = (
        "data_class",
        "city",
        ("company__industry", TranslatedValues),
        "canteen",
        "agency_listing",
    )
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


def _run_link(page: str, field: str, run, text: str):
    url = f"{reverse(f'admin:{page}_changelist')}?{field}__id__exact={run.pk}"
    return format_html('<a class="runlink" href="{}">{}</a>', url, text)


class ReadOnlyAdmin(admin.ModelAdmin):
    """Saved results can be read, never edited."""

    # Fields filled from another table, and the right to open that table.
    related: dict[str, str] = {}

    def _allowed(self, request, names) -> list:
        user = request.user
        rights = user.get_all_permissions() if isinstance(user, PermissionsMixin) else set()
        return [n for n in names if n not in self.related or self.related[n] in rights]

    def get_fields(self, request, obj=None):
        return self._allowed(request, super().get_fields(request, obj))

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CampaignRun)
class CampaignRunAdmin(ReadOnlyAdmin):
    list_display = (
        "campaign_name",
        "saved",
        "employers",
        "ready",
        "qualified",
        "drafted",
        "approved",
        "records",
        "open_run",
    )
    list_display_links = ("open_run",)
    ordering = ("-created_at",)
    list_filter = ("data_class",)
    fields = (
        "sites",
        "drafts",
        "city",
        "persona",
        "saved",
        "records",
        "coverage_warning",
        "data_class",
        "remarks",
        "settings",
    )
    technical = ("data_class", "remarks", "settings")
    readonly_fields = fields
    related = {
        "sites": "crm.view_scoreresult",
        "drafts": "outreach.view_draft",
        "employers": "crm.view_scoreresult",
        "records": "crm.view_scoreresult",
        "qualified": "crm.view_scoreresult",
        "ready": "discovery.view_researchrank",
        "drafted": "outreach.view_draft",
        "approved": "outreach.view_draft",
    }
    actions = ("export_csv",)

    @admin.display(description="notes")
    def remarks(self, obj):
        return "; ".join(t(note) for note in obj.notes) or "-"

    def get_queryset(self, request):
        return with_counts(super().get_queryset(request))

    def get_list_display(self, request):
        return self._allowed(request, self.list_display)

    def render_change_form(self, request, context, *args, obj=None, **kwargs):
        if obj:
            context |= {"title": t(f"{self.campaign_name(obj)}, saved {self.saved(obj)}")}
            context["subtitle"] = None
        return super().render_change_form(request, context, *args, obj=obj, **kwargs)

    def get_fieldsets(self, request, obj=None):
        names = self.get_fields(request, obj)
        return [
            (None, {"fields": [name for name in names if name not in self.technical]}),
            (
                t("Technical details"),
                {"classes": ["collapse"], "fields": [n for n in names if n in self.technical]},
            ),
        ]

    def has_export_permission(self, request):
        """The export contains contact names, so seeing runs alone is not enough."""
        return self.has_view_permission(request) and request.user.has_perm("crm.view_contact")

    @admin.display(description="City")
    def city(self, obj):
        return obj.settings["city"]

    @admin.display(description="Persona")
    def persona(self, obj):
        return obj.settings["persona"]

    @admin.display(description="Employers of this run")
    def sites(self, obj):
        return _run_link("crm_scoreresult", "run", obj, t(f"{obj.results.count()} sites"))

    @admin.display(description="Drafts of this run")
    def drafts(self, obj):
        # Ranking the same target again keeps a draft with the run that first wrote it.
        written = obj.results.filter(drafts__isnull=False).count()
        text = t(f"{written} drafts first written in this run")
        return _run_link("outreach_draft", "result__run", obj, text)

    @admin.display(description="Campaign")
    def campaign_name(self, obj):
        return f"{obj.settings['city']}, {obj.settings['persona']}"

    @admin.display(description="Saved", ordering="created_at")
    def saved(self, obj):
        return date_format(timezone.localtime(obj.created_at), "j M Y, H:i")

    @admin.display(description="Employers", ordering="employer_count")
    def employers(self, obj):
        return obj.employer_count or t("None on file")

    @admin.display(description="Research-ready", ordering="ready_count")
    def ready(self, obj):
        return obj.ready_count if obj.ranked or not obj.employer_count else t("Not ranked")

    @admin.display(description="Qualified", ordering="qualified_count")
    def qualified(self, obj):
        return obj.qualified_count

    @admin.display(description="Drafted", ordering="draft_count")
    def drafted(self, obj):
        return obj.draft_count

    @admin.display(description="Approved", ordering="approved_count")
    def approved(self, obj):
        return obj.approved_count

    @admin.display(description="Records")
    def records(self, obj):
        if obj.invented or obj.data_class == DataClass.SYNTHETIC:
            return t("Simulated, invented employers")
        return t("Public research" if obj.employer_count else "No data for this city")

    @admin.display(description="Next step")
    def open_run(self, obj):
        which = f"{self.campaign_name(obj)}, {self.saved(obj)}"
        return format_html('{}<span class="visually-hidden">: {}</span>', t("Open run"), which)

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
        "industry_name",
        "verified_score",
        "eligibility_name",
        "why",
        "low_priority",
        "qualified",
        "run",
    )
    list_filter = (
        ("eligibility", TranslatedValues),
        ("industry", TranslatedValues),
        "city",
        "run__data_class",
        "run",
    )
    industry_name = shown("industry")
    eligibility_name = shown("eligibility")
    canteen_name = shown("canteen")
    search_fields = ("company_name", "site_ref", "address")
    list_select_related = ("run",)
    fields = (
        "run",
        "rank",
        "company_name",
        "site_ref",
        "address",
        "city",
        "industry_name",
        "site_staff",
        "canteen_name",
        "eligibility_name",
        "why",
        "verified_score",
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

    @admin.display(description="Verified score", ordering="score")
    def verified_score(self, obj):
        return t(f"{obj.score} of 100, from confirmed facts only")

    @admin.display(description="City and persona of this run")
    def target(self, obj):
        return f"{obj.run.settings['city']}, {obj.run.settings['persona']}"

    @admin.display(description="Estimated research order, not verified")
    def research_order(self, obj):
        rank = getattr(obj, "research_rank", None)
        if not rank:
            return t("This run has none.")
        names = ("rank", "group", "points", "fit", "evidence_quality", "reasons", "missing")
        return format_html_join(
            "", "<p>{}: {}</p>", ((t(n), t(str(getattr(rank, n) or "none"))) for n in names)
        )

    @admin.display(description="Contacts on file today")
    def people(self, obj):
        """From the live company record, because a run never keeps names."""
        page = reverse("admin:crm_company_change", args=[obj.site.company_id])
        people = obj.site.company.contacts
        return format_html('<a href="{}">{}</a>', page, t(f"{people.count()} on the company page"))

    @admin.display(description="Drafts for this place and persona")
    def drafts(self, obj):
        query = urlencode({"q": obj.site_ref, "persona": obj.run.settings["persona"]})
        page = reverse("admin:outreach_draft_changelist")
        return format_html('<a href="{}?{}">{}</a>', page, query, t("Open the drafts"))

    @admin.display(description="Eligibility reasons")
    def why(self, obj):
        return "; ".join(t(reason) for reason in obj.eligibility_reasons)

    @admin.display(description="Points and reasons")
    def score_reasons(self, obj):
        return format_html_join(
            "",
            "<p>{}: {} of {}. {}</p>",
            ((t(f["factor"]), f["points"], f["max"], t(f["reason"])) for f in obj.factors),
        )

    @admin.display(description="Evidence used in this run")
    def evidence_used(self, obj):
        return format_html_join(
            "",
            "<p>{} ({}, {}): {}<br>{}</p>",
            (
                (
                    *(word(e[k]) for k in ("field", "scope", "confidence", "value")),
                    link(e["source_url"]),
                )
                for e in obj.evidence
            ),
        )
