"""The public comparison page, its report, and what reaches the CRM."""

import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.conf import settings as project
from django.utils import timezone, translation

from crm.models import Company, Contact
from engines.inbound_engine.lead_capture import save_submission
from inbound import forms, views
from inbound.models import FollowUpTask, Lead

pytestmark = [pytest.mark.django_db, pytest.mark.urls("inbound.urls")]
EXAMPLES = forms.SETTINGS["examples"]
LEAD = {
    "submission_key": "sample-01",
    "name": "Erika Beispiel",
    "company": "Musterwerk Test GmbH",
    "email": "erika@example.com",
    "headcount": "200",
    "creative_id": "",
}


@pytest.fixture
def calculate(client):
    def run(path="/", **changes):
        values = {k: v for k, v in {**EXAMPLES, **changes}.items() if v is not None}
        return client.get(path, values)

    return run


def text(response):
    return " ".join(re.sub(r"<[^>]+>", " ", response.content.decode()).split())


def monthly(response):
    return [str(cost.monthly) for cost in response.context["result"].costs]


def test_the_first_visit_shows_marked_examples_and_no_result(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "result" not in page.context
    assert "keine Marktpreise" in text(page)
    assert 'value="1,00"' in page.content.decode()


def test_the_comparison_shows_every_option_with_its_calculation(calculate):
    page = calculate()
    shown = text(page)
    for amount in ("4.200,00 €", "50.400,00 €", "3.600,00 €", "43.200,00 €", "70,00 €", "60,00 €"):
        assert amount in shown
    assert "200 Mitarbeitende × 60 % im Büro × 50 % essen mit = 60 Essen" in shown
    assert "gleich teuer bei 1.500 Essen im Monat, also 75 pro Arbeitstag" in shown
    assert "Steuern, Sozialabgaben und einmalige Investitionen sind nicht" in shown


def test_other_numbers_give_another_result(calculate):
    assert monthly(calculate()) == ["4200.00", "3600.00", "4200.00"]
    # 60 x 50 % of 200 people on 10 days: 600 meals. 3000+600, 100+600x4.25, 600x3.5
    changed = calculate(working_days="10", delivery_fixed="100", delivery_per_meal="4,25")
    assert monthly(changed) == ["3600.00", "2650.00", "2100.00"]


def test_changed_costs_are_no_longer_called_examples(calculate):
    assert len(calculate().context["examples"]) == 6
    left = calculate(canteen_fixed="9000", delivery_per_meal="4").context["examples"]
    assert len(left) == 4
    own = {name: "7,77" for name in EXAMPLES if name.endswith(("_fixed", "_per_meal"))}
    assert "Noch Beispielwerte" not in text(calculate(**own))


def test_nobody_eating_is_explained(calculate):
    page = calculate(participation="0")
    assert monthly(page) == ["3000.00", "0.00", "0.00"]
    assert text(page).count("nicht berechenbar") == 3


def test_equal_costs_have_no_break_even(calculate):
    shown = text(calculate(canteen_fixed="0", canteen_per_meal="3", allowance_per_meal="4"))
    assert "Beide kosten mit diesen Angaben immer gleich viel" in shown
    assert "Ab dem ersten Essen kostet" in shown


@pytest.mark.parametrize(
    "changes",
    [
        {"participation": "101"},
        {"attendance": "100,1"},
        {"attendance": "-1"},
        {"headcount": "0"},
        {"headcount": "12,5"},
        {"headcount": ""},
        {"working_days": "32"},
        {"working_days": None},
        {"canteen_fixed": "-0,01"},
        {"delivery_per_meal": None},
        {"delivery_per_meal": "1,234"},
        {"allowance_per_meal": "NaN"},
        {"allowance_per_meal": "1e3"},
        {"allowance_per_meal": "Infinity"},
        {"canteen_fixed": "9" * 400},
        {"canteen_fixed": "1,000.50"},
        {"canteen_per_meal": "<script>alert(1)</script>"},
    ],
)
def test_impossible_input_is_named_and_not_calculated(calculate, client, changes):
    page = calculate(**changes)
    [field] = changes
    assert page.status_code == 400
    assert "result" not in page.context
    assert set(page.context["calculator"].errors) == {field}
    assert "<script>alert" not in page.content.decode()
    back = calculate("/bericht/", **changes)
    assert (back.status_code, back["Location"]) == (302, "/")


def test_acceptance_a09_participation_above_100(calculate, cases):
    given = cases["A09"]
    page = calculate(participation=given["input"]["participation_percent"])
    assert bool(page.context["calculator"].errors) is given["expected"]["validation_error"]


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("3,50", "3.5"),
        ("3.50", "3.5"),
        ("1.000", "1000"),
        ("1.234.567,89", "1234567.89"),
        (" 5 ", "5"),
        ("0.50", "0.5"),
    ],
)
def test_german_and_english_numbers(typed, meant):
    with translation.override("de"):
        assert forms.NumberField(decimal_places=2).clean(typed) == Decimal(meant)


