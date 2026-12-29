"""The ads for the dashboard, and the release of one. Nothing here publishes an ad.

GET  /api/v1/creatives/               every ad with its picture and state
GET  /api/v1/creatives/<ad>/          its brief, files, texts to vouch for and recommendation
POST /api/v1/creatives/<ad>/release/  user=<the "user" of the page>

A release says that this person read every text and that every claim is true. It cannot be taken
back. Answers: 401 without a login, 403 without the right or the CSRF token, 404 if there is no
such ad, 409 if it is released already, if its files are missing or changed, or if another account
is signed in than the page shows.
"""

from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.urls import reverse

from creative.models import CreativeRelease, CreativeVersion
from engines.creative_engine.copywriter import registered_texts_without_source
from engines.creative_engine.export import find_file
from engines.creative_engine.feedback import SettingsProblem
from engines.creative_engine.report import judged

from .staff import frame, may, staff_reads, staff_writes

SEE_ADS = "creative.view_creativeversion"
RELEASE = "creative.add_creativerelease"


@staff_reads(SEE_ADS)
def creatives(request: HttpRequest) -> JsonResponse:
    ads = CreativeVersion.objects.select_related("release__released_by")
    # The page that serves a file checks it. Here that would mean reading every file each time.
    return JsonResponse(
        {
            **frame(request.user),
            "creatives": [{**_short(ad), "pictures": _pictures(ad, list(ad.files))} for ad in ads],
        }
    )


@staff_reads(SEE_ADS)
def creative_detail(request: HttpRequest, creative: int) -> JsonResponse:
    ad = (
        CreativeVersion.objects.select_related("release__released_by", "parent")
        .filter(pk=creative)
        .first()
    )
    if not ad:
        return _missing()
    found = _shown(ad)
    open_for = may(request.user, RELEASE) and not hasattr(ad, "release")
    problem, results = "", None
    if may(request.user, "creative.view_performanceresult"):
        try:
            results = judged(ad)
        except SettingsProblem as error:
            problem = str(error)
    return JsonResponse(
        {
            **frame(request.user),
            "may_release": open_for and len(found) == len(ad.files),
            "creative": {
                **_short(ad),
                "variant_id": ad.variant_id,
                "pictures": _pictures(ad, found),
                "videos": [_address(ad, name) for name in found if name.endswith(".mp4")],
                "missing_files": len(found) < len(ad.files),
                "brief": _rows(_brief(ad)),
                "experiment": _rows(ad.experiment),
                "texts_to_check": registered_texts_without_source(ad.content["words"]),
                "results": results,
                "results_problem": problem,
                "parent": {"id": ad.parent.pk, "creative_id": ad.parent.creative_id}
                if ad.parent
                else None,
                "record": reverse("admin:creative_creativeversion_change", args=[ad.pk]),
            },
        }
    )


@staff_writes(SEE_ADS, RELEASE)
def release(request: HttpRequest, creative: int) -> JsonResponse:
    with transaction.atomic():
        ad = CreativeVersion.objects.filter(pk=creative).first()
        if not ad:
            return _missing()
        if ad.is_released:
            return JsonResponse({"error": "This ad was released already."}, status=409)
        if len(_shown(ad)) < len(ad.files):
            error = "The files of this ad are missing or changed, so nobody can check it here."
            return JsonResponse({"error": error}, status=409)
        CreativeRelease(version=ad, released_by=request.user).save()
    return JsonResponse({"status": "released"})


def _missing() -> JsonResponse:
    return JsonResponse({"error": "This ad does not exist."}, status=404)


def _shown(ad: CreativeVersion) -> list[str]:
    """The files that are still exactly those that were registered."""
    return [name for name in ad.files if find_file(ad, name)]


def _address(ad: CreativeVersion, name: str) -> str:
    return reverse("admin:creative_creativeversion_file", args=[ad.pk, name])


def _pictures(ad: CreativeVersion, names: list[str]) -> list[str]:
    return [_address(ad, name) for name in names if not name.endswith(".mp4")]


def _brief(ad: CreativeVersion) -> dict:
    """The registered brief, with the parts of the scene and the facts in full words."""
    left_out = ("words", "scene")
    parts = {name: value for name, value in ad.content.items() if name not in left_out}
    return {**parts, **ad.content["scene"], "facts": ad.content["words"]["facts"]}


def _rows(parts: dict) -> list[dict]:
    return [
        {"name": name, "texts": [str(text) for text in (v if isinstance(v, list) else [v])]}
        for name, v in parts.items()
        if v
    ]


def _short(ad: CreativeVersion) -> dict:
    done = getattr(ad, "release", None)
    return {
        "id": ad.pk,
        "creative_id": ad.creative_id,
        "hook": ad.content["hook"],
        "persona": ad.persona,
        "format": ad.format,
        "platform": ad.platform,
        "released": {
            "by": done.released_by.get_username(),
            "at": done.created_at.isoformat(),
        }
        if done
        else None,
    }
