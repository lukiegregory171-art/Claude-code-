import pytest

from modules import cost_guard
from modules.higgsfield import MODELS


def test_estimate_video_cost_seedance():
    expected = 8 * (MODELS["image"]["credit_cost"] + MODELS["video"]["seedance"]["credit_cost"])
    assert cost_guard.estimate_video_cost(num_scenes=8, video_model="seedance") == expected


def test_estimate_video_cost_kling():
    expected = 8 * (MODELS["image"]["credit_cost"] + MODELS["video"]["kling"]["credit_cost"])
    assert cost_guard.estimate_video_cost(num_scenes=8, video_model="kling") == expected


def test_estimate_video_cost_unknown_model_raises():
    with pytest.raises(ValueError):
        cost_guard.estimate_video_cost(video_model="not-a-real-model")


def test_check_budget_passes_within_limit(monkeypatch):
    monkeypatch.setattr(
        cost_guard, "get_env", lambda name, default=None: "10000" if name == "MAX_CREDITS_PER_VIDEO" else default
    )
    cost_guard.check_budget(100, "demo-project")  # should not raise


def test_check_budget_raises_over_limit(monkeypatch):
    monkeypatch.setattr(
        cost_guard, "get_env", lambda name, default=None: "50" if name == "MAX_CREDITS_PER_VIDEO" else default
    )
    with pytest.raises(cost_guard.CreditLimitExceededError):
        cost_guard.check_budget(100, "demo-project")


def test_check_budget_requires_env_set(monkeypatch):
    monkeypatch.setattr(cost_guard, "get_env", lambda name, default=None: default)
    with pytest.raises(EnvironmentError):
        cost_guard.check_budget(100, "demo-project")


def test_check_budget_rejects_non_positive(monkeypatch):
    monkeypatch.setattr(
        cost_guard, "get_env", lambda name, default=None: "0" if name == "MAX_CREDITS_PER_VIDEO" else default
    )
    with pytest.raises(EnvironmentError):
        cost_guard.check_budget(1, "demo-project")
