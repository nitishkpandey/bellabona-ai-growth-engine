"""Each employer gets its own facts in the messages, each with its source, and no invented one."""

import re

import pytest

from crm.models import Company, Contact, ErasedContact, Evidence
from discovery.models import ResearchRank
from engines.lead_engine.verification import run_campaign
from engines.outreach_engine import sequences
from engines.outreach_engine.personalisation import load_copy, stated_value
from outreach.models import Draft
from tests.integration.test_saved_order import (  # noqa: F401
    employers,
    fact,
    one_day,
    one_page_for_two,
    places,
    private_folder,
    rerank,
    researched,
    save,
)


def messages(run, site) -> dict[tuple[str, int], Draft]:
    found = Draft.objects.filter(used_in__run=run, used_in__site__site_id=site).distinct()
    return {(d.channel, d.step): d for d in found}


def staff_of(site) -> str:
    return Evidence.objects.get(site__site_id=site, field="site_staff").value


@pytest.fixture
def site(employers, save):  # noqa: F811
    (one,) = employers(1)
    save(researched(one, role="Personalleiterin"))
    return one


def test_the_first_messages_name_the_staff_at_this_office_with_its_source(site):
    drafts = messages(rerank(persona="HR"), site)
    staff = staff_of(site)
    for key in (("email", 1), ("linkedin", 1)):
        assert f"rund {staff} Menschen beschäftigt" in drafts[key].body
        assert "nach öffentlichen Angaben" in drafts[key].body
        fields = [f["field"] for f in drafts[key].provenance if "source_url" in f]
        assert fields == ["listed_address", "site_staff"]


def test_the_second_email_calculates_with_the_staff_and_calls_it_an_example(site):
    draft = messages(rerank(persona="HR"), site)["email", 2]
    meals = round(int(staff_of(site)) / 4)
    assert "Rechenbeispiel" in draft.body and f"etwa {meals} Essen" in draft.body
    assert "site_staff" in [f["field"] for f in draft.provenance]


def test_a_message_lists_only_the_facts_it_states(site):
    drafts = messages(rerank(persona="HR"), site)
    for key in (("linkedin", 2), ("linkedin", 3)):
        assert not re.search(rf"\b{staff_of(site)}\b", drafts[key].body)
        assert "site_staff" not in [f["field"] for f in drafts[key].provenance]


def test_a_known_canteen_changes_the_question_and_is_not_placed_at_this_office(
    employers,  # noqa: F811
    save,  # noqa: F811
):
    (one,) = employers(1)
    canteen = fact(one, "canteen", "yes", scope="company")
    save([*researched(one, role="Personalleiterin"), canteen])
    draft = messages(rerank(persona="HR"), one)["email", 1]
    assert "Betriebsrestaurant" in draft.body
    assert "auch die Teams an diesem Standort nutzen" in draft.body
    assert draft.body.count("?") == 1
    assert "canteen" in [f["field"] for f in draft.provenance]


def test_the_draft_page_does_not_place_that_canteen_at_this_office(
    employers,  # noqa: F811
    save,  # noqa: F811
    admin_client,
):
    (one,) = employers(1)
    canteen = fact(one, "canteen", "yes", scope="company")
    save([*researched(one, role="Personalleiterin"), canteen])
    draft = messages(rerank(persona="HR"), one)["email", 1]
    sources = admin_client.get(f"/api/v1/outreach/{draft.pk}/").json()["draft"]["sources"]
    (shown,) = [s["value"] for s in sources if s["field"] == "canteen"]
    assert shown == "the company or its group has a canteen, but not known whether here"


def test_two_different_numbers_from_one_source_are_not_stated(site):
    known = Evidence.objects.get(site__site_id=site, field="site_staff")
    known.pk, known.value = None, str(int(known.value) + 7)
    known.save()
    drafts = messages(rerank(persona="HR"), site)
    assert "beschäftigt" not in drafts["email", 1].body
    assert "Rechenbeispiel" not in drafts["email", 2].body


def test_ranking_again_makes_no_second_draft(site):
    """The source of the staff number must not become the source of the address."""
    of_the_office = Evidence.objects.filter(site__site_id=site)
    of_the_office.filter(field="site_staff").update(source_url="https://example.com/directory")
    address = of_the_office.get(field="listed_address")
    of_the_office.filter(pk=address.pk).update(value=f"{address.value}, 90402 Nürnberg")
    rerank(persona="HR")
    before = set(Draft.objects.values_list("pk", flat=True))
    assert before
    # The directory gives the address as well now, in exactly our words.
    address.pk, address.source_url = None, "https://example.com/directory"
    address.save()
    rerank(persona="HR")
    assert set(Draft.objects.values_list("pk", flat=True)) == before


