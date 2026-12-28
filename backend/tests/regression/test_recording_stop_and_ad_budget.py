"""A stop request ends the recording without a model, and the ad budget is the lowest that works."""

import json
from pathlib import Path

import pytest

from engines.outreach_engine import voice
from outreach.models import SimulatedBooking
from planning.economics import Model
from tests.integration.test_voice_calls import private_folder, talk  # noqa: F401


@pytest.mark.django_db
@pytest.mark.parametrize(
    "phrase",
    [
        "Ich widerspreche der Aufzeichnung.",
        "Ich verbiete die Aufnahme.",
        "Bitte unterbrechen Sie die Aufnahme.",
        "Ich möchte nicht aufgezeichnet werden.",
    ],
)
def test_stop_recording_without_model(talk, phrase):  # noqa: F811
    talk.agree()
    folder = voice.recording_folder(talk.call)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "test.wav").write_bytes(b"synthetic")
    talk.say(phrase, None)
    talk.call.refresh_from_db()
    assert (talk.call.outcome, folder.exists()) == ("consent_withdrawn", False)
    assert not SimulatedBooking.objects.filter(call=talk.call).exists()


def test_target_budget_is_the_first_feasible_euro():
    data = json.loads(Path("planning/assumptions.json").read_text())
    model = Model(data, data["markets"][0])
    for scenario in ("conservative", "base", "optimistic"):
        forecast = model.forecast(scenario)
        route = model.route(scenario)
        print(
            scenario,
            forecast.costs.total(),
            forecast.companies,
            route.most,
            route.ad_budget,
            route.forecast.costs.total(),
        )
        if route.ad_budget is None:
            assert route.most < model.target
        else:
            assert model.forecast(scenario, route.ad_budget - 1).companies < model.target
            assert route.forecast.companies >= model.target
            assert all(c.stages[0].volume <= c.limit for c in route.forecast.channels)
