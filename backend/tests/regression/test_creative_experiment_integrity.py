"""Independent checks for the experiment workflow."""

import json

import pytest
from django.core.management import CommandError

from creative.models import CreativeVersion
from engines.creative_engine import feedback

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("edit", [False, True])
def test_first_registration_checks_rendered_hook(edit, settings, tmp_path, campaign, run_command):
    settings.VAR_DIR = tmp_path
    source = settings.BASE_DIR / "creative/briefs/launch.json"
    story = json.loads(source.read_text())["stories"][0]
    story["creatives"] = story["creatives"][:1]
    path = tmp_path / "input.json"
    path.write_text(json.dumps(story))
    run_command("make_creatives", str(path), output="one")
    if edit:
        saved = tmp_path / "creatives/one/brief.json"
        story["hook"] = "Was essen wir am Montag?"
        saved.write_text(json.dumps(story))
        with pytest.raises(CommandError):
            run_command("register_creatives", "one")
        assert not CreativeVersion.objects.exists()
    else:
        run_command("register_creatives", "one")
        run_command("register_creatives", "one")
        assert CreativeVersion.objects.count() == 1


@pytest.mark.parametrize("minimum", [{}, {"impressions": 1}])
def test_zero_denominator_is_safe(tmp_path, minimum):
    rules = feedback.load_settings()
    rules["minimum"] = minimum
    rules["primary_metric"] = "click_to_lead_rate"
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(rules))
    try:
        rules = feedback.load_settings(path)
    except feedback.SettingsProblem:
        return
    ads = [
        feedback.Performance(key, key, key, "hr", "static", "meta", (), 6000, 0, 0, 0, 0)
        for key in ("first", "second")
    ]
    assert all(row["comparison"] is None for row in feedback.recommend(ads, rules))
