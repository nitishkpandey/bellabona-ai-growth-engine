"""Office news counts only if the office is the employer's own and was not closed."""

from datetime import date

import pytest

from engines.lead_engine.signals import MOVE, judged_signals, signal_age_limits, why_not_current

TODAY = date(2026, 12, 30)
CLOSED = [
    "Unser neuer Standort in Nürnberg wurde am 1.12.2026 geschlossen.",
    "Das neue Büro in Nürnberg wurde am 1.12.2026 wieder geschlossen.",
    "Am 1.12.2026 haben wir unsere neue Niederlassung in Nürnberg aufgegeben.",
    "Schließung der neuen Niederlassung in Nürnberg am 1.12.2026.",
]
CUSTOMERS = [
    "Unser Kunde hat am 1.12.2026 ein neues Büro in Nürnberg eröffnet.",
    "Unser Kunde Muster GmbH hat am 1.12.2026 seinen neuen Standort in Nürnberg eröffnet.",
    "Für unseren Kunden haben wir am 1.12.2026 das neue Büro in Nürnberg eingerichtet.",
    "Am 1.12.2026 wurde das neue Büro unseres Kunden in Nürnberg eröffnet.",
    "Einer unserer Kunden hat am 1.12.2026 ein neues Büro in Nürnberg eröffnet.",
    "Unsere Mandantin ist am 1.12.2026 in ein neues Büro in Nürnberg umgezogen.",
    "Unser Partner hat am 1.12.2026 eine neue Niederlassung in Nürnberg eröffnet.",
]
THEIR_OWN = [
    "Am 1.12.2026 haben wir unser neues Büro in Nürnberg eröffnet.",
    "Für unsere Kunden haben wir am 1.12.2026 ein neues Büro in Nürnberg eröffnet.",
    "Am 1.12.2026 haben wir mit unseren Kunden unser neues Büro in Nürnberg eröffnet.",
    "Wir haben den alten Standort geschlossen und am 1.12.2026 unser Büro in Nürnberg eröffnet.",
    "Unser Umzug in Nürnberg am 1.12.2026 ist abgeschlossen.",
    "Unser Partner Max und das Team haben am 1.12.2026 unser neues Büro in Nürnberg bezogen.",
    "Wegen des Umzugs in das neue Büro in Nürnberg am 1.12.2026 blieb das Telefon geschlossen.",
    "Am 1.12.2026 wurde unser neuer Standort in Nürnberg eröffnet, der alte wurde geschlossen.",
    "Nach dem Umzug in unser neues Büro in Nürnberg am 1.12.2026 besuchte uns unser Kunde Muster.",
]


def _reasons(text):
    found = judged_signals(text, "Nürnberg", "news", TODAY, signal_age_limits({}))
    assert found, text
    return [signal.reason for signal in found]


@pytest.mark.parametrize("text", CLOSED)
def test_a_closed_office_is_no_opening(text):
    assert _reasons(text) == ["cancelled"]


@pytest.mark.parametrize("text", CUSTOMERS)
def test_the_office_of_a_customer_is_not_the_employers(text):
    assert _reasons(text) == ["another company"]


@pytest.mark.parametrize("text", THEIR_OWN)
def test_the_employers_own_move_still_counts(text):
    assert _reasons(text) == [""]


def test_words_already_on_file_are_judged_the_same_way():
    assert why_not_current(MOVE, CLOSED[0], TODAY) == "cancelled"
    assert why_not_current(MOVE, CUSTOMERS[0], TODAY) == "another company"
    assert why_not_current(MOVE, THEIR_OWN[0], TODAY) == ""
