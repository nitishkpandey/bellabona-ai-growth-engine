"""Location precedence and isolation across postings."""

from datetime import date

import pytest

from engines.lead_engine.signals import signals


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("HR Manager (m/w/d) Nürnberg\nArbeitsort: Lauf an der Pegnitz", ["unspecified"]),
        ("HR Manager (m/w/d) Nürnberg\nArbeitsort: Großraum Nürnberg", ["unspecified"]),
        ("Office Manager (m/w/d)\nProfil\nErfahrung\nArbeitsort: Nürnberg", ["city"]),
        ("HR Manager (m/w/d)\nDetails\nMehr\nStandort: Nürnberg\nKontakt\nBerlin", ["city"]),
        ("Recruiter (m/w/d)\nKontakt\nArbeitsort: Nürnberg", ["unspecified"]),
        ("Recruiter (m/w/d)\nEinsatzort: Nürnberg\nBewerbungsschluss: 2020-05-01", []),
        (
            "HR Manager (m/w/d)\nAufgaben\nProfil\nArbeitsort: Nürnberg\n"
            "Office Manager (m/w/d)\nStandort: Dresden",
            ["city", "unspecified"],
        ),
        ("HR Manager (m/w/d)\nBewerbungsfrist: 31. Juli 2024\nStandort: Nürnberg", []),
    ],
)
def test_workplace_precedence(text, expected):
    found = signals(text, "Nürnberg", "career", date(2026, 12, 27))
    assert [item.scope for item in found] == expected
