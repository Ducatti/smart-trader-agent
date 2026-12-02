"""Corretora "sombra": preços de verdade, ordens de mentira.

Usa outra corretora (o MT5, ao vivo) só como FONTE DE PREÇOS e simula as
operações na memória. Nenhuma ordem é enviada. Assim várias estratégias podem
rodar ao mesmo tempo que a estratégia principal, cada uma com a sua posição
simulada, sem esbarrar no limite de uma posição por ativo da conta.

Simplificações: a ordem é executada no preço atual (compra no ask, venda no
bid) mais a derrapagem configurada; o stop e o alvo são checados no preço
atual e também na máxima/mínima dos candles fechados depois da entrada.
A posição simulada vive só na memória: se o agente for reiniciado com uma
operação sombra aberta, ela é encerrada no diário como "desconhecido".
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from trader_agent.broker.base import AccountSummary, Broker, ClosedInfo, Fill, Position


class PaperBroker:
    def __init__(self, data: Broker, timeframe: str = "M5", slippage_points: float = 0.0):
        self.data = data
        self.timeframe = timeframe
        self.slip = slippage_points
        self._pos: dict[str, Position] = {}
        self._entry_bar: dict[str, pd.Timestamp | None] = {}
        self._closed: dict[int, ClosedInfo] = {}
        self._next_ticket = int(datetime.now().timestamp())

    # --- delegam para a fonte de preços ----------------------------------------
    def account(self) -> AccountSummary:
        return self.data.account()

    def now(self) -> datetime:
        return self.data.now()

    def candles(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame:
        return self.data.candles(symbol, timeframe, count)

    def price(self, symbol: str, side: int) -> float:
        return self.data.price(symbol, side)

    def days_to_expiration(self, symbol: str) -> float | None:
        return self.data.days_to_expiration(symbol)

    # --- simulação ---------------------------------------------------------------
    def _finish(self, symbol: str, price: float, reason: str) -> Fill:
        p = self._pos.pop(symbol)
        now = self.now()
        self._closed[p.ticket] = ClosedInfo(time=now, price=price, reason=reason)
        return Fill(p.ticket, price, now)

    def _check_stops(self, symbol: str) -> None:
        p = self._pos.get(symbol)
        if p is None:
            return
        # 1) candles fechados desde a entrada (pega movimentos entre uma checagem e outra)
        bars = self.data.candles(symbol, self.timeframe, 5)
        since = self._entry_bar.get(symbol)
        if since is not None:
            bars = bars[bars.index > since]
        for t, bar in bars.iterrows():
            hit_sl = p.sl and (bar["low"] <= p.sl if p.side > 0 else bar["high"] >= p.sl)
            hit_tp = p.tp and (bar["high"] >= p.tp if p.side > 0 else bar["low"] <= p.tp)
            if hit_sl:   # pessimista: se o candle tocou stop e alvo, vale o stop
                self._finish(symbol, p.sl - self.slip * p.side, "stop")
                return
            if hit_tp:
                self._finish(symbol, p.tp, "alvo")
                return
            self._entry_bar[symbol] = t
        # 2) preço atual
        px = self.data.price(symbol, -p.side)
        if p.sl and (px <= p.sl if p.side > 0 else px >= p.sl):
            self._finish(symbol, p.sl - self.slip * p.side, "stop")
        elif p.tp and (px >= p.tp if p.side > 0 else px <= p.tp):
            self._finish(symbol, p.tp, "alvo")

    def position(self, symbol: str) -> Position | None:
        self._check_stops(symbol)
        return self._pos.get(symbol)

    def open_position(self, symbol, side, volume, sl_points, tp_points, comment) -> Fill:
        price = self.data.price(symbol, side) + self.slip * side
        ticket = self._next_ticket
        self._next_ticket += 1
        self._pos[symbol] = Position(ticket, side, volume, price, sl=price - sl_points * side,
                                     tp=price + tp_points * side if tp_points else 0.0)
        bars = self.data.candles(symbol, self.timeframe, 1)
        self._entry_bar[symbol] = bars.index[-1] if len(bars) else None
        return Fill(ticket, price, self.now())

    def close_position(self, symbol, comment) -> Fill:
        p = self._pos[symbol]
        return self._finish(symbol, self.data.price(symbol, -p.side) - self.slip * p.side, "agente")

    def closed_info(self, ticket: int) -> ClosedInfo | None:
        return self._closed.get(ticket)
