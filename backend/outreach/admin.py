import re
from uuid import UUID

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseRedirect
from django.urls import path, reverse
from django.utils.html import format_html, format_html_join

from crm.admin import TranslatedValues, link, shown
from crm.contacts import names_person
from crm.coverage import main_name, same_place
from crm.examples import without_examples
from crm.language import t, t_lazy, word
from crm.models import Campaign, CampaignRun
from engines.outreach_engine.approval import can_review, review_shown_text
from engines.outreach_engine.personalisation import fact_status, stated_value
from engines.outreach_engine.voice import language_of

from . import voice_views
from .models import Draft, SimulatedBooking, VoiceCall


class DraftForm(forms.ModelForm):
    """Remembers which version was on screen, so a colleague's edit is never overwritten."""

    seen = forms.CharField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = Draft
        fields = Draft.CONTENT

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["seen"].initial = self.instance.updated_at.isoformat()

    def clean(self):
        current = Draft.objects.get(pk=self.instance.pk).updated_at.isoformat()
        if self.cleaned_data.get("seen") != current:
            raise ValidationError(t("This draft was changed in the meantime. Reload the page."))
        text = " ".join(str(self.cleaned_data.get(name, "")) for name in Draft.CONTENT)
        people = self.instance.result.site.company.contacts.values_list("name", flat=True)
        if any(names_person(text, name) for name in people):
            # A saved name would survive the erasure of that person.
            raise ValidationError(
                t("Leave out the contact's name. The greeting on the page adds it by itself.")
            )
        return super().clean()


class RunCityFilter(admin.SimpleListFilter):
    """The city a draft was made for, as saved with its run."""

    title = t_lazy("city of the run")
    parameter_name = "run_city"

    def lookups(self, request, model_admin):
        runs = CampaignRun.objects.filter(results__drafts__isnull=False)
        cities = {main_name(run.settings["city"]): run.settings["city"] for run in runs.distinct()}
        return [(city, city) for city in sorted(cities.values())]

    def queryset(self, request, queryset):
        if not (city := self.value()):
            return None
        runs = CampaignRun.objects.filter(results__drafts__isnull=False).distinct()
        return queryset.filter(
            result__run__in=[run.pk for run in runs if same_place(run.settings["city"], city)]
        )


class UsedInRunFilter(admin.SimpleListFilter):
    """The drafts a run shows, also those it took over from an earlier run.

    Only a link leads here, so the sidebar has no such list to choose from.
    """

    title = t_lazy("saved run")
    parameter_name = "used_in_run"

    def lookups(self, request, model_admin):
        run = self.value()
        return [(run, run)] if run else []

    def queryset(self, request, queryset):
        if not (run := self.value()):
            return None
        try:
            return queryset.filter(used_in__run=UUID(run))
        except ValueError:
            return queryset.none()


@admin.register(Draft)
class DraftAdmin(admin.ModelAdmin):
    """Review one draft at a time. The buttons act on the text shown on the page."""

    list_display = (
        "company",
        "result",
        "city",
        "persona",
        "channel_name",
        "step",
        "status",
        "preview",
        "reviewed_by",
    )
    list_filter = (
        "status",
        RunCityFilter,
        UsedInRunFilter,
        "persona",
        ("channel", TranslatedValues),
        "step",
        "result__run__campaign",
        "result__run",
    )
    search_fields = ("result__company_name", "=result__site_ref")
    list_select_related = ("result__run", "reviewed_by")
    form = DraftForm
    channel_name = shown("channel")
    fields = (
        "seen",
        "preview",
        "subject",
        "body",
        "status",
        "reviewed_by",
        "reviewed_at",
        "persona",
        "buyer",
        "channel_name",
        "step",
        "when",
        "result",
        "run",
        "template_version",
        "sources",
    )
    readonly_fields = tuple(name for name in fields if name not in ("seen", "subject", "body"))

    def get_queryset(self, request):
        """The list leaves old invented examples out, as the dashboard does. Their run has them."""
        found = super().get_queryset(request)
        page = request.resolver_match and request.resolver_match.url_name or ""
        if not page.endswith("_changelist") or any(
            name.startswith(("result__run__id", "used_in_run")) for name in request.GET
        ):
            return found
        return without_examples(found, "result__site_ref")

    def has_add_permission(self, request):
        return False  # Drafts come from the generator, so they always carry their sources.

    @admin.display(description="timing")
    def when(self, obj):
        """The approved copy names its days in German."""
        found = re.fullmatch(r"Tag (\d+)(, nur ohne Antwort)?", obj.timing)
        if not found:
            return obj.timing
        return t(f"Day {found[1]}" + (", only without a reply" if found[2] else ""))

    @admin.display(description="Company", ordering="result__company_name")
    def company(self, obj):
        return obj.result.company_name

    @admin.display(description="City of the run")
    def city(self, obj):
        return obj.result.run.settings["city"]

    @admin.display(description="Use")
    def preview(self, obj):
        if obj.is_internal_preview:
            return t("Internal preview only: this company is not a qualified lead")
        return t("Qualified lead. Sending is still not possible")

    @admin.display(description="Verified buyer for this persona", boolean=True)
    def buyer(self, obj):
        return obj.has_verified_buyer

    @admin.display(description="Frozen run")
    def run(self, obj):
        return obj.result.run

    @admin.display(description="Sources")
    def sources(self, obj):
        return format_html_join(
            "",
            "<p>{}: {} ({})<br>{}</p>",
            (
                (
                    t(f["field"]),
                    word(stated_value(f)) if "source_url" in f else t(f["value"]),
                    t(fact_status(f) if "confidence" in f else "from the brief"),
                    link(f["source_url"]) if "source_url" in f else t(f["source"]),
                )
                for f in obj.provenance
            ),
        )

    def render_change_form(self, request, context, *args, **kwargs):
        context["can_review"] = can_review(request.user)
        return super().render_change_form(request, context, *args, **kwargs)

    def save_model(self, request, obj, form, change):
        deciding = {"_approve", "_reject"} & set(request.POST)
        if deciding and not can_review(request.user):
            raise PermissionDenied
        approve = "_approve" in request.POST
        if deciding and review_shown_text(obj, request.user, approve=approve):
            return
        obj.save()
        if deciding:
            messages.warning(request, "The text was changed, so it was saved and needs review.")

    def response_change(self, request, obj):
        if {"_approve", "_reject"} & set(request.POST):
            messages.info(request, f"{obj}: {Draft.Status(obj.status).label}. Nothing was sent.")
            return HttpResponseRedirect(request.get_full_path())
        return super().response_change(request, obj)


