"""Drafts and simulated calls for the dashboard, and the one thing it may write: a review."""

import re

import pytest
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.test import Client
from django.urls import reverse

from crm.models import Campaign, CampaignRun, ScoreResult, Site
from engines.outreach_engine import voice
from outreach.models import Draft, SimulatedBooking, VoiceCall
from tests.integration.test_campaign_api import stored
from tests.integration.test_operator_actions import filled, refresh, save_campaign  # noqa: F401
from tests.integration.test_voice_page import speech_tools  # noqa: F401

LIST, CALLS = "/api/v1/outreach/", "/api/v1/voice/"


def first_draft():
    return Draft.objects.order_by("pk")[0]


def page(draft):
    return f"{LIST}{draft.pk}/"


def decide(client, draft, decision="approve", **values):
    shown = {"seen": draft.updated_at.isoformat()}
    if "_auth_user_id" in client.session:
        shown["user"] = User.objects.get(pk=client.session["_auth_user_id"]).get_username()
    return client.post(f"{page(draft)}review/", {"decision": decision, **shown, **values})


def clerk_with(client, *names):
    clerk = User.objects.create_user("clerk", is_staff=True)
    clerk.user_permissions.set(Permission.objects.filter(codename__in=names))
    client.force_login(clerk)
    return clerk


def test_the_list_shows_one_sequence_per_employer(filled, admin_client):  # noqa: F811
    answer = admin_client.get(LIST).json()
    assert (answer["total"], len(answer["sequences"])) == (3, 3)
    first = answer["sequences"][0]
    assert (first["employer"], first["city"], first["persona"]) == (
        "Example Ahorn Software GmbH",
        "Nürnberg",
        "HR",
    )
    steps = [(draft["channel"], draft["step"]) for draft in first["drafts"]]
    assert sorted(steps) == [(name, step) for name in ("email", "linkedin") for step in (1, 2, 3)]
    days = [int(re.findall(r"\d+", draft["timing"])[0]) for draft in first["drafts"]]
    assert days == [1, 2, 5, 7, 10, 12]
    assert {draft["status"] for draft in first["drafts"]} == {"pending"}
    for draft in first["drafts"]:  # Only an email has a subject. The others show how they begin.
        body, begins = Draft.objects.get(pk=draft["id"]).body, draft["begins"]
        assert bool(draft["subject"]) != bool(begins) and len(begins) <= 120
        assert " ".join(body.split()).startswith(begins.removesuffix("…"))
    assert first["preview"] is True
    # Celesta has only a CFO on file, so its HR drafts are written to the role.
    assert [item["to_role"] for item in answer["sequences"]] == [
        "Celesta" in item["employer"] for item in answer["sequences"]
    ]


def test_the_list_follows_its_address(filled, admin_client, settings):  # noqa: F811
    hr = CampaignRun.objects.get()
    save_campaign(admin_client, filled, persona="CFO")
    refresh(admin_client, filled)
    save_campaign(admin_client, filled, persona="HR", city="Bremen")
    refresh(admin_client, filled)

    def employers(**query):
        answer = admin_client.get(LIST, query).json()
        return {(item["employer"], item["persona"]) for item in answer["sequences"]}

    ahorn = ("Example Ahorn Software GmbH", "HR")
    names = ("Ahorn Software", "Birke Beratung", "Celesta Medien")
    hr_nuremberg = {(f"Example {name} GmbH", "HR") for name in names}
    cfo_nuremberg = {(name, "CFO") for name, _ in hr_nuremberg}
    assert employers(city="Nuremberg", persona="HR", campaign=filled.pk) == hr_nuremberg
    assert employers(city="Nürnberg", persona="CFO") == cfo_nuremberg
    assert employers(city="Bremen") == {("Example Fichte Logistik GmbH", "HR")}
    assert employers(run=str(hr.pk)) == hr_nuremberg
    office = ScoreResult.objects.filter(company_name=ahorn[0])[0].site_id
    assert employers(employer=office) == {ahorn, (ahorn[0], "CFO")}
    assert employers(city="Hamburg") == employers(campaign=999) == set()
    for wrong in ({"campaign": "x"}, {"campaign": "9" * 30}, {"run": "x"}):
        assert admin_client.get(LIST, wrong).status_code == 404


