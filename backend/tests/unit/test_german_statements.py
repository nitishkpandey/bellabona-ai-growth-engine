"""The rules against German example sentences, and against a set they were not written for."""

import json
from pathlib import Path

import pytest

from engines.outreach_engine import german

DATA = json.loads(
    (Path(__file__).parent.parent / "data/german_statements.json").read_text(encoding="utf-8")
)


def sentences(part, *names):
    return [pytest.param(text, id=text) for name in names for text in DATA[part][name]]


BOTH = ("examples", "held_out")


def both(name):
    return [pytest.param(text, id=text) for part in BOTH for text in DATA[part].get(name, [])]


@pytest.mark.parametrize("text", sentences("examples", "withdraws"))
def test_a_clear_withdrawal_is_heard_without_the_model(text):
    assert german.withdraws_recording(text)


@pytest.mark.parametrize("text", sentences("examples", "asks_about_recording"))
def test_a_doubt_is_asked_about_and_deletes_nothing_yet(text):
    assert german.doubts_recording(text)
    assert not german.withdraws_recording(text)


@pytest.mark.parametrize("text", sentences("held_out", "objects_to_recording"))
def test_no_objection_is_ever_ignored(text):
    assert german.withdraws_recording(text) or german.doubts_recording(text)


@pytest.mark.parametrize("text", sentences("examples", "not_about_recording"))
def test_other_statements_are_not_about_the_recording(text):
    assert not german.withdraws_recording(text)
    assert not german.doubts_recording(text)


@pytest.mark.parametrize("text", sentences("held_out", "not_about_recording"))
def test_other_statements_never_delete_a_recording(text):
    """Asking once too often is acceptable, deleting is not."""
    assert not german.withdraws_recording(text)


@pytest.mark.parametrize("text", both("refuses"))
def test_a_wish_to_end_the_call_is_heard(text):
    assert german.is_refusal(text)


@pytest.mark.parametrize("text", both("does_not_refuse"))
def test_other_statements_do_not_end_the_call(text):
    assert not german.is_refusal(text)


@pytest.mark.parametrize("text", both("confirms"))
def test_common_ways_to_say_yes(text):
    assert german.confirms(text)


@pytest.mark.parametrize("text", both("does_not_confirm"))
def test_no_yes_without_a_clear_yes(text):
    assert not german.confirms(text)
