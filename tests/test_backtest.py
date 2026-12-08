import numpy as np
import pandas as pd
import pytest

from trader_agent.backtest import run_backtest
from trader_agent.cli import main
from trader_agent.config import AgentConfig
from trader_agent.data import save_candles_csv
from trader_agent.strategy import MACrossStrategy


def make_candles(bars, day="2026-11-27", start="10:00", freq="5min"):
    """bars: lista de (open, high, low, close)."""
    idx = pd.date_range(f"{day} {start}", periods=len(bars), freq=freq)
    return pd.DataFrame(bars, columns=["open", "high", "low", "close"], index=idx)


def flat(price, n):
    return [(price, price, price, price)] * n


def cfg(**risk):
    c = AgentConfig()
    c.costs.per_contract_per_side_brl = 0.0
    c.costs.slippage_points = 0.0
    for k, v in risk.items():
        setattr(c.risk, k, v)
    return c


def test_signal_executes_on_next_open_no_lookahead():
    candles = make_candles([(100, 100, 100, 100), (110, 120, 110, 120), (130, 130, 130, 130),
                            (130, 130, 130, 130)])
    signals = pd.Series([1, 0, 0, 0], index=candles.index)
    res = run_backtest(candles, signals, cfg())
    t = res.trades.iloc[0]
    assert t["entry_time"] == candles.index[1]  # sinal no candle 0 -> entra no 1
    assert t["entry_price"] == 110                # abertura do candle 1, não o fechamento do 0
    assert t["exit_reason"] == "sinal"
    assert t["points"] == 20                      # sai na abertura do candle 2 (130)


def test_stop_loss_is_hit_and_no_immediate_reentry():
    candles = make_candles(flat(1000, 2) + [(1000, 1000, 800, 850)] + flat(850, 5))
    signals = pd.Series(1, index=candles.index)
    res = run_backtest(candles, signals, cfg(max_loss_per_trade_points=150))
    assert len(res.trades) == 1                   # não reentra com o mesmo sinal
    t = res.trades.iloc[0]
    assert t["exit_reason"] == "stop"
    assert t["points"] == -150
    assert t["pnl_brl"] == pytest.approx(-150 * 0.20)


def test_costs_and_slippage_are_charged():
    candles = make_candles(flat(1000, 6))
    signals = pd.Series([1, 1, 0, 0, 0, 0], index=candles.index)
    c = cfg()
    c.costs.per_contract_per_side_brl = 0.5
    c.costs.slippage_points = 5
    t = run_backtest(candles, signals, c).trades.iloc[0]
    assert t["points"] == -10                     # 5 pts na entrada + 5 na saída
    assert t["pnl_brl"] == pytest.approx(-10 * 0.20 - 1.0)


def test_position_closed_at_end_of_day():
    day1 = make_candles([(100, 100, 100, 100), (100, 105, 100, 105), (105, 110, 105, 110)])
    day2 = make_candles(flat(200, 3), day="2026-11-30")
    candles = pd.concat([day1, day2])
    signals = pd.Series(1, index=candles.index)
    res = run_backtest(candles, signals, cfg())
    t = res.trades.iloc[0]
    assert t["exit_reason"] == "fim do dia"
    assert t["exit_price"] == 110                 # não leva o gap de 110 -> 200 para o dia seguinte


def test_no_entries_outside_trading_hours():
    candles = make_candles(flat(100, 6), start="17:20")
    signals = pd.Series(1, index=candles.index)
    res = run_backtest(candles, signals, cfg())
    assert res.trades.empty                       # trading_end padrão é 17:00


def test_daily_loss_limit_blocks_new_entries():
    bars = []
    for _ in range(4):  # quatro quedas de 200 pontos, sinal alternando
        bars += flat(1000, 2) + [(1000, 1000, 800, 800)]
    candles = make_candles(bars)
    signals = pd.Series(np.tile([0, 1, 1], 4), index=candles.index)
    c = cfg(max_loss_per_trade_points=150, daily_loss_limit_brl=50, max_trades_per_day=10)
    res = run_backtest(candles, signals, c)
    assert len(res.trades) == 2                   # 2 x R$ 30 = R$ 60 >= R$ 50 -> para no dia
    assert bool(res.daily["hit_daily_limit"].iloc[0])