def test_no_message_holds_the_name_of_a_contact(site):
    rerank(persona="HR")
    names = Contact.objects.values_list("name", flat=True)
    assert names and not any(n in d.subject + d.body for n in names for d in Draft.objects.all())


def test_the_draft_page_says_for_whom_it_is_until_that_person_is_erased(site, admin_client):
    draft = messages(rerank(persona="HR"), site)["email", 1]
    person = Contact.objects.get()
    url = f"/api/v1/outreach/{draft.pk}/"
    assert admin_client.get(url).json()["draft"]["recipient"] == f"{person.name}, {person.role}"
    person.delete()
    assert ErasedContact.objects.exists()
    assert admin_client.get(url).json()["draft"]["recipient"] is None


def test_who_may_not_see_contacts_gets_no_name(site, client, django_user_model):
    from django.contrib.auth.models import Permission

    draft = messages(rerank(persona="HR"), site)["email", 1]
    reader = django_user_model.objects.create_user("reader", is_staff=True)
    reader.user_permissions.set(Permission.objects.filter(codename="view_draft"))
    client.force_login(reader)
    answer = client.get(f"/api/v1/outreach/{draft.pk}/").json()
    assert answer["draft"]["recipient"] is None
    assert Contact.objects.get().name not in str(answer)


def test_drafts_with_the_wording_before_can_still_be_read_in_english(site):
    """They belong to earlier runs. Their text is that of the first version of the copy."""
    drafts = messages(rerank(persona="HR"), site)
    old = load_copy(sequences.COPY.with_name("sequence_de_1.json"))
    draft = drafts["email", 1]
    address = draft.provenance[0]
    text = sequences._fill(old, old["channels"]["email"][0], draft.result, "HR", [address])
    Draft.objects.filter(pk=draft.pk).update(
        **text, template_version=old["version"], provenance=[address]
    )
    draft.refresh_from_db()
    english = sequences.in_english(draft)
    assert english and "we came across the published address" in english["body"]


def test_numbers_of_two_sources_that_differ_are_not_stated(site):
    """The order shows "80-180" for them. Naming one of the two would hide the other."""
    known = Evidence.objects.get(site__site_id=site, field="site_staff")
    known.pk, known.value, known.source_url = None, "180", "https://example.com/zz"
    known.save()
    run = rerank(persona="HR")
    counted = ResearchRank.objects.get(run=run).why["facts"]
    assert "80-180" in [f["values"].get("number") for f in counted]
    drafts = messages(run, site)
    assert "beschäftigt" not in drafts["email", 1].body and "Testweg" in drafts["email", 1].body
    assert "Rechenbeispiel" not in drafts["email", 2].body


def test_a_second_page_with_the_same_number_makes_no_second_draft(site):
    rerank(persona="HR")
    before = set(Draft.objects.values_list("pk", flat=True))
    known = Evidence.objects.get(site__site_id=site, field="site_staff")
    known.pk, known.source_url = None, "https://a.example.com/first"
    known.save()
    rerank(persona="HR")
    assert set(Draft.objects.values_list("pk", flat=True)) == before


def test_the_recipient_is_that_of_the_newest_run_the_draft_is_used_in(site, admin_client):
    """An erasure hides the names of earlier runs. After ranking again they are known again."""
    draft = messages(rerank(persona="HR"), site)["email", 1]
    person = Contact.objects.get()
    ErasedContact.objects.create(key="somebody else")
    url = f"/api/v1/outreach/{draft.pk}/"
    assert admin_client.get(url).json()["draft"]["recipient"] is None
    rerank(persona="HR")
    shown = admin_client.get(url).json()["draft"]
    assert (shown["recipient"], shown["to_role"]) == (f"{person.name}, {person.role}", False)


