"""A street named after a person is an address. A person's own name still stays out of it.

Everything goes through the real import command and its file format. All records are invented.
"""

import pytest
from django.core.management import CommandError

from crm.models import CampaignRun, Contact, Evidence, Site
from tests.integration.test_research_order import (  # noqa: F401
    employers,
    person,
    private_folder,
    save,
)
from tests.regression.test_research_shortlist import fact, places  # noqa: F401


def stored(site):
    return set(Evidence.objects.filter(site__site_id=site).values_list("field", "value"))


def test_a_mixed_file_with_such_a_street_is_stored_once(employers, save):  # noqa: F811
    first, last = employers(2)
    rows = [
        person(first, name="Erika Fuchs", role="Personalleiterin"),
        fact(first, "address", "Manfred-Fuchs-Platz 2-4"),
        fact(last, "address", "Testweg 2"),
        fact(last, "site_staff", "80"),
    ]
    save(rows)
    assert ("listed_address", "Manfred-Fuchs-Platz 2-4") in stored(first)
    assert stored(last) == {("listed_address", "Testweg 2"), ("site_staff", "80")}
    before = Evidence.objects.count(), Contact.objects.count(), Site.objects.count()
    text, _ = save(rows)
    assert "New evidence records, all unverified: 0" in text
    assert (Evidence.objects.count(), Contact.objects.count(), Site.objects.count()) == before


@pytest.mark.parametrize(
    ("name", "address"),
    [
        ("Manfred Fuchs", "Manfred-Fuchs-Platz"),
        ("Max Muster", "28359 Bremen, Erika-Muster-Str. 5"),
        ("Max Beispiel", "Clara-Beispiel-Straße 12a"),
        ("Max Beispiel", "Clara-Beispiel-Hof 3"),
        ("Max Beispiel", "Clara-Beispiel-Brücke 1"),
        ("Max Beispiel", "An der Clara-Beispiel-Allee 3"),
    ],
)
def test_other_streets_named_after_people(employers, save, name, address):  # noqa: F811
    (only,) = employers(1)
    save([person(only, name=name), fact(only, "address", address)])
    assert ("listed_address", address) in stored(only)


@pytest.mark.parametrize(
    ("name", "field", "value"),
    [
        ("Erika Beispiel", "address", "Erika Beispiel, Testweg 1"),
        ("Erika Beispiel", "address", "Frau Beispiel, Clara-Beispiel-Platz 1"),
        ("Erika Muster-Weg", "address", "Erika Muster-Weg, Testweg 1"),
        ("Eva Beispiel Damm", "address", "Eva Beispiel-Damm, Testweg 1"),
        ("Erika Beispiel", "lunch_gap", "Frau Beispiel vermisst eine Kantine"),
        ("Erika Beispiel", "attendance", "Clara-Beispiel-Platz"),
    ],
)
def test_a_persons_name_is_still_refused(employers, save, name, field, value):  # noqa: F811
    (only,) = employers(1)
    with pytest.raises(CommandError, match=f"the value of '{field}' names a person"):
        save([person(only, name=name), fact(only, field, value)])
    assert not CampaignRun.objects.exists() and not Evidence.objects.exists()
