"""Reversão à média do dia.

Ideia: quando o preço se afasta MUITO do preço médio do próprio dia, é comum
ele voltar pelo menos em parte. A estratégia aposta nessa volta.

- "Preço médio do dia": média, desde a abertura, do preço típico de cada
  candle (máxima + mínima + fechamento, dividido por 3).
- "Esticão": distância do fechamento até essa média, medida em ATRs. O ATR é
  o quanto um candle costuma andar; medir assim ajusta a régua aos dias mais
  e menos agitados.

Regras:
- Esticão <= -N (preço muito ABAIXO da média do dia) -> comprado (+1)
- Esticão >= +N (preço muito ACIMA da média do dia)  -> vendido (-1)
- A posição vale até o preço cruzar a média do dia, quando o sinal volta a 0.
- Nos primeiros candles do dia a média ainda é instável: fica fora.

É o oposto do cruzamento de médias: ela opera CONTRA o movimento recente. Por
isso costuma ir mal em dias de tendência forte, quando o preço estica e não
volta. O stop é o que limita esse prejuízo.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class DayReversionStrategy:
    stretch_atr: float = 5.0   # esticão mínimo para entrar, em ATRs
    wait_candles: int = 6      # candles de espera depois da abertura
    atr_period: int = 14
    allow_short: bool = True

    @property
    def name(self) -> str:
        return f"Reversão à média do dia ({self.stretch_atr:g} ATRs)"

    def indicators(self, candles: pd.DataFrame) -> pd.DataFrame:
        close = candles["close"]
        day = candles.index.normalize()
        typical = (candles["high"] + candles["low"] + close) / 3
        day_mean = typical.groupby(day).expanding().mean().droplevel(0)
        prev = close.shift()
        true_range = pd.concat([candles["high"] - candles["low"],
                                (candles["high"] - prev).abs(),
                                (candles["low"] - prev).abs()], axis=1).max(axis=1)
        atr = true_range.rolling(self.atr_period).mean()
        stretch = (close - day_mean) / atr
        stretch[close.groupby(day).cumcount() < self.wait_candles] = np.nan
        return pd.DataFrame({"media_dia": day_mean, "atr": atr, "esticao": stretch})

    def signals(self, candles: pd.DataFrame) -> pd.Series:
        z = self.indicators(candles)["esticao"]
        k = self.stretch_atr
        raw = pd.Series(np.nan, index=candles.index)
        raw[z <= -k] = 1
        raw[z >= k] = -1 if self.allow_short else 0
        crossed_mean = (np.sign(z) != np.sign(z.shift())) & (z.abs() < k)
        raw[crossed_mean] = 0
        raw[z.isna()] = 0
        # mantém a posição até cruzar a média; cada dia começa do zero
        return raw.groupby(candles.index.normalize()).ffill().fillna(0).astype(int)