def test_a_canteen_corrected_to_the_whole_company_needs_a_new_review(employers, save):  # noqa: F811
    (one,) = employers(1)
    save([*researched(one, role="Personalleiterin"), fact(one, "canteen", "yes", scope="site")])
    first = messages(rerank(persona="HR"), one)["email", 1]
    Evidence.objects.filter(field="canteen").update(scope="group")
    second = messages(rerank(persona="HR"), one)["email", 1]
    assert second.pk != first.pk and second.body == first.body
    assert "the company or its group has a canteen, but not known whether here" in fact_text(second)


def fact_text(draft) -> str:
    return " | ".join(stated_value(f) for f in draft.provenance)


def test_a_message_about_a_canteen_can_be_read_in_english(employers, save):  # noqa: F811
    (one,) = employers(1)
    save([*researched(one, role="Personalleiterin"), fact(one, "canteen", "yes", scope="group")])
    for draft in messages(rerank(persona="HR"), one).values():
        english = sequences.in_english(draft)
        assert english and "{" not in english["subject"] + english["body"]
        if draft.step == 1:
            assert "staff restaurant" in english["body"] and english["body"].count("?") == 1


def test_a_large_number_is_written_as_the_language_does():
    assert sequences._number(1200, {"locale": "de-DE"}) == "1.200"
    assert sequences._number(1200, {"locale": "en-GB"}) == "1,200"


def test_whoever_is_erased_twice_is_not_replaced_by_a_colleague(site, admin_client):
    """The second erasure came after the run. Somebody else has the same role there."""
    person = Contact.objects.get()
    again = dict(Contact.objects.values().get(), id=None)
    person.delete()
    ErasedContact.objects.update(erased_at="2026-12-01T00:00:00Z")
    added = Contact.objects.create(**again)
    Contact.objects.create(**again | {"name": "Kim Beispiel"})
    draft = messages(rerank(persona="HR"), site)["email", 1]
    added.delete()
    shown = admin_client.get(f"/api/v1/outreach/{draft.pk}/").json()["draft"]
    assert shown["recipient"] is None


def test_the_last_email_speaks_of_the_size_of_this_office(site):
    draft = messages(rerank(persona="HR"), site)["email", 3]
    assert f"alle rund {staff_of(site)} Personen" in draft.body
    assert "site_staff" in [f["field"] for f in draft.provenance]


def test_the_tip_fits_the_industry_and_claims_nothing_about_the_employer(employers, save):  # noqa: F811
    (one,) = employers(1)
    save(researched(one, role="Personalleiterin"))
    texts = {}
    for industry in ("industrial", "technology", "other"):
        Company.objects.update(industry=industry)
        texts[industry] = messages(rerank(persona="HR"), one)["linkedin", 2].body
    assert "Falls es bei Ihnen Schichten gibt" in texts["industrial"]
    assert "Falls ein Teil des Teams" in texts["technology"]
    assert "Falls" not in texts["other"] and "  " not in texts["other"]


def test_every_persona_reads_its_own_benefit():
    german, english = (load_copy(path) for path in (sequences.COPY, sequences.ENGLISH))
    for copy in (german, english):
        benefits = [texts["benefit"] for texts in copy["personas"].values()]
        assert len(benefits) == 6 == len(set(benefits))
        assert not re.search(r"\d|€|Kantine|canteen", " ".join(benefits))
        assert "{benefit}" in copy["channels"]["email"][0]["body"]


def two_numbers(site, second):
    known = Evidence.objects.get(site__site_id=site, field="site_staff")
    known.pk, known.value, known.source_url = None, str(second), "https://example.org/zz"
    known.save()
    return int(staff_of_all(site)[0])


def staff_of_all(site) -> list[str]:
    found = Evidence.objects.filter(site__site_id=site, field="site_staff")
    return sorted(found.values_list("value", flat=True), key=int)


def test_two_sources_close_together_are_stated_as_a_range_with_both_sources(site):
    low = two_numbers(site, int(staff_of(site)) + 10)
    drafts = messages(rerank(persona="HR"), site)
    first = drafts["email", 1]
    assert f"rund {low} bis {low + 10} Menschen" in first.body
    sources = [f["source_url"] for f in first.provenance if f["field"] == "site_staff"]
    assert len(set(sources)) == 2
    meals = f"etwa {round(low / 4)} bis {round((low + 10) / 4)} Essen"
    assert meals in drafts["email", 2].body
    english = sequences.in_english(first)
    assert english and f"around {low} to {low + 10} people" in english["body"]


