"""Estratégias de trading.

Uma estratégia recebe os candles e devolve, para cada candle, a posição que
ela gostaria de ter depois do FECHAMENTO daquele candle:

    +1 = comprado, -1 = vendido, 0 = fora do mercado

Quem decide se a ordem é executada (horário, limites de risco, stop) é o
motor de backtest e, depois, o agente. A estratégia só dá a opinião.
"""

from trader_agent.strategy.ma_cross import MACrossStrategy
from trader_agent.strategy.opening_range import OpeningRangeStrategy

__all__ = ["MACrossStrategy", "OpeningRangeStrategy", "build_strategy"]


def build_strategy(cfg):
    """Cria a estratégia escolhida em `strategy.name` no config."""
    if cfg.name == "ma_cross":
        return MACrossStrategy(cfg.fast, cfg.slow, cfg.allow_short)
    if cfg.name == "opening_range":
        return OpeningRangeStrategy(cfg.opening_minutes, allow_short=cfg.allow_short)
    raise ValueError(f"Estratégia desconhecida: {cfg.name}")
