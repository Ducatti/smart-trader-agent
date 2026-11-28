"""Candles (barras OHLC): formato padrão do projeto e leitura/gravação em CSV.

Todo o resto do projeto (backtest, estratégia, agente) trabalha com um
DataFrame com estas colunas, indexado pela data/hora do candle:

    open, high, low, close, tick_volume, real_volume

Assim a estratégia não precisa saber se os dados vieram do MT5 ou de um CSV,
e o backtest roda no Mac com arquivos exportados no Windows.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

CANDLE_COLUMNS = ["open", "high", "low", "close", "tick_volume", "real_volume"]


def normalize_candles(df: pd.DataFrame) -> pd.DataFrame:
    """Garante colunas, tipos e ordem cronológica, sem candles duplicados."""
    missing = [c for c in ["open", "high", "low", "close"] if c not in df.columns]
    if missing:
        raise ValueError(f"Colunas obrigatórias ausentes: {missing}")
    df = df.copy()
    for col in ["tick_volume", "real_volume"]:
        if col not in df.columns:
            df[col] = 0
    df = df[CANDLE_COLUMNS]
    df.index = pd.to_datetime(df.index)
    df.index.name = "time"
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def save_candles_csv(df: pd.DataFrame, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    normalize_candles(df).to_csv(path)
    return path


def load_candles_csv(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path, index_col="time", parse_dates=["time"])
    return normalize_candles(df)
