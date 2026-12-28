"""Offline publication-date checks for backend/tests/regression."""

from datetime import date

import pytest

from crm.signals import MOVE
from engines.lead_engine.signals import judged_signals


def opening(prefix):
    text = f"{prefix} haben wir unser neues Büro in Nürnberg eröffnet."
    [result] = judged_signals(
        text, "Nürnberg", "news", date(2026, 12, 27), {MOVE: 180}, date(2026, 12, 15)
    )
    return result


@pytest.mark.parametrize("prefix", ["Im Januar", "Am 31. Februar", "Im Januar 2026"])
def test_publication_cannot_refresh_an_old_or_invalid_move(prefix):
    assert opening(prefix).reason


def test_exact_date_is_retained():
    signal = opening("Am 2. Dezember 2026")
    assert not signal.reason
    assert signal.event_date == date(2026, 12, 2)


def test_article_only_is_not_an_exact_event():
    signal = opening("In Nürnberg")
    assert signal.event_date is None
    assert signal.reported_on == date(2026, 12, 15)
