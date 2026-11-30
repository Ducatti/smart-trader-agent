"""Rompimento da faixa de abertura (Opening Range Breakout).

Ideia: os primeiros minutos do pregão definem uma "faixa" (a máxima e a mínima
da abertura). Quando o preço fecha um candle ACIMA da máxima dessa faixa, é
sinal de que os compradores venceram a disputa da abertura e o dia pode ser de
alta. Abaixo da mínima, o contrário.

- Fecha acima da máxima da faixa -> comprado (+1)
- Fecha abaixo da mínima da faixa -> vendido (-1)
- Antes da faixa estar formada -> fora (0)

A posição fica valendo até o fim do dia ou até romper o outro lado. O motor de
backtest cuida de stop, alvo, horário e limites diários.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

import numpy as np
import pandas as pd


@dataclass
class OpeningRangeStrategy:
    minutes: int = 15             # duração da faixa de abertura
    session_start: time = time(9, 0)
    allow_short: bool = True

    @property
    def name(self) -> str:
        return f"Rompimento da abertura ({self.minutes} min)"

    def indicators(self, candles: pd.DataFrame) -> pd.DataFrame:
        day = candles.index.normalize()
        start = day + pd.Timedelta(hours=self.session_start.hour, minutes=self.session_start.minute)
        in_range = (candles.index >= start) & (candles.index < start + pd.Timedelta(minutes=self.minutes))
        highs = candles["high"].where(in_range)
        lows = candles["low"].where(in_range)
        range_high = highs.groupby(day).transform("max")
        range_low = lows.groupby(day).transform("min")
        formed = pd.Series(~in_range & (candles.index >= start), index=candles.index)
        return pd.DataFrame({"range_high": range_high, "range_low": range_low, "formed": formed})

    def signals(self, candles: pd.DataFrame) -> pd.Series:
        ind = self.indicators(candles)
        close = candles["close"]
        raw = pd.Series(np.nan, index=candles.index)
        valid = ind["formed"] & ind["range_high"].notna()
        raw[valid & (close > ind["range_high"])] = 1
        raw[valid & (close < ind["range_low"])] = -1 if self.allow_short else 0
        raw[~ind["formed"]] = 0
        # mantém o último rompimento até o fim do dia
        signal = raw.groupby(candles.index.normalize()).ffill().fillna(0).astype(int)
        return signal
