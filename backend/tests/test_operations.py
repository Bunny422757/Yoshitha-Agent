from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.agent_configuration import AgentConfiguration, apply_voice_policy, providers_catalog
from app.billing import CostScenario, project_cost
from app.voice.config import VoiceSettings
from app.voice.dialogue import Dialogue


def test_catalogue_and_voice_policy():
    settings = VoiceSettings(_env_file=None, mode="mock", duration_seconds=180)
    catalogue = {provider["id"]: provider for provider in providers_catalog(settings)}
    assert catalogue["mock"]["active"]
    assert not any(catalogue[name]["active"] for name in ("sarvam", "smallest", "cartesia"))
    with pytest.raises(ValidationError):
        AgentConfiguration(voice_provider="cartesia")
    profile = AgentConfiguration(duration_seconds=30, spending_limit_inr="0.10", pace=1.05,
                                 supported_languages=["hi-IN", "en-IN"], collection=["budget", "location"])
    scoped = apply_voice_policy(settings, profile)
    assert scoped.languages == ("hi-IN", "en-IN") and scoped.duration_seconds == 30
    assert scoped.pace == 1.05 and scoped.session_budget_inr == Decimal("0.1")
    assert settings.duration_seconds == 180
    assert Dialogue("hi-IN", scoped.languages, profile).local_action("हैदराबाद में plot") == "budget"


def test_cost_projection_includes_pulses_and_answer_rate():
    baseline = project_cost(CostScenario(attempts=1000, answer_rate="0.6", connected_seconds=60))
    assert baseline["billable_minutes"] == "600.00"
    assert baseline["variable_cost_per_minute_inr"] == "1.19"
    assert baseline["contribution_margin_percent"] == "40.55"
    assert baseline["all_in_cost_per_minute_inr"] == "1.80"
    stressed = project_cost(CostScenario(attempts=1000, answer_rate="0.25", connected_seconds=31,
                                         tts_characters_per_minute=450, failed_attempt_fee="0.15"))
    assert stressed["billable_minutes"] == "250.00"
    assert stressed["connected_minutes"] == "129.17"
    assert not stressed["meets_variable_cost_target"]
