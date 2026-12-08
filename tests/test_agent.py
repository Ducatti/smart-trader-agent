import json

import numpy as np
import pandas as pd

from trader_agent.agent import Agent, run_replay
from trader_agent.backtest import run_backtest
from trader_agent.broker.replay import ReplayBroker
from trader_agent.cli import main
from trader_agent.config import AgentConfig
from trader_agent.data import save_candles_csv
from trader_agent.journal import Journal
from trader_agent.strategy import MACrossStrategy


class FixedSignal:
    """Estratégia de teste: devolve os sinais de uma lista, por posição."""

    name = "teste"

    def __init__(self, full_index, values):
        self.s = pd.Series(values, index=full_index)

    def signals(self, candles):
        return self.s.reindex(candles.index).fillna(0).astype(int)


def make_day(prices, day="2026-11-27", start="10:00"):
    idx = pd.date_range(f"{day} {start}", periods=len(prices), freq="5min")
    return pd.DataFrame({"open": prices, "high": prices, "low": prices, "close": prices,
                         "tick_volume": 100}, index=idx)


def make_agent(tmp_path, candles, strategy, **risk):
    cfg = AgentConfig()
    cfg.costs.per_contract_per_side_brl = 0
    cfg.costs.slippage_points = 0
    for k, v in risk.items():
        setattr(cfg.risk, k, v)
    journal = Journal(tmp_path / "d.db")
    broker = ReplayBroker(candles)
    return Agent(cfg, broker, journal, strategy, "WINZ26", mode="replay"), journal


def test_waits_for_signal_change_on_startup(tmp_path):
    candles = make_day([100.0] * 10)
    strat = FixedSignal(candles.index, [1, 1, 1, 1, 0, 1, 1, 1, 1, 1])
    agent, journal = make_agent(tmp_path, candles, strat)
    run_replay(agent)
    t = journal.trades()
    assert len(t) == 1                                    # ignora o sinal antigo do início
    assert t.loc[0, "entry_time"] == str(candles.index[6])  # entra só depois que o sinal muda


def test_stop_by_broker_is_journaled_with_context(tmp_path):
    prices = [1000.0] * 4 + [1000.0, 700.0, 700.0, 700.0]
    candles = make_day(prices)
    candles.loc[candles.index[4], "low"] = 800              # derruba até o stop
    strat = FixedSignal(candles.index, [0, 0, 1, 1, 1, 1, 1, 1])
    agent, journal = make_agent(tmp_path, candles, strat, max_loss_per_trade_points=150)
    run_replay(agent)
    t = journal.trades()
    assert len(t) == 1
    assert t.loc[0, "exit_reason"] == "stop"
    assert t.loc[0, "points"] == -150
    assert "atr14_pts" in t.columns and "gap_abertura_pts" in t.columns


def test_closes_at_close_all_time(tmp_path):
    candles = make_day([100.0] * 12, start="17:20")
    strat = FixedSignal(candles.index, [0, 1] + [1] * 10)
    agent, journal = make_agent(tmp_path, candles, strat, trading_end=pd.Timestamp("17:40").time())
    run_replay(agent)
    t = journal.trades()
    assert t.loc[0, "exit_reason"] == "horário limite"
    assert t.loc[0, "exit_time"] == "2026-11-27 17:50:00"


def test_daily_loss_limit(tmp_path):
    prices, sig = [], []
    for _ in range(5):
        prices += [1000.0, 1000.0, 1000.0]
        sig += [0, 1, 1]
    candles = make_day(prices)
    for k in range(5):
        candles.loc[candles.index[3 * k + 2], "low"] = 700  # cada entrada toma stop
    strat = FixedSignal(candles.index, sig)
    agent, journal = make_agent(tmp_path, candles, strat, max_loss_per_trade_points=150,
                                daily_loss_limit_brl=50, max_trades_per_day=10)
    run_replay(agent)
    assert len(journal.trades()) == 2                     # 2 x R$ 30 = R$ 60: para no dia


def test_agent_matches_backtest(tmp_path):
    rng = np.random.default_rng(3)
    idx = pd.date_range("2026-11-24 09:00", "2026-11-27 18:20", freq="5min")
    idx = idx[(idx.time >= pd.Timestamp("09:00").time()) & (idx.time <= pd.Timestamp("18:20").time())]
    close = 170000 + np.cumsum(rng.normal(0, 60, len(idx))).round(-1)
    opn = np.r_[close[0], close[:-1]]
    df = pd.DataFrame({"open": opn, "high": np.maximum(opn, close) + 40,
                       "low": np.minimum(opn, close) - 40, "close": close}, index=idx)
    strat = MACrossStrategy(5, 20)
    agent, journal = make_agent(tmp_path, df, strat, max_loss_per_trade_points=300)
    run_replay(agent)
    live = journal.trades()
    bt = run_backtest(df, strat.signals(df), agent.cfg).trades
    # mesmas regras -> praticamente as mesmas operações
    assert abs(len(live) - len(bt)) <= 2
    assert abs(live["pnl_brl"].sum() - bt["pnl_brl"].sum()) < 0.2 * bt["pnl_brl"].abs().sum()


