import pandas as pd
import pytest

from trader_agent.cli import main
from trader_agent.data import CANDLE_COLUMNS, load_candles_csv, normalize_candles, save_candles_csv


def _sample() -> pd.DataFrame:
    idx = pd.to_datetime(["2026-11-27 09:10", "2026-11-27 09:05", "2026-11-27 09:05"])
    return pd.DataFrame(
        {"open": [1, 2, 3], "high": [5, 6, 7], "low": [0, 1, 2], "close": [4, 5, 6]},
        index=idx,
    )


def test_normalize_sorts_dedupes_and_fills():
    df = normalize_candles(_sample())
    assert list(df.columns) == CANDLE_COLUMNS
    assert df.index.is_monotonic_increasing
    assert len(df) == 2
    assert df.iloc[0]["open"] == 3  # mantém o último duplicado


def test_missing_columns_rejected():
    with pytest.raises(ValueError):
        normalize_candles(pd.DataFrame({"open": [1]}))


def test_csv_roundtrip_and_summary(tmp_path, capsys):
    path = save_candles_csv(_sample(), tmp_path / "win.csv")
    df = load_candles_csv(path)
    assert len(df) == 2
    assert main(["summary", str(path)]) == 0
    assert "Candles: 2" in capsys.readouterr().out
