"""Cruzamento de médias móveis: a estratégia mais clássica para começar.

Ideia: a média móvel "rápida" (poucos candles) reage antes às mudanças de
preço do que a "lenta" (muitos candles).

- Rápida acima da lenta  -> o preço vem subindo -> ficar comprado (+1)
- Rápida abaixo da lenta -> o preço vem caindo  -> ficar vendido (-1)

Ela costuma ganhar em dias de tendência e perder em dias "de lado", quando as
médias se cruzam várias vezes sem o preço sair do lugar.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class MACrossStrategy:
    fast: int = 9
    slow: int = 21
    allow_short: bool = True

    @property
    def name(self) -> str:
        return f"Cruzamento de médias {self.fast}/{self.slow}"

    def indicators(self, candles: pd.DataFrame) -> pd.DataFrame:
        close = candles["close"]
        return pd.DataFrame(
            {
                f"media{self.fast}": close.rolling(self.fast).mean(),
                f"media{self.slow}": close.rolling(self.slow).mean(),
            }
        )

    def signals(self, candles: pd.DataFrame) -> pd.Series:
        ind = self.indicators(candles)
        signal = pd.Series(0, index=candles.index, dtype=int)
        fast, slow = ind.iloc[:, 0], ind.iloc[:, 1]
        signal[fast > slow] = 1
        signal[fast < slow] = -1 if self.allow_short else 0
        signal[slow.isna()] = 0  # sem histórico suficiente ainda
        return signal
