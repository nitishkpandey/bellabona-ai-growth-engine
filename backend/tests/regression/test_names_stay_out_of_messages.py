"""A name saved in a message would survive the erasure of that person. A surname is a name too."""

import pytest

from crm.contacts import names_person


@pytest.mark.parametrize(
    "text",
    [
        "Guten Tag Erika Müller, wie essen Sie?",
        "Guten Tag Frau Müller, wie essen Sie?",
        "Hallo Frau Dr. Mueller,",
        "Sehr geehrte Frau MÜLLER,",
        "Hallo Erika, wie essen Sie?",
        "Liebe Erika,",
        "Dear Ms Müller, how is lunch organised?",
        "Müller, Erika bitte weiterleiten",
    ],
)
def test_a_person_is_recognised(text):
    assert names_person(text, "Dr. Erika Müller")


@pytest.mark.parametrize(
    "text, name",
    [
        ("Guten Tag, wie essen Sie bei Müller Maschinenbau?", "Erika Müller"),
        ("Guten Tag, ein Koch bereitet alles frisch zu.", "Peter Koch"),
        ("Hallo, der lange Tag beginnt mit Essen.", "Anna Lange"),
        ("Guten Tag, wie essen Sie?", "Dr. Erika Müller"),
        ("Für Frau und Mann ist etwas dabei.", "Max Mann"),
    ],
)
def test_companies_and_ordinary_words_are_no_person(text, name):
    assert not names_person(text, name)