def test_the_page_opens_with_the_newest_run_and_offers_the_other_personas(filled, admin_client):  # noqa: F811
    refresh(admin_client, filled)
    Campaign.objects.update(persona="CFO")
    _, cfo = refresh(admin_client, filled)
    newest = admin_client.get(LIST, {"run": "newest"}).json()
    assert newest["sequences"] == admin_client.get(LIST, {"run": cfo.pk}).json()["sequences"]
    assert [row["rank"] for row in newest["sequences"]] == [1, 2, 3]
    assert {row["persona"] for row in newest["sequences"]} == {"CFO"}
    hr = CampaignRun.objects.filter(settings__persona="HR", settings__city="Nürnberg")
    assert newest["choices"] == [
        {"persona": "CFO", "run": str(cfo.pk), "open": True},
        {"persona": "HR", "run": str(hr.latest("created_at").pk), "open": False},
    ]
    of_hr = admin_client.get(LIST, {"run": newest["choices"][1]["run"]}).json()
    assert [row["open"] for row in of_hr["choices"]] == [False, True]
    assert admin_client.get(LIST).json()["choices"] == []


def test_the_newest_run_without_any_draft_is_an_empty_page(db, admin_client):
    answer = admin_client.get(LIST, {"run": "newest"}).json()
    assert (answer["total"], answer["sequences"], answer["choices"]) == (0, [], [])


def test_every_link_leads_to_as_many_drafts_as_it_says(filled, admin_client):  # noqa: F811
    """Also after somebody has given an office another reference."""
    site = Site.objects.get(site_id="example-ahorn")
    site.site_id = "example-renamed"
    site.save()
    refresh(admin_client, filled)
    (campaign,) = admin_client.get("/api/v1/overview/").json()["campaigns"]
    said = [(campaign["drafts"], campaign["links"]["drafts"])]
    for run in admin_client.get("/api/v1/leads/").json()["runs"]:
        said.append((run["drafts"], run["links"]["drafts"]))
        address = f"/api/v1/leads/{run['id']}/"
        for row in admin_client.get(address).json()["employers"]:
            one = admin_client.get(f"{address}{row['id']}/").json()["employer"]
            said.append((one["drafts"], one["links"]["drafts"]))
    assert len(said) == 13 and any(number for number, _ in said)
    for number, link in said:
        listed = admin_client.get(link.replace("/dashboard/", "/api/v1/")).json()["sequences"]
        assert sum(len(item["drafts"]) for item in listed) == number, link


def test_a_draft_comes_with_its_sources_and_its_sequence(filled, admin_client):  # noqa: F811
    draft = first_draft()
    answer = admin_client.get(page(draft)).json()
    shown = answer["draft"]
    assert (shown["subject"], shown["body"]) == (draft.subject, draft.body)
    assert shown["status"] == "pending" and answer["may_review"] is True
    assert (shown["preview"], shown["verified_buyer"]) == (True, False)
    assert len(answer["sequence"]) == 6
    assert [item["timing"][:6] for item in answer["sequence"]][-2:] == ["Tag 10", "Tag 12"]
    certainty = {source["field"]: source["certainty"] for source in shown["sources"]}
    assert certainty["product_description"] == certainty["selection"] == "stated in the source"
    links = [source["source"] for source in shown["sources"]]
    assert any(link and link.startswith("https://example.com/example-") for link in links)


