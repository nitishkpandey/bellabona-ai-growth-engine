"""Findings of the independent reviews of 28 December 2026: consent and the recording."""

import errno
import shutil
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from engines.outreach_engine import german, voice
from outreach import voice_audio
from tests.integration.test_voice_calls import private_folder, talk  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "text",
    [
        "Ja, lassen Sie das bitte.",
        "Ja, das können Sie lassen.",
        "Ja, lassen Sie die Aufnahme.",
    ],
)
def test_please_stop_that_is_no_permission(text):
    assert not german.agrees_to_recording(text)


def test_a_plain_permission_still_counts():
    for text in ("Ja, Sie dürfen weiter aufnehmen.", "Ja, gerne.", "Ja, nehmen Sie ruhig auf."):
        assert german.agrees_to_recording(text), text


@pytest.mark.parametrize(
    "text",
    [
        "Guten Tag, bitte nicht aufnehmen.",
        "Vor dem Termin: bitte nicht aufnehmen.",
        "Ich will nicht aufgenommen werden, dafür habe ich keine Zeit.",
        "Löschen Sie meine Daten, ich bin kein Kunde.",
        "Na gut, die Aufnahme ist mir aber unangenehm.",
        "Ja, die Aufnahme stört mich.",
        "Ja, ehrlich gesagt ist mir die Aufzeichnung unangenehm.",
        "Kein Problem, aber was passiert mit der Aufnahme?",
    ],
)
def test_neither_politeness_nor_a_business_word_hides_an_objection(text):
    assert german.withdraws_recording(text) or german.doubts_recording(text)


@pytest.mark.parametrize(
    "text",
    [
        "Bitte rufen Sie hier nicht wieder an.",
        "Rufen Sie uns bitte nicht an.",
        "Wir haben kein Interesse an Ihrem Angebot, aber trotzdem gerne einen schönen Tag noch.",
    ],
)
def test_a_plain_refusal_ends_the_call(text):
    assert german.is_refusal(text)


def record(call):
    folder = voice.recording_folder(call)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "test.wav").write_bytes(b"synthetic")
    return folder


def test_a_refusal_with_a_doubt_about_the_recording_deletes_it(talk):  # noqa: F811
    talk.agree()
    folder = record(talk.call)
    talk.say("Lassen Sie mich in Ruhe. Wird das etwa aufgezeichnet?", None)
    assert talk.call.outcome == "consent_withdrawn"
    assert not folder.exists()


def test_yes_my_boss_decides_is_not_a_yes(talk):  # noqa: F811
    talk.agree()
    talk.say("Rund neunzig.", attendance=90)
    talk.say("Wir bestellen meistens etwas.", lunch="delivery")
    talk.say("Ja, das entscheidet mein Chef.", decides="no")
    assert talk.call.state["decides"] == "no"


def test_an_unanswered_question_about_the_recording_deletes_it_later(talk):  # noqa: F811
    """The agent promised to delete without a clear yes, also if the browser was just closed."""
    talk.agree()
    folder = record(talk.call)
    talk.say("Was passiert mit der Aufnahme?", None)
    voice.withdraw_unanswered()
    assert folder.exists()  # The person may still be answering.
    long_ago = timezone.now() - timedelta(hours=2)
    type(talk.call).objects.filter(pk=talk.call.pk).update(consent_at=long_ago)
    voice.withdraw_unanswered()
    talk.call.refresh_from_db()
    assert (talk.call.outcome, folder.exists()) == ("consent_withdrawn", False)


def test_a_finished_recording_can_be_deleted_later(talk, admin_client):  # noqa: F811
    talk.agree()
    folder = record(talk.call)
    voice.stop_call(talk.call)
    entry = reverse("admin:outreach_voicecall_change", args=[talk.call.pk])
    address = reverse("admin:outreach_voicecall_talk", args=[talk.call.pk])
    assert address in admin_client.get(entry).content.decode()
    assert 'id="delete"' in admin_client.get(address).content.decode()
    admin_client.post(f"{address}stop/", {"delete": "yes"})
    assert not folder.exists()
    assert 'id="delete"' not in admin_client.get(address).content.decode()


def test_a_file_written_during_the_deletion_does_not_stop_it(talk, monkeypatch):  # noqa: F811
    folder, real, tries = record(talk.call), shutil.rmtree, []

    def busy(path):
        tries.append(path)
        if len(tries) == 1:
            raise OSError(errno.ENOTEMPTY, "Directory not empty")
        real(path)

    monkeypatch.setattr(voice.shutil, "rmtree", busy)
    voice.delete_recording(talk.call)
    assert not folder.exists()


def test_a_deletion_while_the_call_starts_leaves_no_recording(talk, monkeypatch):  # noqa: F811
    agree = voice.answer_consent

    def deleted_meanwhile(call, agreed):
        reply = agree(call, agreed)
        voice.withdraw(call)  # A second request, before the folder exists.
        return reply

    monkeypatch.setattr(voice, "answer_consent", deleted_meanwhile)
    monkeypatch.setattr(voice_audio.speech, "say", lambda text, path, language: path.touch())
    voice_audio.start(talk.call, True)
    talk.call.refresh_from_db()
    assert talk.call.outcome == "consent_withdrawn"
    assert not voice.recording_folder(talk.call).exists()
