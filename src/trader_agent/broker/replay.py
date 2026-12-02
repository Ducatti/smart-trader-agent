"""Corretora de mentira que "reproduz" um CSV histórico, candle a candle.

Serve para rodar o agente de verdade (o mesmo código que roda na conta demo)
no Mac, sem MT5, e para os testes automáticos.

Como funciona: existe sempre um candle "em formação" (índice `i`). O agente vê
só os candles anteriores, já fechados. Ordens são executadas no preço de
abertura do candle em formação. Ao avançar (`advance`), o stop e o alvo são
checados dentro do candle que acabou de terminar, como numa corretora real.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from trader_agent.broker.base import AccountSummary, ClosedInfo, Fill, Position


class ReplayBroker:
    def __init__(self, candles: pd.DataFrame, slippage_points: float = 0.0,
                 start_index: int = 1):
        self.df = candles
        self.slip = slippage_points
        self.i = start_index
        self._pos: Position | None = None
        self._next_ticket = 1
        self._closed: dict[int, ClosedInfo] = {}

    # --- controle do replay ---------------------------------------------------
    @property
    def finished(self) -> bool:
        return self.i >= len(self.df)

    def advance(self) -> None:
        """Termina o candle atual (checando stop/alvo) e começa o próximo."""
        bar = self.df.iloc[self.i]
        p = self._pos
        if p:
            hit_sl = p.sl and (bar["low"] <= p.sl if p.side > 0 else bar["high"] >= p.sl)
            hit_tp = p.tp and (bar["high"] >= p.tp if p.side > 0 else bar["low"] <= p.tp)
            if hit_sl:
                self._finish(p.sl - self.slip * p.side, "stop")
            elif hit_tp:
                self._finish(p.tp, "alvo")
        self.i += 1

    def _finish(self, price: float, reason: str) -> Fill:
        p = self._pos
        t = self.df.index[min(self.i, len(self.df) - 1)]
        self._closed[p.ticket] = ClosedInfo(time=t, price=price, reason=reason)
        self._pos = None
        return Fill(p.ticket, price, t)

    # --- interface Broker ----------------------------------------------------
    def account(self) -> AccountSummary:
        return AccountSummary(0, "replay", "Replay", 100_000.0, "BRL", True)

    def now(self) -> datetime:
        return self.df.index[self.i].to_pydatetime()

    def candles(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame:
        return self.df.iloc[max(0, self.i - count):self.i]

    def price(self, symbol: str, side: int) -> float:
        return float(self.df["open"].iloc[self.i])

    def position(self, symbol: str) -> Position | None:
        return self._pos

    def open_position(self, symbol, side, volume, sl_points, tp_points, comment) -> Fill:
        price = self.df["open"].iloc[self.i] + self.slip * side
        ticket = self._next_ticket
        self._next_ticket += 1
        self._pos = Position(ticket, side, volume, price,
                             sl=price - sl_points * side,
                             tp=price + tp_points * side if tp_points else 0.0)
        return Fill(ticket, price, self.now())

    def close_position(self, symbol, comment) -> Fill:
        p = self._pos
        price = self.df["open"].iloc[self.i] - self.slip * p.side
        return self._finish(price, "agente")

    def closed_info(self, ticket: int) -> ClosedInfo | None:
        return self._closed.get(ticket)

    def days_to_expiration(self, symbol: str) -> float | None:
        return None