def test_backtest_saves_to_journal(tmp_path, capsys):
    rng = np.random.default_rng(0)
    idx = pd.date_range("2026-11-24 09:00", periods=400, freq="5min")
    close = 170000 + np.cumsum(rng.normal(0, 40, len(idx))).round(-1)
    df = pd.DataFrame({"open": close, "high": close + 30, "low": close - 30, "close": close}, index=idx)
    path = save_candles_csv(df, tmp_path / "win.csv")
    db = tmp_path / "diario.db"
    assert main(["backtest", str(path), "--config", str(tmp_path / "x.yaml"),
                 "--fast", "5", "--slow", "20", "--diario", str(db)]) == 0
    t = Journal(db).trades(mode="backtest")
    assert len(t) > 0
    assert t["dist_media20_pts"].notna().any()


def test_run_refuses_continuous_symbol(tmp_path, capsys):
    cfg = tmp_path / "c.yaml"
    cfg.write_text('trade_symbol: "WIN$"\n')
    assert main(["run", "--config", str(cfg)]) == 1
    assert "contrato vigente" in capsys.readouterr().err


def test_journal_context_is_json(tmp_path):
    j = Journal(tmp_path / "d.db")
    tid = j.open_trade(mode="demo", strategy="x", symbol="WINZ26", side=1, contracts=1,
                       entry_time="2026-11-27 10:00", entry_price=1000, context={"hora": 10})
    j.close_trade(tid, exit_time="2026-11-27 10:30", exit_price=1100, reason="sinal",
                  point_value_brl=0.2, cost_per_side_brl=0.3)
    raw = j.db.execute("SELECT context, pnl_brl FROM trades").fetchone()
    assert json.loads(raw[0]) == {"hora": 10}
    assert raw[1] == 100 * 0.2 - 0.6
    assert j.day_stats("2026-11-27", "demo") == (100 * 0.2 - 0.6, 1)


def test_mt5_comment_is_ascii_and_short():
    from trader_agent.broker.mt5 import safe_comment

    c = safe_comment("agente: Cruzamento de médias 9/21")
    assert c.isascii() and len(c) <= 25
    assert c.startswith("agente Cruzamento de med")


def test_repeated_order_errors_stop_the_agent(tmp_path, monkeypatch):
    from trader_agent import agent as agent_mod

    candles = make_day([100.0] * 30)
    strat = FixedSignal(candles.index, [0, 1] * 15)  # sinal muda a cada candle
    agent, journal = make_agent(tmp_path, candles, strat)
    broker = agent.broker

    def fail(*a, **k):
        raise RuntimeError("Invalid comment")

    broker.open_position = fail
    orig_step = agent.step

    def step_and_advance():
        r = orig_step()
        broker.advance()
        return r

    agent.step = step_and_advance
    monkeypatch.setattr(agent_mod.systime, "sleep", lambda s: None)
    monkeypatch.chdir(tmp_path)
    agent_mod.run_live(agent, poll_seconds=0, max_errors=3)
    msgs = [m for (m,) in journal.db.execute("SELECT message FROM events")]
    assert any("Encerrando" in m for m in msgs)


def test_ignores_stale_and_backwards_candles(tmp_path):
    """Na pré-abertura só existem candles de ontem; e o MT5 pode devolver um candle mais antigo."""
    ontem = make_day([100.0] * 6, day="2026-11-26", start="17:55")
    hoje = make_day([100.0] * 6, day="2026-11-27", start="09:00")
    candles = pd.concat([ontem, hoje])
    strat = FixedSignal(candles.index, [1] * 12)
    agent, journal = make_agent(tmp_path, candles, strat)
    broker = agent.broker
    broker.i = 6                       # candle em formação: 09:00 de hoje; fechados: só os de ontem
    assert agent.step() is False and not agent.started
    msgs = [m for (m,) in journal.db.execute("SELECT message FROM events")]
    assert sum("Aguardando o primeiro candle de hoje" in m for m in msgs) == 1
    agent.step()                       # não repete o aviso
    assert journal.db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
    broker.i = 8                       # 09:00 e 09:05 de hoje já fecharam
    assert agent.step() is True and agent.started
    broker.i = 7                       # a corretora "volta no tempo"
    assert agent.step() is False
    assert agent.last_candle == candles.index[7]
