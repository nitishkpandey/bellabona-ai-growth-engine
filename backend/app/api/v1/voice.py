"""GET /api/v1/voice/: simulated calls and where to start one, as JSON. It only reads.

A call itself runs on its own page, outreach/voice_views.py. "start" names the address that
makes a new call from a POST with "language" (de or en), and is empty for a person who may not
talk. "recording" is the sound of a finished call, for a person who may talk, and null without
one. 401 without a login, 403 without the right to see calls.
"""

from django.http import HttpRequest, JsonResponse
from django.urls import reverse

from crm.language import is_german, t
from crm.models import Campaign
from engines.outreach_engine.voice import language_of, summary_in
from outreach.models import VoiceCall
from outreach.voice_views import may_see_employer, may_talk, recording_url

from .staff import frame, may, staff_reads

NEWEST = 100


@staff_reads("outreach.view_voicecall")
def calls(request: HttpRequest) -> JsonResponse:
    user = request.user
    found = VoiceCall.objects.select_related("site__company", "booking", "practises")
    campaigns = Campaign.objects.all() if may_talk(user) else []
    return JsonResponse(
        {
            **frame(user),
            "total": found.count(),
            "calls": [call_facts(call, user) for call in found[:NEWEST]],
            "start": [
                {
                    "id": campaign.pk,
                    "city": campaign.city,
                    "persona": campaign.persona,
                    "url": reverse("admin:outreach_voicecall_simulate", args=[campaign.pk]),
                }
                for campaign in campaigns
            ],
        }
    )


def call_facts(call: VoiceCall, user) -> dict:
    booking = getattr(call, "booking", None)
    if not may(user, "outreach.view_simulatedbooking"):
        booking = None
    can_open = may_talk(user) and (not call.ended_at or call.may_have_recording)
    employer = call.practises if may_see_employer(user) else None
    return {
        "id": call.pk,
        "practises": employer
        and {
            "name": employer.company_name,
            "url": reverse("dashboard-employer", args=[employer.run_id, employer.pk]),
        },
        "company": call.site.company.name,
        "language": language_of(call),
        "outcome": t(str(VoiceCall.Outcome(call.outcome).label)),
        "next_action": t(str(VoiceCall.NextAction(call.next_action).label)),
        "summary": summary_in(call, "de") if is_german() else call.summary,
        "created_at": call.created_at.isoformat(),
        "booked_for": booking.starts_at.isoformat() if booking else None,
        "recording": (recording_url(call) or None) if can_open else None,
        "links": {
            "talk": reverse("admin:outreach_voicecall_talk", args=[call.pk]) if can_open else None,
        },
    }
