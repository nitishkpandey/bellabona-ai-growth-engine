"""Publicly named managers and office or HR contacts. None of this proves buying authority."""

import json
import re
from collections.abc import Iterator
from pathlib import Path

from .german_text import JOB_TITLE_MARK, has

_TITLES_FILE = Path(__file__).parent / "job_titles.json"


_ROLE = r"Geschäftsführ(?:erin|ung|ende[r]?|er)|Vorstandsvorsitzende[r]?|Vorstand|Inhaber(?:in)?"
_ROLE = rf"(?:{_ROLE}|Vertreten durch)"
_TITLE = r"(?:(?:Prof|Dr|Dipl)\.[-\w.]* )*"
_WORD = r"[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?"
_NAME = rf"{_TITLE}{_WORD}(?: [A-Z]\.)?(?: {_WORD}){{1,2}}\b"
_NOT_A_NAME = r"gmbh|\bag\b|\bkg\b|verwaltung|telefon|register|straße|gesellschaft|vertret|handels"
_NOT_A_NAME += r"|umsatz|amtsgericht|sitz|geschäft|vorstand|inhaber|kontakt|haftung|die |den |der "
_NOT_A_NAME += r"|\bunser|\bteam\b|leistung|\büber\b|karriere|datenschutz|startseite"


def executive(text: str) -> tuple[str, str] | None:
    """A publicly named manager from a legal notice. Says nothing about buying authority."""
    for match in re.finditer(rf"({_ROLE})\b[^\S\n]*:?\s*({_NAME})([^\n]*)", text):
        role, name, rest = match.groups()
        if has(r"^\s*(gmbh|ag\b|kg\b)", rest):
            continue
        # A third word may be a surname or the next label, such as a telephone number.
        shorter = name.rsplit(" ", 1)[0]
        for option in (name, shorter):
            if re.fullmatch(_NAME, option) and not has(_NOT_A_NAME, option):
                return option, role
    return None


_LEAD = r"(?:Manager(?:in)?|Lead|Director|Partner(?:in)?|Leiter(?:in)?|Leitung|Officer)"
_ROLES = rf"(?:(?:Senior |Junior |Global )?(?:HR|People|Human Resources|Talent)[^\n]{{0,30}}{_LEAD}"
_ROLES += r"|(?:Head of|Leiter(?:in)?|Leitung|Director) (?:HR|Human Resources|People|Personal)"
_ROLES += r"|Personal(?:leit|referent|sachbearbeit|entwick)\w+|Recruiter(?:in)?|Finanzvorstand"
_ROLES += r"|(?:Office|Workplace|Facility) Manager(?:in)?|Chief Financial Officer)"
_NOT_A_PERSON = r"unser|\bihre?\b|deine|manag|karriere|human|talent|people|personal|recruit|kontakt"
_NOT_A_PERSON += r"|office|jobs?\b|bewerb|\bhr\b|ansprech|standort"
_NOT_A_PERSON += r"|stellen|vakanz|offene|aktuelle|angebote"


_BUYERS = "(?:" + "|".join(json.loads(_TITLES_FILE.read_text(encoding="utf-8"))["buyers"]) + ")"


# "Einkaufsleiter der Beispiel AG" on a page of references works for somebody else.
_ELSEWHERE = r"\bbei\s+[A-ZÄÖÜ]|\b(?:AG|GmbH|SE|KG|OHG|UG|mbH|eG|Inc|Ltd)\b"


def staff_contact(text: str, company: str = "") -> tuple[str, str] | None:
    """The first published office or HR contact."""
    return next(_contacts(text, _ROLES, company), None)


def staff_contacts(text: str, company: str = "") -> list[tuple[str, str]]:
    """Everybody published with a role that a campaign may write to. The caller picks one."""
    return list(_contacts(text, rf"(?:{_ROLES}|{_BUYERS})", company))


def _contacts(text: str, roles: str, company: str) -> Iterator[tuple[str, str]]:
    pattern = rf"^({_NAME})[ ,|–-]*\n?({roles}\b[^\n]{{0,60}})$"
    for match in re.finditer(pattern, text, re.M):
        name, role = match[1], match[2].strip()
        if has(_NOT_A_NAME, name) or has(_NOT_A_PERSON, name) or has(JOB_TITLE_MARK, role):
            continue
        rest = role.replace(company, "") if company else role
        if has(r"assist", role) or re.search(_ELSEWHERE, rest):
            continue
        yield name, role


def is_person(name: str) -> bool:
    """Whether a contact is a person with first and last name, not a team or a department."""
    other = has(_NOT_A_PERSON, name) or has(r"\bteam\b|abteilung|unbekannt|unknown", name)
    return len(re.findall(r"[^\W\d_]{2,}", name)) >= 2 and not other


def bare_role(role: str) -> str:
    """Only the title, without a name, a number or an address printed behind it."""
    match = re.search(_ROLES, role) or re.search(_BUYERS, role)
    return match[0] if match else ""


def redact(text: str) -> str:
    """Evidence may be copied and exported, so contact details and named speakers are cut."""
    text = re.sub(r"\S+@\S+", "[email removed]", text)
    said = r"sagt|sagte|erklärt|betont|says|said|Herr|Frau|Personalleiter(?:in)?|CEO|Finanzvorstand"
    text = re.sub(rf"\b({_ROLE}|{said})\b(,?:? ){_NAME}", r"\1\2[name removed]", text)
    text = re.sub(
        rf"{_NAME}(?=,? (?:{_ROLE}|CEO|HR|Personal|Leiter|Head of))", "[name removed]", text
    )
    text = re.sub(rf"(, so ){_NAME}", r"\1[name removed]", text)
    return re.sub(r"(?<!\d)(?:\+49|0)[\d /()-]{6,}\d", "[phone removed]", text)
