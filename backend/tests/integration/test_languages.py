"""English and German: the choice, what it may change, and numbers in both notations."""

import json
import re
import time

import pytest
from django.http import HttpRequest, QueryDict
from django.utils import translation

from crm.language import WORDS, LanguageMiddleware, t, word
from crm.models import Company, Evidence, Site
from inbound.models import FollowUpTask, Lead

calculator = pytest.mark.urls("inbound.urls")
pytestmark = pytest.mark.django_db
GERMAN = {"headcount": "1.200", "attendance": "60,5", "participation": "50", "working_days": "20"}
GERMAN |= {"canteen_fixed": "1.000,50", "canteen_per_meal": "1,25", "delivery_fixed": "0"}
GERMAN |= {"delivery_per_meal": "3", "allowance_fixed": "0", "allowance_per_meal": "3,5"}
ENGLISH = {name: text.translate(str.maketrans(",.", ".,")) for name, text in GERMAN.items()}


def switch(page: str, language: str) -> str:
    link = re.search(rf'<a href="([^"]+)" lang="{language}"', page)
    assert link
    return link[1].replace("&amp;", "&")


@calculator
def test_the_calculator_starts_in_german_and_remembers_a_choice(client):
    assert '<html lang="de">' in client.get("/").content.decode()
    client.get("/?lang=xx")
    assert "lang" not in client.cookies
    page = client.get("/?lang=en").content.decode()
    assert '<html lang="en">' in page
    assert "Compare costs" in page
    assert client.cookies["lang"].value == "en"
    for address in ("/", "/danke/"):
        assert '<html lang="en">' in client.get(address).content.decode()
    client.get("/?lang=de")
    assert '<html lang="de">' in client.get("/").content.decode()


@calculator
def test_both_notations_give_the_same_comparison(client):
    german = client.get("/", GERMAN).context["result"]
    english = client.get("/", {**ENGLISH, "lang": "en"}).context["result"]
    amounts = [(c.monthly, c.annual, c.per_participant, c.lowest) for c in german.costs]
    assert [(c.monthly, c.annual, c.per_participant, c.lowest) for c in english.costs] == amounts
    assert german.workplace == english.workplace
    assert (german.workplace.headcount, german.costs[0].option.fixed_monthly) == (1200, 1000.5)


@calculator
def test_the_switch_and_an_older_german_address_keep_the_numbers(client):
    page = client.get("/", {**GERMAN, "creative_id": "TEST-HR-2"})
    amounts = [c.monthly for c in page.context["result"].costs]
    english = client.get(switch(page.content.decode(), "en"))
    assert [c.monthly for c in english.context["result"].costs] == amounts
    assert english.context["creative_id"] == "TEST-HR-2"
    assert 'value="1,000.50"' in english.content.decode()
    assert "€1,000.50 fixed" in english.content.decode()
    # The cookie is English now, but this address was written on a German page.
    old = client.get("/", GERMAN)
    assert '<html lang="en">' in old.content.decode()
    assert [c.monthly for c in old.context["result"].costs] == amounts
    back = client.get(switch(old.content.decode(), "de"))
    assert [c.monthly for c in back.context["result"].costs] == amounts
    assert "1.000,50\u00a0€ fix" in back.content.decode()
    assert not Lead.objects.exists()


@calculator
def test_an_english_request_is_the_same_lead_and_its_errors_are_english(client):
    entry = {"submission_key": "key-1", "creative_id": "TEST-HR-2", "name": "Erika Beispiel"}
    entry |= {"company": "Musterwerk", "email": "erika@example.com", "headcount": "1,200"}
    wrong = client.post("/?lang=en", {**entry, "headcount": ""})
    assert "Please check these entries:" in wrong.content.decode()
    assert "This field is required." in wrong.content.decode()
    for _ in range(2):
        assert client.post("/?lang=en", entry)["Location"] == "/danke/"
    lead = Lead.objects.get()
    assert (lead.headcount, lead.creative_id) == (1200, "TEST-HR-2")
    assert FollowUpTask.objects.count() == 1
    assert "The test request was saved" in client.get("/danke/").content.decode()