@pytest.mark.parametrize("typed", ["0.500", "0,500", "0.500,50", "00.500", "-0.500"])
def test_half_a_euro_is_never_five_hundred(calculate, typed):
    page = calculate(canteen_per_meal=typed)
    assert "canteen_per_meal" in page.context["calculator"].errors
    assert "result" not in page.context


def test_a_thousand_employees_are_not_saved_as_one(client):
    client.post("/", {**LEAD, "headcount": "1.000"})
    assert Lead.objects.get().headcount == 1000


def test_the_report_repeats_the_result_without_any_form(calculate):
    page = calculate("/bericht/", creative_id="NUE-01-STATIC")
    assert "<form" not in page.content.decode()
    assert "3.600,00 €" in text(page)
    assert "Noch Beispielwerte" in text(page)
    assert "creative_id=NUE-01-STATIC" in page.content.decode()


def test_an_ad_click_is_attributed_after_calculating_and_correcting(client, calculate):
    key = "NUE-01-STATIC-52171257"
    assert f'name="creative_id" value="{key}" id="calc_creative_id"' in (
        client.get("/", {"creative_id": key}).content.decode()
    )
    page = calculate(creative_id=key)
    form = page.context["form"]
    assert form["headcount"].value() == 200
    [action] = re.findall(r'method="post" action="([^"#]+)', page.content.decode())
    address = action.replace("&amp;", "&")
    values = {**LEAD, **{k: form[k].value() for k in ("submission_key", "creative_id")}}
    wrong = client.post(address, {**values, "email": "wrong"})
    assert wrong.status_code == 400
    assert monthly(wrong) == ["4200.00", "3600.00", "4200.00"]
    assert not Lead.objects.exists()
    for _ in range(2):
        assert client.post(address, values).status_code == 302
    assert Lead.objects.get().creative_id == key
    assert FollowUpTask.objects.count() == 1


def test_a_request_is_only_a_test_lead(client):
    client.post("/", LEAD)
    assert Lead.objects.count() == FollowUpTask.objects.count() == 1
    assert not Company.objects.exists()
    assert not Contact.objects.exists()


def test_a_program_that_fills_every_field_saves_nothing(client):
    reply = client.post("/", {**LEAD, "website": "https://example.com"})
    assert (reply.status_code, reply["Location"]) == (302, "/danke/")
    assert not Lead.objects.exists()


def test_the_hourly_limit_stops_new_requests_but_not_retries(client, monkeypatch):
    monkeypatch.setitem(views.SETTINGS, "new_requests_per_hour", 2)
    for key in ("a", "b"):
        assert client.post("/", {**LEAD, "submission_key": key}).status_code == 302
    refused = client.post("/", {**LEAD, "submission_key": "c"})
    assert refused.status_code == 429
    assert "zu viele Anfragen" in text(refused)
    assert client.post("/", {**LEAD, "submission_key": "a"}).status_code == 302
    assert Lead.objects.count() == FollowUpTask.objects.count() == 2
    Lead.objects.filter(submission_key="a").update(created_at=timezone.now() - timedelta(hours=2))
    assert client.post("/", {**LEAD, "submission_key": "c"}).status_code == 302


def test_logs_hold_no_personal_data(client, caplog):
    caplog.set_level("DEBUG")
    client.post("/", LEAD)
    client.post("/", {**LEAD, "email": "wrong"})
    save_submission({**LEAD, "headcount": 200, "submission_key": "x"})
    assert not [word for word in ("Erika", "Musterwerk", "erika@") if word in caplog.text]


def test_errors_are_german_and_linked_pages_exist(client, calculate):
    assert "Dieses Feld ist zwingend erforderlich." in text(client.post("/", {}))
    for path in ("/danke/", "/bericht/?x=1"):
        assert client.get(path).status_code in (200, 302)
    for path in ("/admin/", "/voice/", "/crm/"):
        assert client.get(path).status_code == 404