class SimulatedBookingInline(admin.TabularInline):
    model = SimulatedBooking
    readonly_fields = ("starts_at", "time_zone", "created_at")
    can_delete = False
    extra = 0

    def has_add_permission(self, request, obj=None):
        return False  # Only a confirmed call creates a booking.


@admin.register(VoiceCall)
class VoiceCallAdmin(admin.ModelAdmin):
    """The result of simulated calls. Everything here was written by the call itself."""

    list_display = (
        "__str__",
        "company",
        "language",
        "outcome",
        "next_action",
        "created_at",
        "talk",
    )
    change_list_template = "admin/outreach/voicecall/change_list.html"
    list_filter = ("outcome", "next_action")
    list_select_related = ("site__company",)
    inlines = (SimulatedBookingInline,)
    fields = (
        "company",
        "site",
        "language",
        "outcome",
        "next_action",
        "summary",
        "consent_at",
        "ended_at",
        "session_id",
        "settings",
        "talk",
    )
    readonly_fields = fields

    def lookup_allowed(self, lookup: str, value: str, request=None) -> bool:
        """Which employer a call prepares for is not for everybody who may see calls."""
        user = getattr(request, "user", None)
        if lookup.startswith("practises") and not voice_views.may_see_employer(user):
            return False
        return super().lookup_allowed(lookup, value, request)

    def has_add_permission(self, request):
        return False  # The button above the list also creates the invented company.

    def changelist_view(self, request, extra_context=None):
        campaigns = Campaign.objects.all() if voice_views.may_talk(request.user) else []
        return super().changelist_view(request, {**(extra_context or {}), "campaigns": campaigns})

    @admin.display(description="Company", ordering="site__company__name")
    def company(self, obj):
        return obj.site.company.name

    @admin.display(description="Language")
    def language(self, obj):
        return {"de": "Deutsch", "en": "English"}[language_of(obj)]

    @admin.display(description="Simulation")
    def talk(self, obj):
        if obj.ended_at and not obj.may_have_recording:
            return "-"
        url = reverse("admin:outreach_voicecall_talk", args=[obj.pk])
        return format_html('<a href="{}">{}</a>', url, t("Open the call page"))

    def get_urls(self):
        views = [
            ("", voice_views.page, "talk"),
            ("disclosure/", voice_views.disclosure, "disclosure"),
            ("consent/", voice_views.consent, "consent"),
            ("turn/<int:number>/", voice_views.turn, "turn"),
            ("stop/", voice_views.stop, "stop"),
            ("status/", voice_views.status, "status"),
            ("recording/", voice_views.recording, "recording"),
        ]
        return [
            path(
                f"<int:pk>/talk/{route}",
                self.admin_site.admin_view(view),
                name=f"outreach_voicecall_{name}",
            )
            for route, view, name in views
        ] + [
            path(
                "simulate/<int:campaign>/",
                self.admin_site.admin_view(voice_views.simulate),
                name="outreach_voicecall_simulate",
            ),
            *super().get_urls(),
        ]
