"""The staff page for a simulated call. The admin wraps these views with its login."""

import base64
import json
import re
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core.llm.local_model import has_model
from crm.models import Campaign, ScoreResult
from engines.outreach_engine import voice
from engines.outreach_engine.voice import CallProblem
from integrations.voice.speech import MAX_BYTES, SpeechProblem, missing_tools
from planning.navigation import VOICE, section_url

from . import voice_audio
from .models import VoiceCall

SEE_EMPLOYER = ("crm.view_campaignrun", "crm.view_scoreresult", "discovery.view_researchrank")
PAGE = Path(__file__).parent / "copy" / "call_page.json"


def _words(call: VoiceCall) -> dict:
    """Everything the page says, in the language of the call."""
    return json.loads(PAGE.read_text(encoding="utf-8"))[voice.language_of(call)]


def may_talk(user: object) -> bool:
    return isinstance(user, PermissionsMixin) and user.has_perm("outreach.change_voicecall")


def may_see_employer(user: object) -> bool:
    return isinstance(user, PermissionsMixin) and user.has_perms(SEE_EMPLOYER)


def _practised(request: HttpRequest, campaign: Campaign) -> ScoreResult | None:
    """The employer to prepare for, from a run of this campaign. None for a general call."""
    asked = request.POST.get("practises")
    if asked is None:
        return None
    if not may_see_employer(request.user):
        raise PermissionDenied
    if not (asked.isascii() and asked.isdigit()):
        raise Http404
    return get_object_or_404(ScoreResult, pk=asked, run__campaign=campaign)


def _call(request: HttpRequest, pk: int) -> VoiceCall:
    if not may_talk(request.user):
        raise PermissionDenied
    return get_object_or_404(VoiceCall, pk=pk)


def _sound(data: bytes | None) -> str | None:
    return base64.b64encode(data).decode() if data else None


def recording_url(call: VoiceCall) -> str:
    """Where the finished call can be heard. Empty if there is nothing to hear."""
    if not voice_audio.finished_recording(call):
        return ""
    return reverse("admin:outreach_voicecall_recording", args=[call.pk])


def _result(call: VoiceCall) -> dict:
    """What came out and what is next, in the language of the call. Empty while it is open."""
    words, ended = _words(call), bool(call.ended_at)
    return {
        "outcome": words["outcomes"].get(call.outcome, "") if ended else "",
        "next_step": words["next_steps"][call.next_action] if ended else "",
        "summary": voice.spoken_summary(call),
        "recording": recording_url(call),
    }


def _reply(call: VoiceCall, result: voice_audio.SpokenReply) -> JsonResponse:
    call.refresh_from_db()
    return JsonResponse(
        {
            **_result(call),
            "heard": result.heard,
            "text": result.reply.text,
            "turn": result.reply.turn,
            "ended": result.reply.ended,
            "sound": _sound(result.sound),
            "seconds": result.seconds,
        }
    )


@require_POST
def simulate(request: HttpRequest, campaign: int) -> HttpResponse:
    """A new invented company with one open call in the chosen language."""
    if not may_talk(request.user):
        raise PermissionDenied
    voice.withdraw_unanswered()
    try:
        chosen = get_object_or_404(Campaign, pk=campaign)
        language = request.POST.get("language", "de")
        call = voice.create_call(chosen, "Acme Office", language, _practised(request, chosen))
    except ValidationError as error:
        messages.error(request, "; ".join(error.messages))
        return redirect(section_url(VOICE))
    return redirect("admin:outreach_voicecall_talk", pk=call.pk)


@never_cache
@require_GET
def status(request: HttpRequest, pk: int) -> JsonResponse:
    """What a spoken conversation still lacks on this computer."""
    call = _call(request, pk)
    words = _words(call)
    tools = missing_tools(voice.language_of(call))
    missing = [f"{words['speech_tool']} {name}" for name in tools]
    if not has_model(call.settings["ai"]):
        missing.append(f"{words['model']} {call.settings['ai'].get('model', '')}".strip())
    return JsonResponse({"missing": missing})


@never_cache
@require_GET
def page(request: HttpRequest, pk: int) -> HttpResponse:
    call = _call(request, pk)
    voice.withdraw_unanswered()
    call.refresh_from_db()
    # After a reload the consent still stands for a while, so an open call can go on or be ended.
    words = _words(call)
    context = {
        "call": call,
        "language": voice.language_of(call),
        "words": words,
        "consent_stands": voice.consent_stands(call),
        "all_calls": section_url(VOICE),
        "practises": call.practises if may_see_employer(request.user) else None,
        **_result(call),
    }
    return render(request, "outreach/voice_call.html", context)


@never_cache
@require_GET
def recording(request: HttpRequest, pk: int) -> HttpResponse:
    """The finished call as sound, whole or from one place on, so that the player can jump."""
    path = voice_audio.finished_recording(_call(request, pk))
    try:
        sound = path.read_bytes() if path else None
    except FileNotFoundError:  # Deleted at this moment.
        sound = None
    if sound is None:
        raise Http404
    asked = re.fullmatch(r"bytes=([0-9]{1,18})-([0-9]{0,18})", request.headers.get("Range", ""))
    start, last = 0, len(sound) - 1
    if asked:
        start, last = int(asked[1]), min(int(asked[2] or last), last)
    if start >= len(sound):
        headers = {"Content-Range": f"bytes */{len(sound)}"}
        return HttpResponse(status=416, headers=headers)
    if not asked or start > last:
        headers = {"Accept-Ranges": "bytes"}
        return HttpResponse(sound, content_type="audio/wav", headers=headers)
    headers = {"Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{last}/{len(sound)}"}
    part = sound[start : last + 1]
    return HttpResponse(part, status=206, content_type="audio/wav", headers=headers)


@never_cache
@require_POST
def disclosure(request: HttpRequest, pk: int) -> JsonResponse:
    text, sound = voice_audio.disclosure(_call(request, pk))
    return JsonResponse({"text": text, "sound": _sound(sound)})


@never_cache
@require_POST
def consent(request: HttpRequest, pk: int) -> JsonResponse:
    call = _call(request, pk)
    answer = request.POST.get("agreed")
    if answer not in ("yes", "no"):
        return JsonResponse({"error": _words(call)["choose"]}, status=400)
    return _reply(call, voice_audio.start(call, answer == "yes"))


@never_cache
@require_POST
def turn(request: HttpRequest, pk: int, number: int) -> JsonResponse:
    call = _call(request, pk)
    if not voice.consent_stands(call):  # Refused before the recording is even read.
        return JsonResponse({"error": _words(call)["no_consent"]}, status=403)
    if int(request.headers.get("Content-Length") or 0) > MAX_BYTES:
        return JsonResponse({"error": _words(call)["too_long"]}, status=413)
    try:
        return _reply(call, voice_audio.turn(call, number, request.body))
    except CallProblem:
        return JsonResponse({"error": _words(call)["wrong_step"]}, status=409)
    except SpeechProblem as problem:
        return JsonResponse({"error": f"{_words(call)['speech_problem']} {problem}"}, status=503)


@never_cache
@require_POST
def stop(request: HttpRequest, pk: int) -> JsonResponse:
    call = _call(request, pk)
    return _reply(call, voice_audio.stop(call, request.POST.get("delete") == "yes"))