@pytest.mark.parametrize(("decision", "status"), [("approve", "approved"), ("reject", "rejected")])
def test_a_decision_is_saved_with_its_reviewer(filled, admin_client, admin_user, decision, status):  # noqa: F811
    draft = first_draft()
    assert decide(admin_client, draft, decision).status_code == 200
    draft.refresh_from_db()
    assert (draft.status, draft.reviewed_by) == (status, admin_user)
    entry = LogEntry.objects.get()  # The admin's history shows it, as after its own buttons.
    assert (entry.user, entry.object_id) == (admin_user, str(draft.pk))
    assert draft.get_status_display() in entry.get_change_message()
    shown = admin_client.get(page(draft)).json()["draft"]
    assert (shown["status"], shown["reviewed_by"]) == (status, admin_user.username)
    assert Draft.objects.exclude(pk=draft.pk).exclude(status="pending").count() == 0


def test_a_decision_only_counts_for_the_text_on_screen(filled, admin_client):  # noqa: F811
    seen = first_draft()
    changed = Draft.objects.get(pk=seen.pk)
    changed.body += " Neu."
    changed.save()
    assert decide(admin_client, seen).status_code == 409
    changed.refresh_from_db()
    assert changed.status == "pending"
    assert decide(admin_client, changed, "publish").status_code == 400
    assert decide(admin_client, changed, seen="").status_code == 409
    changed.refresh_from_db()
    assert changed.status == "pending"


def test_a_decision_is_never_credited_to_another_account(filled, admin_client):  # noqa: F811
    draft = first_draft()
    assert decide(admin_client, draft, user="somebody-else").status_code == 409
    draft.refresh_from_db()
    assert draft.status == "pending" and not LogEntry.objects.exists()


def test_a_review_needs_the_token_and_both_rights(filled, client, admin_user):  # noqa: F811
    draft = first_draft()
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(admin_user)
    assert decide(strict, draft).status_code == 403
    assert decide(client, draft).status_code == 401
    clerk = clerk_with(client, "view_draft")
    assert client.get(page(draft)).json()["may_review"] is False
    for name in ("review_draft", "change_draft"):
        clerk.user_permissions.set(Permission.objects.filter(codename__in=["view_draft", name]))
        assert decide(client, draft).status_code == 403
        assert client.get(page(draft)).json()["may_review"] is False
    assert client.get(f"{page(draft)}review/").status_code in (403, 405)
    draft.refresh_from_db()
    assert draft.status == "pending"


def a_booked_call():
    call = voice.create_call(Campaign.objects.get(), "Musterwerk", "en")
    call.outcome, call.next_action = VoiceCall.Outcome.BOOKED, VoiceCall.NextAction.PREPARE_DEMO
    call.summary, call.ended_at = "SIMULATION. About 90 people.", call.created_at
    call.consent_at = call.created_at
    call.save()
    SimulatedBooking.objects.create(
        call=call, starts_at="2027-01-05T10:00:00+01:00", time_zone="Europe/Berlin"
    )
    return call


def test_calls_show_their_result_and_where_to_start(filled, admin_client):  # noqa: F811
    call = a_booked_call()
    answer = admin_client.get(CALLS).json()
    (only,) = answer["calls"]
    assert (only["id"], only["language"], only["outcome"]) == (call.pk, "en", "Simulated booking")
    assert only["summary"] == call.summary
    assert only["booked_for"].startswith("2027-01-05T")
    (start,) = answer["start"]
    assert start["url"] == reverse("admin:outreach_voicecall_simulate", args=[filled.pk])
    for link in only["links"].values():
        assert admin_client.get(link).status_code == 200


def test_calls_show_no_more_than_the_admin(filled, client):  # noqa: F811
    a_booked_call()
    clerk_with(client, "view_voicecall")
    answer = client.get(CALLS).json()
    assert answer["start"] == []
    assert answer["calls"][0]["booked_for"] is None and answer["calls"][0]["links"]["talk"] is None


@pytest.mark.parametrize("address", [LIST, CALLS, "draft"])
def test_reading_needs_the_right_and_changes_nothing(filled, client, admin_client, address):  # noqa: F811
    address = page(first_draft()) if address == "draft" else address
    assert client.get(address).status_code == 401
    clerk_with(client, "view_campaign")
    assert client.get(address).status_code == 403
    before = stored()
    for method in ("post", "put", "patch", "delete"):
        assert getattr(admin_client, method)(address).status_code == 405
    assert admin_client.get(address).status_code == 200
    assert stored() == before