def test_a_dated_number_says_from_which_year_it_is(site):
    Evidence.objects.filter(field="site_staff").update(event_date="2024-07-16")
    draft = messages(rerank(persona="HR"), site)["email", 1]
    assert "nach öffentlichen Angaben (Stand 2024) rund" in draft.body
    assert "(as of 2024)" in (sequences.in_english(draft) or {})["body"]


@pytest.mark.parametrize("field", ["site_staff", "canteen"])
def test_a_new_draft_from_an_older_run_does_not_repeat_what_was_corrected(
    employers,  # noqa: F811
    save,  # noqa: F811
    field,
):
    (one,) = employers(1)
    save([*researched(one, role="Personalleiterin"), fact(one, "canteen", "yes", scope="site")])
    run = rerank(persona="HR")
    Draft.objects.all().delete()
    Evidence.objects.filter(field=field).update(value="55" if field == "site_staff" else "no")
    sequences.create_sequences(run, 1, include_unverified=True)
    text = " ".join(d.body for d in messages(run, one).values())
    assert text
    stated = "Menschen beschäftigt" if field == "site_staff" else "Betriebsrestaurant"
    assert stated not in text


def test_a_canteen_of_the_group_is_not_called_the_companys_own(employers, save):  # noqa: F811
    (one,) = employers(1)
    save([*researched(one, role="Personalleiterin"), fact(one, "canteen", "yes", scope="group")])
    for draft in messages(rerank(persona="HR"), one).values():
        if draft.step == 1:
            assert re.search("oder (zur Unternehmensgruppe|in der Gruppe)", draft.body)
            assert re.search("or (in )?its group", (sequences.in_english(draft) or {})["body"])


def test_a_long_company_name_still_fits_the_first_linkedin_message(employers, save):  # noqa: F811
    """LinkedIn allows about 300 characters there. The name in the greeting comes on top."""
    (one,) = employers(1)
    save([*researched(one, role="Personalleiterin"), fact(one, "canteen", "yes", scope="group")])
    run = rerank(persona="HR")
    result = run.results.get()
    result.company_name = "Muster Versicherungsgesellschaft AG & Co. KG"
    copy = load_copy(sequences.COPY)
    known = [
        f for f in result.evidence if f["field"] in ("listed_address", "site_staff", "canteen")
    ]
    known.sort(key=lambda f: f["field"] != "listed_address")
    message = copy["channels"]["linkedin"][0]
    for persona in copy["personas"]:
        body = sequences._fill(copy, message, result, persona, known)["body"]
        assert "Betriebsrestaurant" in body and "beschäftigt" in body
        assert len(body) <= 300, body


def test_the_greeting_is_filled_in_live_and_never_saved(site, admin_client):
    draft = messages(rerank(persona="HR"), site)["email", 1]
    url, person = f"/api/v1/outreach/{draft.pk}/", Contact.objects.get()
    shown = admin_client.get(url).json()["draft"]
    assert shown["greeting"] == person.name
    assert shown["body"].startswith("Guten Tag,") and person.name not in shown["body"]
    person.delete()
    assert admin_client.get(url).json()["draft"]["greeting"] is None


def test_no_message_promises_a_delivery_or_a_capacity():
    """facts.json of the ads: delivery in Nuremberg is not confirmed, so no text may claim it."""
    for path in (sequences.COPY, sequences.ENGLISH):
        said = path.read_text(encoding="utf-8")
        assert not re.search(r"lässt sich fertig liefern|can be delivered|gekocht|cooking", said)


def test_a_corrected_address_makes_no_new_draft_from_an_older_run(site):
    run = rerank(persona="HR")
    Draft.objects.all().delete()
    Evidence.objects.filter(field="listed_address").update(value="Neuer Weg 9")
    batch = sequences.create_sequences(run, 1, include_unverified=True)
    assert not Draft.objects.exists() and "address" in batch.problems[0]


@pytest.mark.parametrize("field, value", [("site_staff", "300"), ("canteen", "no")])
def test_a_correction_that_came_as_a_second_row_counts_as_well(employers, save, field, value):  # noqa: F811
    """An import adds a row for another value and leaves the earlier one."""
    (one,) = employers(1)
    save([*researched(one, role="Personalleiterin"), fact(one, "canteen", "yes", scope="site")])
    run = rerank(persona="HR")
    Draft.objects.all().delete()
    later = Evidence.objects.get(field=field)
    later.pk, later.value = None, value
    later.save()
    sequences.create_sequences(run, 1, include_unverified=True)
    text = " ".join(d.body for d in messages(run, one).values())
    assert text
    assert ("beschäftigt" if field == "site_staff" else "Betriebsrestaurant") not in text


