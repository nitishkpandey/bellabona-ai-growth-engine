"""The staff page for a simulated call. The admin wraps these views with its login."""

import base64

from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import calls, voice_audio
from .calls import CallProblem
from .models import VoiceCall
from .speech import MAX_BYTES, SpeechProblem


def _call(request: HttpRequest, pk: int) -> VoiceCall:
    user = request.user
    if not isinstance(user, PermissionsMixin) or not user.has_perm("outreach.change_voicecall"):
        raise PermissionDenied
    return get_object_or_404(VoiceCall, pk=pk)


def _sound(data: bytes | None) -> str | None:
    return base64.b64encode(data).decode() if data else None


def _reply(result: voice_audio.SpokenReply) -> JsonResponse:
    return JsonResponse(
        {
            "heard": result.heard,
            "text": result.reply.text,
            "turn": result.reply.turn,
            "ended": result.reply.ended,
            "sound": _sound(result.sound),
            "seconds": result.seconds,
        }
    )


@never_cache
@require_GET
def page(request: HttpRequest, pk: int) -> HttpResponse:
    calls.withdraw_unanswered()
    call = _call(request, pk)
    # After a reload the consent still stands, so an open call can go on or be ended.
    return render(request, "outreach/voice_call.html", {"call": call})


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
        return JsonResponse({"error": "Bitte Ja oder Nein wählen."}, status=400)
    return _reply(voice_audio.start(call, answer == "yes"))


@never_cache
@require_POST
def turn(request: HttpRequest, pk: int, number: int) -> JsonResponse:
    call = _call(request, pk)
    if not call.consent_at:  # Refused before the recording is even read.
        return JsonResponse({"error": "Ohne Zustimmung wird nichts angenommen."}, status=403)
    if int(request.headers.get("Content-Length") or 0) > MAX_BYTES:
        return JsonResponse({"error": "Die Aufnahme ist zu lang."}, status=413)
    try:
        return _reply(voice_audio.turn(call, number, request.body))
    except CallProblem:
        return JsonResponse({"error": "Dieser Schritt passt nicht zum Gespräch."}, status=409)
    except SpeechProblem as problem:
        return JsonResponse({"error": f"Sprachproblem: {problem}"}, status=503)


@never_cache
@require_POST
def stop(request: HttpRequest, pk: int) -> JsonResponse:
    delete = request.POST.get("delete") == "yes"
    return _reply(voice_audio.stop(_call(request, pk), delete))