def test_ma_cross_signals():
    close = [10] * 5 + [20] * 5
    candles = make_candles([(x, x, x, x) for x in close])
    s = MACrossStrategy(fast=2, slow=4).signals(candles)
    assert s.iloc[:3].eq(0).all()                 # sem histórico suficiente
    assert s.iloc[6] == 1                         # rápida (20) acima da lenta (17,5)
    assert s.iloc[-1] == 0                        # médias iguais: sem posição


def test_backtest_cli(tmp_path, capsys):
    rng = np.random.default_rng(0)
    idx = pd.date_range("2026-11-24 09:00", "2026-11-27 18:00", freq="5min")
    idx = idx[(idx.time >= pd.Timestamp("09:00").time()) & (idx.time <= pd.Timestamp("18:00").time())]
    close = 170000 + np.cumsum(rng.normal(0, 40, len(idx))).round(-1)
    df = pd.DataFrame({"open": close, "high": close + 30, "low": close - 30, "close": close}, index=idx)
    path = save_candles_csv(df, tmp_path / "win.csv")
    out = tmp_path / "trades.csv"
    assert main(["backtest", str(path), "--config", str(tmp_path / "nao-existe.yaml"),
                 "--fast", "5", "--slow", "20", "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "Resultado total" in text
    assert out.exists()


def test_opening_range_signals():
    from trader_agent.strategy import OpeningRangeStrategy

    bars = [(100, 110, 95, 105), (105, 108, 100, 102), (102, 109, 101, 108),  # faixa 95-110
            (108, 112, 107, 111),   # fecha acima de 110 -> compra
            (111, 111, 100, 104),   # volta para dentro: mantém a compra
            (104, 104, 90, 92)]     # fecha abaixo de 95 -> vende
    candles = make_candles(bars, start="09:00")
    s = OpeningRangeStrategy(minutes=15).signals(candles)
    assert s.tolist() == [0, 0, 0, 1, 1, -1]


def test_opening_range_resets_each_day():
    from trader_agent.strategy import OpeningRangeStrategy

    day1 = make_candles([(100, 110, 95, 105)] * 3 + [(110, 120, 110, 120)], start="09:00")
    day2 = make_candles([(100, 110, 95, 105)] * 4, day="2026-11-30", start="09:00")
    s = OpeningRangeStrategy(minutes=15).signals(pd.concat([day1, day2]))
    assert s.tolist() == [0, 0, 0, 1, 0, 0, 0, 0]


def test_day_reversion_signals():
    from trader_agent.strategy import DayReversionStrategy

    # dia calmo em 1000, depois um tombo forte e a volta para a média
    prices = [1000.0] * 20 + [900.0, 880.0, 900.0, 950.0, 1000.0, 1000.0]
    idx = pd.date_range("2026-11-27 09:00", periods=len(prices), freq="5min")
    df = pd.DataFrame({"open": prices, "high": [p + 5 for p in prices],
                       "low": [p - 5 for p in prices], "close": prices}, index=idx)
    strat = DayReversionStrategy(stretch_atr=3, wait_candles=6)
    sig = strat.signals(df)
    assert (sig.iloc[:20] == 0).all()            # sem esticão, fica fora
    assert sig.iloc[20] == 1                     # caiu muito abaixo da média do dia: compra
    assert sig.iloc[23] == 1                     # segura enquanto não volta à média
    assert sig.iloc[24] == 0                     # cruzou a média: sai
    assert strat.signals(df.iloc[:22]).iloc[-1] == 1   # mesmo sinal com menos histórico
    # nos primeiros candles do dia não opera, mesmo com esticão
    early = DayReversionStrategy(stretch_atr=3, wait_candles=30).signals(df)
    assert (early == 0).all()
    # sem venda a descoberto, esticão para cima não gera sinal
    up = df.copy()
    up[["open", "high", "low", "close"]] = 2000 - df[["open", "high", "low", "close"]].values
    up["high"], up["low"] = up["close"] + 5, up["close"] - 5
    assert DayReversionStrategy(3, 6).signals(up).iloc[20] == -1
    assert DayReversionStrategy(3, 6, allow_short=False).signals(up).iloc[20] == 0