def test_city_and_button_come_from_the_campaign(client, campaign):
    shown = text(client.get("/"))
    assert f"für euer Büro in {campaign.city}?" in shown
    assert campaign.offer_cta in shown
    campaign.delete()
    assert "Was kostet Mittagessen für euer Büro?" in text(client.get("/"))


def test_a_second_campaign_does_not_take_the_city_away(client, campaign, settings, caplog):
    version, first = campaign.version, campaign.city
    campaign.pk, campaign.version, campaign.city = None, "other-city", "Fürth"
    campaign.save(force_insert=True)
    neutral = "Was kostet Mittagessen für euer Büro?"
    assert neutral in text(client.get("/"))  # Nothing says which of the two is meant.
    assert "FORM_CAMPAIGN" in caplog.text
    for wanted, city in (("other-city", "Fürth"), (version, first)):
        settings.FORM_CAMPAIGN = wanted
        assert f"für euer Büro in {city}?" in text(client.get("/"))
    settings.FORM_CAMPAIGN = "unknown"
    caplog.clear()
    assert neutral in text(client.get("/"))
    assert "FORM_CAMPAIGN" in caplog.text


def cards(response):
    found = re.findall(r'<li class="cost(.*?)">(.*?)</li>', response.content.decode(), re.S)
    return [
        ("lowest" in mark, " ".join(re.sub(r"<[^>]+>", " ", body).split())) for mark, body in found
    ]


def test_only_the_calculated_lowest_option_is_highlighted(calculate):
    assert [lowest for lowest, _ in cards(calculate())] == [False, True, False]
    shown = cards(calculate(delivery_per_meal="4", canteen_fixed="1000"))
    assert [lowest for lowest, _ in shown] == [True, False, False]
    # 1200 meals: 1000 + 1200 = 2200 and 4 x 1200 = 4800.
    assert "4.800,00 € pro Monat" in shown[1][1]
    assert "2.600,00 € mehr pro Monat" in shown[1][1]


def test_a_tie_is_called_a_tie(calculate):
    # 1800 + 1200 x 1 = 3000 + 0 and 1200 x 2.50 = 3000.
    page = calculate(canteen_fixed="1800", delivery_per_meal="2,50")
    assert [(low, "Gleichauf" in shown) for low, shown in cards(page)] == [
        (True, True),
        (True, True),
        (False, False),
    ]
    assert "Gleichauf" not in text(calculate())


def test_errors_link_to_their_fields_at_the_place_the_form_jumps_to(calculate, client):
    page = calculate(headcount="0", canteen_fixed="-1").content.decode()
    assert page.count('id="ergebnis"') == 1
    assert 'action="/#ergebnis"' in page
    for name in ("headcount", "canteen_fixed"):
        assert f'<a href="#calc_{name}">' in page
        assert f'id="calc_{name}"' in page
    reply = client.post("/", {**LEAD, "email": "wrong"}).content.decode()
    assert '<a href="#id_email">' in reply
    assert reply.count('role="alert"') == 1


def test_only_the_font_and_its_licence_are_handed_out(client):
    font = client.get("/schrift/figtree.ttf")
    source = project.BASE_DIR / "creative" / "assets" / "Figtree.ttf"
    assert b"".join(font.streaming_content) == source.read_bytes()
    assert font["Content-Type"] == "font/ttf"
    assert b"SIL OPEN FONT LICENSE" in b"".join(
        client.get("/schrift/figtree-lizenz.txt").streaming_content
    )
    for name in ("Caveat.ttf", "Figtree.ttf", "..%2f..%2frules.py", "../../rules.py", ""):
        assert client.get(f"/schrift/{name}").status_code == 404


def test_pages_load_nothing_from_elsewhere_and_link_only_to_existing_places(client, calculate):
    for page in (client.get("/"), calculate(), calculate("/bericht/"), client.get("/danke/")):
        source = page.content.decode()
        assert not re.findall(r"(?:https?:)?//[a-z]", source.replace("&amp;", ""))
        for link in re.findall(r'href="([^"]+)"', source):
            if link.startswith("#"):
                assert f'id="{link[1:]}"' in source
            elif link.startswith("/"):
                assert client.get(link.replace("&amp;", "&").split("#")[0]).status_code == 200