def test_the_crm_starts_in_english_and_takes_the_choice_out_of_the_address(admin_client):
    assert "Select campaign to change" in admin_client.get("/admin/crm/campaign/").content.decode()
    answer = admin_client.get("/admin/crm/campaign/?lang=de&q=x")
    assert (answer.status_code, answer["Location"]) == (302, "/admin/crm/campaign/?q=x")
    page = admin_client.get("/admin/crm/campaign/").content.decode()
    assert '<html lang="de"' in page
    assert "Kampagne" in page
    foreign = HttpRequest()
    foreign.method, foreign.path = "GET", "//evil.example/"
    foreign.GET = QueryDict("lang=de")
    assert LanguageMiddleware(admin_client.get)(foreign)["Location"] == "/%2Fevil.example/"


def test_the_words_are_complete_and_templates_match_their_values():
    seen: dict[str, str] = {}
    for path in WORDS.glob("*.json"):
        words = json.loads(path.read_text(encoding="utf-8"))
        assert not {k for k in seen.keys() & words.keys() if seen[k] != words[k]}
        seen |= words
    for english, german in seen.items():
        assert german.strip(), english
        names = sorted(set(re.findall(r"\{\w+\}", english)))
        assert sorted(set(re.findall(r"\{\w+\}", german))) == names, english


def test_only_known_texts_change():
    with translation.override("de"):
        assert t("Example Ahorn Software GmbH") == "Example Ahorn Software GmbH"
        assert t("Employees at this location") == "Mitarbeitende am Standort"
    assert t("Employees at this location") == "Employees at this location"


def test_saved_lists_and_dates_are_translated_part_by_part():
    with translation.override("de"):
        assert (
            t("4 of 5 known; headcount medium; 5 source pages")
            == "4 von 5 bekannt; Mitarbeitende: Sicherheit mittel; 5 Quellseiten"
        )
        assert (
            t("current signal: office_or_hr_vacancy, 2026-12-19")
            == "Aktuelles Kaufsignal: Offene Stelle in Office oder HR, 19.12.2026"
        )


def test_what_a_source_says_is_not_rewritten():
    said = "Own canteen: 5 fixed + 3 × 2 = 11 per month"
    with translation.override("de"):
        assert (word("unknown"), word("office_or_hr_vacancy")) == (
            "unbekannt",
            "Offene Stelle in Office oder HR",
        )
        assert word(said) == said


@pytest.mark.parametrize("text", [": " * 199, " fixed + × = " * 30, ", " * 5000, " (" * 199])
def test_a_long_text_of_a_source_does_not_hold_up_the_page(text):
    started = time.perf_counter()
    with translation.override("de"):
        assert t(text + "x") == text + "x"
    assert time.perf_counter() - started < 1


def test_a_german_page_keeps_html_and_the_history_as_they_are(admin_client):
    admin_client.cookies["lang"] = "de"
    form = {"company_id": "a-b", "name": "A & B; C", "data_class": "synthetic", "industry": "media"}
    form |= {"contacts-TOTAL_FORMS": "0", "contacts-INITIAL_FORMS": "0"}
    page = admin_client.post("/admin/crm/company/add/", form, follow=True).content.decode()
    company = Company.objects.get()
    assert f'<a href="/admin/crm/company/{company.pk}/change/">A &amp; B; C</a>' in page
    site = Site(company=company, site_id="a-1", data_class="synthetic")
    with translation.override("de"):
        assert str(site) == "a-1 (Synthetic (test data))"
        assert str(Evidence(field="canteen", value="no")) == "Canteen at this site (yes/no): no"


def test_joined_reasons_are_translated_to_the_end():
    with translation.override("de"):
        assert (
            t("clicks not reported; 3 leads, at least 20 needed.")
            == "Klicks nicht angegeben; 3 Leads, mindestens 20 nötig."
        )
        kinds = "office_or_hr_vacancy, office_opening_or_move"
        assert t(f"Verified signal types, each counted once: {kinds}").endswith(
            "Offene Stelle in Office oder HR, Neues Büro oder Umzug"
        )
