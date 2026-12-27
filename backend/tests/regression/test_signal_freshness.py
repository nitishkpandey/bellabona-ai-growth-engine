"""Only a current, dated and confirmed signal may open a message. Invented employers."""

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError
from django.utils import timezone

from crm.models import Evidence
from outreach.models import Draft
from tests.integration.test_sequences import (  # noqa: F401
    draft_run,
    employers,
    private_folder,
)

VACANCY, MOVE = "office_or_hr_vacancy", "office_opening_or_move"
WORDING = {VACANCY: "Stellenausschreibung", MOVE: "Büroeröffnung"}
LINK = "https://example.com/news"


def days_ago(days):
    return timezone.localdate() - timedelta(days=days)


@pytest.fixture
def signal(employers, prove):  # noqa: F811
    """One employer with a sourced address. Each call adds a verified signal to it."""
    site = employers(1)[0]

    def add(kind=MOVE, age=10, checked=0, **values):
        date = None if age is None else days_ago(age)
        defaults = {"scope": "city", "source_url": LINK, "checked_on": days_ago(checked)}
        return prove(site, "signal", kind, event_date=date, **{**defaults, **values})

    return add


@pytest.fixture
def opening(draft_run):  # noqa: F811
    """Which fact the first email opens with."""

    def read():
        _, rows = draft_run()
        assert len(rows) == 6
        found = [kind for kind, word in WORDING.items() if word in rows[0]["body"]]
        assert found or "Musterweg 1" in rows[0]["body"]
        return found[0] if found else "address"

    return read


@pytest.mark.parametrize("kind", [VACANCY, MOVE])
def test_a_current_signal_is_used_and_shows_its_date(signal, opening, kind):
    row = signal(kind, excerpt="Wir sind nach Nürnberg umgezogen.")
    assert opening() == kind
    fact = Draft.objects.filter(step=1).first().provenance[0]
    assert (fact["event_date"], fact["checked_on"]) == (str(row.event_date), str(row.checked_on))


@pytest.mark.parametrize("kind", [VACANCY, MOVE])
def test_an_old_or_undated_signal_falls_back_to_the_address(signal, opening, kind):
    row = signal(kind, age=900)  # Checked today, which does not make it news.
    assert opening() == "address"
    row.event_date = None
    row.save()
    assert opening() == "address"


@pytest.mark.parametrize(("kind", "limit"), [(VACANCY, 60), (MOVE, 180)])
@pytest.mark.parametrize("late", [0, 1])
def test_the_last_allowed_day_still_counts(signal, opening, kind, limit, late):
    signal(kind, age=limit + late)
    assert opening() == ("address" if late else kind)


def test_the_campaign_can_change_the_limit_of_one_type(signal, opening, campaign):
    signal(MOVE, age=20)
    campaign.later_settings["outreach"]["signal_max_age_days"] = {MOVE: 19}
    campaign.save()
    assert opening() == "address"
    campaign.later_settings["outreach"]["signal_max_age_days"] = {MOVE: 20}
    campaign.save()
    assert opening() == MOVE


@pytest.mark.parametrize("limits", [5, {MOVE: "30"}, {MOVE: -1}, {MOVE: True}, {MOVE: None}])
def test_an_unusable_limit_is_refused(signal, draft_run, campaign, limits):  # noqa: F811
    signal()
    campaign.later_settings["outreach"]["signal_max_age_days"] = limits
    campaign.save()
    with pytest.raises(CommandError, match="signal_max_age_days"):
        draft_run()
    assert Draft.objects.count() == 0


@pytest.mark.parametrize(
    ("kind", "values"),
    [
        (MOVE, {"age": -30}),
        # The day has passed, but the page was read before it: nobody confirmed the move.
        (MOVE, {"age": 5, "checked": 20}),
        (MOVE, {"excerpt": "Der Umzug nach Nürnberg ist für das Frühjahr geplant."}),
        (MOVE, {"excerpt": "Der Umzug nach Nürnberg wurde abgesagt."}),
        (VACANCY, {"excerpt": "HR Manager (m/w/d), Bewerbungsfrist: 01.02.2024"}),
        (VACANCY, {"excerpt": "HR Manager (m/w/d): Die Stelle ist bereits besetzt."}),
    ],
)
def test_planned_cancelled_and_closed_signals_are_not_used(signal, opening, kind, values):
    signal(kind, **values)
    assert opening() == "address"


def test_the_newest_current_signal_wins(signal, opening):
    signal(MOVE, age=900, source_url=f"{LINK}/old")
    signal(MOVE, age=40, source_url=f"{LINK}/current")
    signal(VACANCY, age=3, source_url=f"{LINK}/job")
    signal(MOVE, age=-3, source_url=f"{LINK}/planned")
    assert opening() == VACANCY
    links = {f["source_url"] for d in Draft.objects.filter(step=1) for f in d.provenance[:1]}
    assert links == {f"{LINK}/job"}


def test_a_cancellation_also_stops_an_earlier_report_of_the_move(signal, opening):
    signal(MOVE, age=20, excerpt="Wir haben ein neues Büro in Nürnberg.")
    signal(MOVE, age=2, source_url=f"{LINK}/2", excerpt="Umzug nach Nürnberg abgesagt.")
    assert opening() == "address"


@pytest.mark.parametrize("change", ["deleted", "unverified", "corrected date"])
def test_a_signal_withdrawn_after_the_run_is_not_used(signal, opening, run_command, change):
    row = signal()
    assert opening() == MOVE
    if change == "deleted":
        row.delete()
    elif change == "unverified":
        Evidence.objects.filter(pk=row.pk).update(confidence="reported")
    else:
        Evidence.objects.filter(pk=row.pk).update(event_date=days_ago(900))
    Draft.objects.all().delete()
    run_command("draft_sequences", folder="again")  # The same saved run, without scoring again.
    assert not Draft.objects.filter(body__contains=WORDING[MOVE]).exists()
    assert Draft.objects.count() == 6


def test_without_any_supported_fact_there_is_no_draft(signal, draft_run):  # noqa: F811
    signal(age=900)
    Evidence.objects.filter(field="listed_address").delete()
    text, rows = draft_run()
    assert (rows, Draft.objects.count()) == ([], 0)
    assert "no matching source" in text


def test_an_approved_draft_and_its_evidence_survive_when_the_signal_ages(signal, draft_run):  # noqa: F811
    row = signal()
    draft_run()
    approved = Draft.objects.get(channel="email", step=1)
    approved.review(get_user_model().objects.create_user("reviewer"), approve=True)
    before = list(Draft.objects.order_by("pk").values())
    row.event_date = days_ago(900)
    row.save()
    _, rows = draft_run()
    kept = Draft.objects.filter(pk__in=[d["id"] for d in before])
    assert list(kept.order_by("pk").values()) == before
    # Only the two openings are new. The other four messages never used the signal.
    assert Draft.objects.count() == 8
    assert (rows[0]["status"], len(rows)) == ("pending", 6)
    assert Evidence.objects.filter(pk=row.pk).exists()