def test_the_number_and_its_year_come_from_the_page_that_was_counted(site):
    """Another page has the same number, but it is about another town, so it earned nothing."""
    counted = Evidence.objects.get(field="site_staff")
    number, source = counted.value, counted.source_url
    counted.delete()
    other = {"event_date": "2019-01-01", "source_url": "https://example.com/leipzig"}
    said = f"{number} Menschen arbeiten am Standort Leipzig."
    Evidence.objects.create(**_fields(counted) | other | {"excerpt": said})
    Evidence.objects.create(**_fields(counted))
    draft = messages(rerank(persona="HR"), site)["email", 1]
    assert f"rund {number} Menschen" in draft.body and "(Stand" not in draft.body
    assert [f["source_url"] for f in draft.provenance if f["field"] == "site_staff"] == [source]


def _fields(record) -> dict:
    names = [f.attname for f in Evidence._meta.concrete_fields if not f.primary_key]
    return {name: getattr(record, name) for name in names}


def test_two_pages_of_one_website_are_one_source(site):
    known = Evidence.objects.get(site__site_id=site, field="site_staff")
    known.pk, known.value = None, str(int(known.value) + 10)
    known.source_url += "/other-page"
    known.save()
    assert "beschäftigt" not in messages(rerank(persona="HR"), site)["email", 1].body


def test_nobody_is_greeted_if_two_people_come_into_question(places, save, admin_client):  # noqa: F811
    save(one_page_for_two(places, "Erika Beispiel", "Rita Rechner"))
    rerank(persona="HR")
    for draft in Draft.objects.all():
        shown = admin_client.get(f"/api/v1/outreach/{draft.pk}/").json()["draft"]
        assert shown["greeting"] is None and "Rita Rechner" in shown["recipient"]


def test_a_name_typed_into_the_text_is_not_saved(site, admin_client, admin_user):
    """The page fills it in. A saved name would survive the erasure of that person."""
    draft = messages(rerank(persona="HR"), site)["email", 1]
    person = Contact.objects.get()
    form = {
        "subject": draft.subject,
        "body": draft.body.replace("Guten Tag,", f"Guten Tag {person.name},"),
        "seen": draft.updated_at.isoformat(),
        "user": admin_user.get_username(),
    }
    answer = admin_client.post(f"/api/v1/outreach/{draft.pk}/text/", form)
    assert answer.status_code == 400 and "name" in answer.json()["error"]
    assert not Draft.objects.filter(body__contains=person.name).exists()


def test_drafts_of_the_second_wording_can_still_be_read_in_english(site):
    draft = messages(rerank(persona="HR"), site)["email", 1]
    old = load_copy(sequences.COPY.with_name("sequence_de_2.json"))
    facts = [f for f in draft.provenance if "source_url" in f]
    text = sequences._fill(old, old["channels"]["email"][0], draft.result, "HR", facts)
    Draft.objects.filter(pk=draft.pk).update(**text, template_version=old["version"])
    draft.refresh_from_db()
    english = sequences.in_english(draft)
    assert english and "Employees choose their own dish" in english["body"]


def test_the_next_message_stays_in_the_newest_run_that_uses_a_draft(site, admin_client):
    """Also after a run without an estimated order, which leaves no rank to follow."""
    before = messages(rerank(persona="HR"), site)
    staff = Evidence.objects.get(field="site_staff")
    more = str(int(staff.value) + 7)
    staff.excerpt, staff.value = staff.excerpt.replace(staff.value, more), more
    staff.save()
    run = rerank(persona="HR")
    after = messages(run, site)
    assert after["linkedin", 2] == before["linkedin", 2]  # Reused. The others have a new text.
    unordered = run_campaign(run.campaign, "research").results.get()
    for draft in after.values():
        draft.used_in.add(unordered)
    url = f"/api/v1/outreach/{after['linkedin', 2].pk}/"
    answer = admin_client.get(url).json()
    ours = {draft.pk for draft in after.values()}
    assert {item["id"] for item in answer["sequence"]} == ours
    assert answer["next"]["id"] in ours and answer["next"]["rank"] is None
