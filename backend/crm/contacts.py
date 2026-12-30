"""Save public contacts, and remember erasures without keeping the name."""

import datetime as dt
import hashlib
import re
import unicodedata

from django.db.models.signals import post_delete, pre_save
from django.utils import timezone

from .models import Company, Contact, ErasedContact

_SUBJECT = r"(?:ing|med|dent|vet|rer|nat|phil|jur|iur|pol|oec|hc|h|c|habil|techn?)"
# Degrees as they are printed. Without their dots some of them are also first names.
_DEGREES = re.compile(
    r"\bdipl\.?\s*-\s*[^\W\d_]+\.?(?:\s*-\s*[^\W\d_]+\.)*(?:\s*\((?:fh|ba|dh|univ|tu)\.?\))?"
    rf"|\b[mb]\.\s?(?:sc|a|eng|ed)\b\.?|\bll\.\s?[mb]\b\.?|\bph\.\s?d\b\.?|\bmag\.|\b{_SUBJECT}\."
    r"|(?-i:\b(?:MA|BA|LLM|LLB|PhD)\b)",
    re.I,
)
_TITLES = re.compile(rf"\b(?:herrn?|frau|(?:dr|dipl|prof\w*)(?: {_SUBJECT}\b)*|mba|msc|bsc|ing)\b")
_TITLES_BEFORE = re.compile(  # Used until the evening of 28 December 2026.
    r"\b(?:herrn?|frau|prof\w*|dr|dipl|ing|med|rer|nat|phil|jur|pol|oec|hc|mba|msc|bsc|ma|ba)\b"
)
_BEHIND_A_ROLE = re.compile(
    r"[\s,;:|/(–-]*(?:\b(?:tel|telefon|mobil|handy|fon|phone|durchwahl|e-?mail)\b|\S+@|\+\d"
    r"|\(?0\d[\d /()-]{4}).*$",
    re.I | re.S,
)


def plain_words(text: str) -> str:
    """Lower case words with ae, oe, ue and ss, so that both spellings of a name are alike."""
    text = unicodedata.normalize("NFKC", text).casefold()
    for letter, pair in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(letter, pair)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", text))


def person_key(name: str) -> str:
    """The one rule for who is the same person: no titles, no initials, in any order."""
    plain = plain_words(_DEGREES.sub(" ", unicodedata.normalize("NFKC", name)))
    return _last_and_first(_TITLES.sub(" ", plain)) or plain_words(name)


_ADDRESS = (
    r"(?:herrn?|frau|mrs?|ms|miss|dr|doktor|prof|professor|hallo|hello|hi|dear|liebe[rs]?"
    r"|guten (?:tag|morgen|abend)|good (?:morning|afternoon|evening)|geehrte[rs]?)"
)


def names_person(text: str, name: str) -> bool:
    """Whether a text names this person: in full, or a part of the name behind "Frau" or "Hallo".

    A surname alone is not enough: it is often a word such as "Koch" or the company itself.
    """
    if name in text:
        return True
    said, words = plain_words(text), person_key(name).split()
    part = f"(?:{'|'.join(words)})"  # Only letters and digits, see plain_words.
    in_full = rf"\b{part}(?: {part}){{{max(len(words) - 1, 1)}}}\b"
    return bool(re.search(rf"{in_full}|\b{_ADDRESS} {part}\b", said))


def _last_and_first(words: str) -> str:
    return " ".join(sorted(word for word in words.split() if len(word) > 1))


def plain_role(role: str) -> str:
    """A job title without the telephone number or address printed behind it."""
    return _BEHIND_A_ROLE.sub("", role).strip()


def _fingerprint(company: Company, plain: str) -> str:
    """Slow and one-way. It needs no secret, whose loss would undo every erasure."""
    salt = f"{company.data_class}:{company.company_id}".encode()
    return hashlib.scrypt(plain.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


def _key(company: Company, name: str) -> str:
    return _fingerprint(company, person_key(name))


def _key_before(company: Company, name: str) -> str:
    plain = plain_words(name)
    return _fingerprint(company, _last_and_first(_TITLES_BEFORE.sub(" ", plain)) or plain)


def _old_key(company: Company, name: str) -> str:
    """How names were remembered before 28 December 2026: exactly as they were written."""
    plain = " ".join(unicodedata.normalize("NFKC", name).casefold().split())
    return _fingerprint(company, plain)


def is_erased(company: Company, name: str) -> bool:
    keys = {rule(company, name) for rule in (_key, _key_before, _old_key)}
    return ErasedContact.objects.filter(key__in=keys).exists()


def add_contact(
    company: Company, name: str, role: str, url: str, checked_on: dt.date
) -> Contact | None:
    """The contact, or None if a person erased or corrected this name at the company before."""
    if is_erased(company, name):
        return None
    role = plain_role(role) or "unknown"
    for known in company.contacts.filter(role=role):
        if person_key(known.name) == person_key(name):
            return known  # The same person in another spelling.
    return Contact.objects.get_or_create(
        company=company,
        name=name,
        role=role,
        defaults={"source_url": url, "checked_on": checked_on},
    )[0]


def remember_erasure(sender, instance, **kwargs):
    _erased_now(_key(instance.company, instance.name))


def _erased_now(key: str) -> None:
    """The last time counts: whoever was added again and erased again is gone since then."""
    ErasedContact.objects.update_or_create(key=key, defaults={"erased_at": timezone.now()})


def remember_correction(sender, instance, **kwargs):
    """The old spelling must not come back from a website beside the corrected one."""
    old = Contact.objects.filter(pk=instance.pk).select_related("company").first()
    if old and (key := _key(old.company, old.name)) != _key(instance.company, instance.name):
        _erased_now(key)


def connect() -> None:
    pre_save.connect(remember_correction, sender=Contact)
    post_delete.connect(remember_erasure, sender=Contact)
