"""Contexto de mercado no momento de cada decisão.

O diário grava estas informações junto com cada operação. Na etapa 4, é
comparando o contexto das operações que deram certo com as que deram errado
que o agente vai "aprender" (ex.: "perde muito quando o dia abre com gap").

Todas as colunas usam apenas candles até o candle da decisão (sem futuro).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FEATURE_DESCRIPTIONS = {
    "hora": "hora do candle da decisão",
    "minutos_desde_abertura": "minutos desde o primeiro candle do dia",
    "gap_abertura_pts": "abertura do dia menos o fechamento do dia anterior",
    "amplitude_dia_pts": "máxima menos mínima do dia até agora",
    "posicao_na_amplitude": "0 = na mínima do dia, 1 = na máxima do dia",
    "variacao_dia_pts": "fechamento atual menos a abertura do dia",
    "atr14_pts": "tamanho médio dos últimos 14 candles (volatilidade)",
    "dist_media20_pts": "fechamento menos a média dos últimos 20 fechamentos",
    "inclinacao_media20_pts": "quanto a média de 20 andou nos últimos 5 candles",
    "variacao_30min_pts": "fechamento atual menos o de 6 candles atrás",
    "volume_relativo": "volume do candle dividido pela média dos últimos 20",
}


def compute_features(candles: pd.DataFrame) -> pd.DataFrame:
    c = candles
    day = c.index.normalize()
    g = c.groupby(day)

    day_open = g["open"].transform("first")
    prev_close = c["close"].groupby(day).last().shift(1).reindex(day).to_numpy()
    high_so_far = g["high"].cummax()
    low_so_far = g["low"].cummin()
    rng = high_so_far - low_so_far

    prev_c = c["close"].shift(1)
    true_range = pd.concat([c["high"] - c["low"], (c["high"] - prev_c).abs(),
                            (c["low"] - prev_c).abs()], axis=1).max(axis=1)
    ma20 = c["close"].rolling(20).mean()
    vol = c["tick_volume"] if "tick_volume" in c else pd.Series(0, index=c.index)
    vol_avg = vol.rolling(20).mean().replace(0, np.nan)
    first_time = g.apply(lambda x: x.index[0]).reindex(day).to_numpy()

    f = pd.DataFrame(index=c.index)
    f["hora"] = c.index.hour
    f["minutos_desde_abertura"] = ((c.index - pd.DatetimeIndex(first_time)).total_seconds() // 60).astype(int)
    f["gap_abertura_pts"] = day_open.to_numpy() - prev_close
    f["amplitude_dia_pts"] = rng
    f["posicao_na_amplitude"] = ((c["close"] - low_so_far) / rng.replace(0, np.nan)).round(3)
    f["variacao_dia_pts"] = c["close"] - day_open
    f["atr14_pts"] = true_range.rolling(14).mean().round(1)
    f["dist_media20_pts"] = (c["close"] - ma20).round(1)
    f["inclinacao_media20_pts"] = (ma20 - ma20.shift(5)).round(1)
    f["variacao_30min_pts"] = c["close"] - c["close"].shift(6)
    f["volume_relativo"] = (vol / vol_avg).round(2)
    return f


def features_at(candles: pd.DataFrame, when) -> dict:
    """Contexto no candle `when` (ou no último candle antes dele)."""
    f = compute_features(candles)
    row = f.loc[:when].iloc[-1]
    return {k: (None if pd.isna(v) else float(v)) for k, v in row.items()}
