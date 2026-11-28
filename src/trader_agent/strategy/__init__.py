"""Estratégias de trading.

Uma estratégia recebe os candles e devolve, para cada candle, a posição que
ela gostaria de ter depois do FECHAMENTO daquele candle:

    +1 = comprado, -1 = vendido, 0 = fora do mercado

Quem decide se a ordem é executada (horário, limites de risco, stop) é o
motor de backtest e, depois, o agente. A estratégia só dá a opinião.
"""

from trader_agent.strategy.ma_cross import MACrossStrategy

__all__ = ["MACrossStrategy"]