def test_an_unknown_draft_is_not_found(filled, admin_client):  # noqa: F811
    assert admin_client.get(f"{LIST}999999/").status_code == 404
    decision = {"decision": "approve", "user": "admin"}
    assert admin_client.post(f"{LIST}999999/review/", decision).status_code == 404


@pytest.mark.urls("inbound.urls")
@pytest.mark.parametrize("address", [LIST, CALLS])
def test_the_public_calculator_does_not_have_it(admin_client, address):
    assert admin_client.get(address).status_code == 404


def test_an_unknown_run_is_an_error_and_not_every_draft(filled, admin_client):  # noqa: F811
    answer = admin_client.get(LIST, {"run": "00000000-0000-4000-8000-000000000000"})
    assert answer.status_code == 404
    assert "sequences" not in answer.json()


def test_the_page_follows_the_campaign_to_another_city(filled, admin_client):  # noqa: F811
    """Without drafts there, it says whose drafts it shows instead."""
    here = admin_client.get(LIST, {"run": "newest"}).json()
    assert here["instead_of"] is None
    save_campaign(admin_client, filled, persona="CFO", city="Bremen")
    refresh(admin_client, filled)
    there = admin_client.get(LIST, {"run": "newest"}).json()
    assert {row["city"] for row in there["sequences"]} == {"Bremen"}
    Campaign.objects.update(city="Nürnberg", persona="HR")  # The newest run is still Bremen's.
    back = admin_client.get(LIST, {"run": "newest"}).json()
    assert {(row["city"], row["persona"]) for row in back["sequences"]} == {("Nürnberg", "HR")}
    Campaign.objects.update(city="Hamburg")
    none = admin_client.get(LIST, {"run": "newest"}).json()
    assert none["instead_of"] == "Hamburg" and none["sequences"]
    clerk_with(admin_client, "view_draft")  # May not see campaigns, so not their next city.
    assert admin_client.get(LIST, {"run": "newest"}).json()["instead_of"] is None


def test_the_overview_counts_the_drafts_that_its_link_opens(filled, admin_client):  # noqa: F811
    Campaign.objects.update(persona="CFO")
    refresh(admin_client, filled)
    assert Draft.objects.count() > 18
    engines = admin_client.get("/api/v1/overview/").json()["engines"]
    card = next(item for item in engines if item["title"] == "Outreach drafts")
    opened = admin_client.get(LIST, {"run": "newest"}).json()["sequences"]
    drafts = [draft for row in opened for draft in row["drafts"]]
    assert card["facts"][0]["count"] == len(drafts) == 18


def test_the_next_message_leads_through_the_run_and_past_what_is_decided(filled, admin_client):  # noqa: F811
    listed = admin_client.get(LIST, {"run": "newest"}).json()["sequences"]
    ids = [draft["id"] for sequence in listed for draft in sequence["drafts"]]

    def after(pk):
        return admin_client.get(f"{LIST}{pk}/").json()["next"]

    walked = [ids[0]]
    while len(walked) < len(ids):
        walked.append(after(walked[-1])["id"])
    assert walked == ids  # Company by company, in the order of the list.
    assert after(ids[5])["employer"] == listed[1]["employer"]
    assert after(ids[5])["rank"] == listed[1]["rank"]
    decide(admin_client, Draft.objects.get(pk=ids[1]))
    assert after(ids[0])["id"] == ids[2]
    assert after(ids[-1])["id"] == ids[0]  # What was skipped comes at the end.
    for draft in Draft.objects.filter(pk__in=ids, status="pending").exclude(pk=ids[3]):
        decide(admin_client, draft)
    assert after(ids[3]) is None


def test_the_next_message_shows_no_place_without_the_right(filled, client, admin_client):  # noqa: F811
    clerk_with(client, "view_draft")
    following = client.get(page(first_draft())).json()["next"]
    assert following and following["rank"] is None
