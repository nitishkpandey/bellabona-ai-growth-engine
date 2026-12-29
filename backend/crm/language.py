"""The language of the interface: English or German, for the CRM and the public calculator.

The code speaks English. The German wording is in crm/german/*.json, from the English text to the
German one, and "{name}" stands for a value: "{number} drafts" also finds "12 drafts". Texts are
only translated when they are shown. What is saved, such as the reasons of a run, stays English,
and company names, quotations, message drafts and ad texts are never translated.

The choice is kept in a cookie. Cookies do not depend on the port, so the dashboard on 8000 and
the calculator on 8001 share it. "?lang=de" in an address makes the same choice.
"""

import json
import re
from collections.abc import Callable
from decimal import Decimal
from functools import lru_cache
from importlib import import_module
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import redirect
from django.utils import translation
from django.utils.functional import lazy
from django.utils.http import escape_leading_slashes

NAME = "lang"  # Of the cookie and in the address.
LANGUAGES = ("en", "de")
WORDS = Path(__file__).parent / "german"
_DAY = re.compile(r"(\d{4})-(\d\d)-(\d\d)")
_LONGEST = 400  # Our own sentences are shorter. Matching longer texts would take long.
_ONE_YEAR = 365 * 24 * 3600


def asked_for(request: HttpRequest) -> str:
    """The language in the address, or "". Anything else there is ignored."""
    asked = request.GET.get(NAME, "")
    return asked if asked in LANGUAGES else ""


def is_german() -> bool:
    return (translation.get_language() or "").startswith("de")


def current() -> str:
    return "de" if is_german() else "en"


class LanguageMiddleware:
    """Shows each answer in the chosen language. It changes nothing but the cookie."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponseBase]):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        site = import_module(settings.ROOT_URLCONF)
        asked, kept = asked_for(request), request.COOKIES.get(NAME)
        language = asked or (kept if kept in LANGUAGES else getattr(site, "FIRST_LANGUAGE", "en"))
        stays = getattr(site, "KEEPS_LANGUAGE_IN_ADDRESS", False)
        with translation.override("de" if language == "de" else settings.LANGUAGE_CODE):
            if NAME in request.GET and request.method == "GET" and not stays:
                response: HttpResponseBase = _without_lang(request)
            else:
                response = self.get_response(request)
        if asked and "public" not in response.get("Cache-Control", ""):
            response.set_cookie(
                NAME, asked, max_age=_ONE_YEAR, samesite="Lax", secure=request.is_secure()
            )
        return response


def _without_lang(request: HttpRequest) -> HttpResponse:
    """The admin takes every name in the address for a filter."""
    left = request.GET.copy()
    del left[NAME]
    query = f"?{left.urlencode()}" if left else ""
    return redirect(escape_leading_slashes(request.path) + query)


@lru_cache
def _words() -> tuple[dict[str, str], list[tuple[re.Pattern, str]]]:
    exact, patterns = {}, []
    for path in sorted(WORDS.glob("*.json")):
        exact |= json.loads(path.read_text(encoding="utf-8"))
    # The most specific sentence first, so that a short one never takes its place.
    for english in sorted(exact, key=lambda text: -len(re.sub(r"\{\w+\}", "", text))):
        if "{" in english:
            parts = re.split(r"\{(\w+)\}", english)
            pattern = "".join(
                f"(?P<{part}>(?:(?!; ).)+?)" if place % 2 else re.escape(part)
                for place, part in enumerate(parts)
            )
            patterns.append((re.compile(pattern, re.S), exact[english]))
    return exact, patterns


@lru_cache(maxsize=4096)
def _german(text: str) -> str | None:
    exact, patterns = _words()
    if found := exact.get(text) or exact.get(text.replace("_", " ")):
        return found
    if day := _DAY.fullmatch(text):
        return ".".join(reversed(day.groups()))
    for pattern, german in patterns if len(text) <= _LONGEST else ():
        if match := pattern.fullmatch(text):
            return german.format(**{k: _value(v) for k, v in match.groupdict().items()})
    if "; " in text:  # Such lists are saved as one text.
        parts = text.split("; ")
        translated = "; ".join(_german(part) or part for part in parts)
        return None if translated == text else translated
    if text.endswith(".") and (found := _german(text[:-1])):  # A full stop after such a list.
        return f"{found}."
    return None


def _value(text: str) -> str:
    """What stands in a gap of a sentence. Several names there are joined by commas."""
    return _german(text) or ", ".join(_german(part) or part for part in text.split(", "))


def t(text: str, **values: object) -> str:
    """This English text in the language of the page. Without German wording it stays as it is."""
    if values:
        wording = _words()[0].get(text, text) if is_german() else text
        return wording.format(**values)
    return (_german(text) or text) if is_german() else text


def word(text: str) -> str:
    """For what a source says: only a single known word such as "unknown" is translated."""
    exact = _words()[0]
    found = exact.get(text) or exact.get(text.replace("_", " "))
    return found if found and is_german() else text


t_lazy = lazy(t, str)  # For names that are set once, before anybody has chosen a language.


def decimal_mark(text: str) -> str:
    """1,234.50 as 1.234,50 on a German page."""
    return text.translate(str.maketrans(",.", ".,")) if is_german() else text


def euros(amount: Decimal | int, places: int = 0) -> str:
    text = decimal_mark(f"{amount:,.{places}f}")
    return f"{text}\u00a0€" if is_german() else f"€{text}"


OUR_APPS = ("crm", "outreach", "inbound", "discovery", "creative")


def translate_model_names() -> None:
    """Names of tables, fields and choices in the admin. Migrations keep the English ones."""
    for app in map(apps.get_app_config, OUR_APPS):
        app.verbose_name = t_lazy(str(app.verbose_name))
        for model in app.get_models():
            meta = model._meta
            meta.verbose_name = t_lazy(str(meta.verbose_name))
            meta.verbose_name_plural = t_lazy(str(meta.verbose_name_plural))
            for field in meta.local_fields:
                field.verbose_name = t_lazy(str(field.verbose_name))
                if field.help_text:
                    field.help_text = t_lazy(str(field.help_text))
                if field.choices:
                    field.choices = [(value, t_lazy(str(name))) for value, name in field.choices]


def translate_admin_names(tables) -> None:
    """Names of columns and actions that are written in the admin classes."""
    for shown in tables:
        for name in dir(type(shown)):
            column = getattr(type(shown), name)
            text = getattr(column, "short_description", None)
            ours = (getattr(column, "__module__", "") or "").split(".")[0] in OUR_APPS
            if ours and isinstance(text, str):
                column.short_description = t_lazy(text)
