"""The English version of a German message: for reading only, and only while it says the same."""

import re

import pytest

from engines.outreach_engine import sequences
from engines.outreach_engine.personalisation import load_copy
from outreach.models import Draft
from tests.integration.test_saved_order import (  # noqa: F401
    ROLES,
    employers,
    one_day,
    places,
    private_folder,
    rerank,
    researched,
    save,
)

FIELD = re.compile(r"{(\w+)}")


def fields(copy: dict) -> dict[tuple, object]:
    """Where the copy has which blanks, and how many points each list has."""
    found: dict[tuple, object] = {
        ("opener", name): sorted(FIELD.findall(text)) for name, text in copy["openers"].items()
    }
    for name in ("question", "short_question"):
        found["canteen", name] = sorted(FIELD.findall(copy["canteen"][name]))
    for name in ("example", "scale", "size", "range", "as_of"):
        found[name,] = sorted(FIELD.findall(copy[name]))
    found["industry_tips",] = sorted(copy["industry_tips"])
    for persona, texts in copy["personas"].items():
        found |= {(persona, name): text.count("•") for name, text in texts.items()}
    for channel, messages in copy["channels"].items():
        for step, message in enumerate(messages):
            blanks = {name: sorted(FIELD.findall(message[name])) for name in Draft.CONTENT}
            found[channel, step] = (message["timing"], blanks)
    return found


def test_both_languages_have_the_same_messages_and_state_the_same_facts():
    german, english = load_copy(sequences.COPY), load_copy(sequences.ENGLISH)
    assert fields(german) == fields(english)


@pytest.fixture
def drafts(employers, save):  # noqa: F811
    (site,) = employers(1)
    save(researched(site, role="Personalleiterin"))
    rerank(persona="HR")
    return Draft.objects.order_by("channel", "step")


def test_every_message_can_be_read_in_english_with_the_same_facts(drafts):
    assert drafts.count() == 6
    for draft in drafts:
        english = sequences.in_english(draft)
        assert english and draft.result.company_name in english["subject"] + english["body"]
        assert (
            english["body"].startswith("Hello,") and "{" not in english["subject"] + english["body"]
        )
        assert not re.search(r"\b(und|wir|Mittagessen|Guten Tag)\b", str(english))
        assert "Mittagessen" in draft.subject + draft.body or draft.step > 1


def test_a_text_changed_by_hand_has_no_english_version(drafts):
    draft = drafts[0]
    draft.body = draft.body.replace("Guten Tag", "Hallo")
    draft.save()
    assert sequences.in_english(draft) is None


def test_the_page_shows_english_only_on_an_english_page_and_approves_the_german(
    drafts, admin_client
):
    draft = drafts.filter(channel="email").first()
    url = f"/api/v1/outreach/{draft.pk}/"
    shown = admin_client.get(url).json()
    assert shown["draft"]["body"] == draft.body and draft.body.startswith("Guten Tag")
    assert shown["draft"]["translation"] == sequences.in_english(draft)
    assert shown["draft"]["changed"] is False
    assert shown["sequence"][0]["english"].startswith("Lunch at ")
    (row,) = admin_client.get("/api/v1/outreach/").json()["sequences"]
    assert all(item["english"] for item in row["drafts"])
    draft.body += " Neu."
    draft.save()
    shown = admin_client.get(url).json()["draft"]
    assert (shown["translation"], shown["changed"]) == (None, True)
    admin_client.cookies["lang"] = "de"
    german = admin_client.get(url).json()
    assert german["draft"]["translation"] is None and german["sequence"][1]["english"] is None
