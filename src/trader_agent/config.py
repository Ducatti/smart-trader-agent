"""Leitura e validação do arquivo de configuração (YAML)."""

from __future__ import annotations

import os
from datetime import time
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

Timeframe = Literal["M1", "M5", "M15", "M30", "H1", "D1"]


class MT5Config(BaseModel):
    terminal_path: str = ""
    login: int | None = None
    password: str = ""
    server: str = ""

    def resolved_password(self) -> str:
        """A senha pode vir da variável de ambiente MT5_PASSWORD."""
        return os.environ.get("MT5_PASSWORD", self.password)


class RiskConfig(BaseModel):
    max_contracts: int = Field(1, ge=1)
    max_loss_per_trade_points: float = Field(150, gt=0)
    daily_loss_limit_brl: float = Field(100.0, gt=0)
    max_trades_per_day: int = Field(5, ge=1)
    trading_start: time = time(9, 15)
    trading_end: time = time(17, 0)
    close_all_at: time = time(17, 50)

    @model_validator(mode="after")
    def _check_hours(self) -> "RiskConfig":
        if not (self.trading_start < self.trading_end <= self.close_all_at):
            raise ValueError(
                "Horários inválidos: é preciso trading_start < trading_end <= close_all_at"
            )
        return self


class CostsConfig(BaseModel):
    """Custos usados no backtest. Valores aproximados: confira na sua corretora e na B3."""

    per_contract_per_side_brl: float = Field(0.30, ge=0)
    slippage_points: float = Field(5, ge=0)


class StrategyConfig(BaseModel):
    """Estratégia escolhida e seus parâmetros."""

    name: Literal["ma_cross", "opening_range"] = "ma_cross"
    # cruzamento de médias
    fast: int = Field(9, ge=1)
    slow: int = Field(21, ge=2)
    # rompimento da abertura
    opening_minutes: int = Field(15, ge=5)
    # comuns
    allow_short: bool = True
    take_profit_points: float | None = Field(None, gt=0)

    @model_validator(mode="after")
    def _check_periods(self) -> "StrategyConfig":
        if self.fast >= self.slow:
            raise ValueError("A média rápida (fast) precisa ser menor que a lenta (slow)")
        return self


class AgentConfig(BaseModel):
    mt5: MT5Config = MT5Config()
    symbol: str = "WIN$"
    trade_symbol: str = ""   # contrato vigente usado pelo agente, ex.: "WINZ26"
    timeframe: Timeframe = "M5"
    risk: RiskConfig = RiskConfig()
    point_value_brl: float = Field(0.20, gt=0)
    costs: CostsConfig = CostsConfig()
    strategy: StrategyConfig = StrategyConfig()


def load_config(path: str | Path) -> AgentConfig:
    """Carrega o YAML e devolve a configuração validada."""
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return AgentConfig.model_validate(data)
