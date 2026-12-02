"""O que o agente precisa de uma corretora.

O agente fala só com esta interface. Existem duas implementações:

- `MT5Client` (broker/mt5.py): MetaTrader 5 de verdade, conta demo.
- `ReplayBroker` (broker/replay.py): "replay" de um CSV histórico, candle a
  candle. Serve para ver o agente funcionando no Mac e para os testes.
- `PaperBroker` (broker/paper.py): preços de outra corretora, ordens simuladas.
  É o que as estratégias "sombra" usam.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import pandas as pd


@dataclass
class AccountSummary:
    login: int
    server: str
    name: str
    balance: float
    currency: str
    is_demo: bool


@dataclass
class Position:
    ticket: int
    side: int           # +1 comprado, -1 vendido
    volume: int
    price: float        # preço médio de entrada
    sl: float = 0.0
    tp: float = 0.0


@dataclass
class Fill:
    ticket: int
    price: float
    time: datetime


@dataclass
class ClosedInfo:
    """Como uma posição foi encerrada pela corretora (stop ou alvo na pedra)."""

    time: datetime
    price: float
    reason: str         # "stop", "alvo" ou "corretora"


class Broker(Protocol):
    def account(self) -> AccountSummary: ...

    def now(self) -> datetime:
        """Horário atual no fuso do servidor (o mesmo dos candles)."""

    def candles(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame:
        """Últimos `count` candles JÁ FECHADOS (sem o candle em formação)."""

    def price(self, symbol: str, side: int) -> float:
        """Preço atual para comprar (side=+1, ask) ou vender (side=-1, bid)."""

    def position(self, symbol: str) -> Position | None: ...

    def open_position(self, symbol: str, side: int, volume: int, sl_points: float,
                      tp_points: float | None, comment: str) -> Fill: ...

    def close_position(self, symbol: str, comment: str) -> Fill: ...

    def closed_info(self, ticket: int) -> ClosedInfo | None:
        """Detalhes de uma posição que a própria corretora encerrou (stop/alvo)."""

    def days_to_expiration(self, symbol: str) -> float | None: ...
