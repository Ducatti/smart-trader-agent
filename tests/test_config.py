from pathlib import Path

import pytest
from pydantic import ValidationError

from trader_agent.config import AgentConfig, load_config

EXAMPLE = Path(__file__).parent.parent / "config" / "config.example.yaml"


def test_example_config_loads():
    cfg = load_config(EXAMPLE)
    assert cfg.symbol == "WIN$"
    assert cfg.risk.max_contracts == 1
    assert cfg.point_value_brl == 0.20


def test_invalid_hours_rejected():
    with pytest.raises(ValidationError):
        AgentConfig.model_validate(
            {"risk": {"trading_start": "17:00", "trading_end": "09:00"}}
        )


def test_password_from_env(monkeypatch):
    cfg = AgentConfig()
    monkeypatch.setenv("MT5_PASSWORD", "segredo")
    assert cfg.mt5.resolved_password() == "segredo"
