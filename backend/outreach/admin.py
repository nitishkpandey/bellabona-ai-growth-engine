from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseRedirect
from django.urls import path, reverse
from django.utils.html import format_html, format_html_join

from crm.admin import link
from crm.coverage import main_name, same_place
from crm.models import Campaign, CampaignRun
from engines.outreach_engine.approval import can_review, review_shown_text
from engines.outreach_engine.personalisation import fact_status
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
            raise ValidationError("This draft was changed in the meantime. Reload the page.")
        return super().clean()


class RunCityFilter(admin.SimpleListFilter):
    """The city a draft was made for, as saved with its run."""

    title = "city of the run"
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


@admin.register(Draft)
class DraftAdmin(admin.ModelAdmin):
    """Review one draft at a time. The buttons act on the text shown on the page."""

    list_display = (
        "company",
        "result",
        "city",
        "persona",
        "channel",
        "step",
        "status",
        "preview",
        "reviewed_by",
    )
    list_filter = (
        "status",
        RunCityFilter,
        "persona",
        "channel",
        "step",
        "result__run__campaign",
        "result__run",
    )
    search_fields = ("result__company_name", "=result__site_ref")
    list_select_related = ("result__run", "reviewed_by")
    form = DraftForm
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
        "channel",
        "step",
        "timing",
        "result",
        "run",
        "template_version",
        "sources",
    )
    readonly_fields = tuple(name for name in fields if name not in ("seen", "subject", "body"))

    def has_add_permission(self, request):
        return False  # Drafts come from the generator, so they always carry their sources.

    @admin.display(description="Company", ordering="result__company_name")
    def company(self, obj):
        return obj.result.company_name

    @admin.display(description="City of the run")
    def city(self, obj):
        return obj.result.run.settings["city"]

    @admin.display(description="Use")
    def preview(self, obj):
        if obj.is_internal_preview:
            return "Internal preview only: this company is not a qualified lead"
        return "Qualified lead. Sending is still not possible"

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
                    f["field"],
                    f["value"],
                    fact_status(f) if "confidence" in f else "from the brief",
                    link(f["source_url"]) if "source_url" in f else f["source"],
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
            messages.info(request, f"{obj}: {obj.get_status_display()}. Nothing was sent.")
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
        return format_html('<a href="{}">Open the call page</a>', url)

    def get_urls(self):
        views = [
            ("", voice_views.page, "talk"),
            ("disclosure/", voice_views.disclosure, "disclosure"),
            ("consent/", voice_views.consent, "consent"),
            ("turn/<int:number>/", voice_views.turn, "turn"),
            ("stop/", voice_views.stop, "stop"),
            ("status/", voice_views.status, "status"),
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
