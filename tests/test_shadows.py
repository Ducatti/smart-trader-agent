import pandas as pd
import pytest

from trader_agent.agent import Agent, run_live, run_replay
from trader_agent import agent as agent_mod
from trader_agent.broker.paper import PaperBroker
from trader_agent.broker.replay import ReplayBroker
from trader_agent.cli import main
from trader_agent.config import AgentConfig, load_config, shadow_mode
from trader_agent.data import save_candles_csv
from trader_agent.journal import Journal
from trader_agent.report import build_comparison
from trader_agent.strategy import MACrossStrategy

from test_agent import FixedSignal, make_day


def setup(tmp_path, candles, main_sig, shadow_sig, **shadow_risk):
    cfg = AgentConfig(shadows=[{"name": "s1", "risk": shadow_risk}])
    cfg.costs.per_contract_per_side_brl = 0
    cfg.costs.slippage_points = 0
    journal = Journal(tmp_path / "d.db")
    broker = ReplayBroker(candles)
    main_agent = Agent(cfg, broker, journal, FixedSignal(candles.index, main_sig), "WINZ26", mode="replay")
    scfg = cfg.for_shadow(cfg.shadows[0])
    shadow = Agent(scfg, PaperBroker(broker), journal, FixedSignal(candles.index, shadow_sig),
                   "WINZ26", mode=shadow_mode("s1"), label="s1", log_candles=False)
    return main_agent, shadow, journal, broker


def test_shadow_trades_independently_and_sends_no_orders(tmp_path):
    candles = make_day([100.0, 100, 100, 110, 120, 130, 130, 130])
    main_agent, shadow, journal, broker = setup(
        tmp_path, candles, [0] * 8, [0, 0, 1, 1, 1, 0, 0, 0])
    run_replay(main_agent, [shadow])
    assert journal.trades(mode="replay").empty          # a principal não operou
    assert broker._pos is None and broker._next_ticket == 1   # nenhuma ordem na corretora
    t = journal.trades(mode="sombra-s1")
    assert len(t) == 1
    assert t.loc[0, "entry_price"] == 110 and t.loc[0, "exit_price"] == 130
    assert t.loc[0, "exit_reason"] == "sinal"


def test_shadow_stop_uses_its_own_risk(tmp_path):
    candles = make_day([1000.0] * 4 + [1000.0, 700.0, 700.0, 700.0])
    candles.loc[candles.index[4], "low"] = 800
    sig = [0, 0, 1, 1, 1, 1, 1, 1]
    main_agent, shadow, journal, _ = setup(tmp_path, candles, sig, sig, max_loss_per_trade_points=50)
    run_replay(main_agent, [shadow])
    assert journal.trades(mode="replay").loc[0, "points"] == -150
    s = journal.trades(mode="sombra-s1")
    assert s.loc[0, "exit_reason"] == "stop" and s.loc[0, "points"] == -50


def test_same_strategy_as_shadow_matches_main(tmp_path):
    import numpy as np

    rng = np.random.default_rng(3)
    idx = pd.date_range("2026-11-24 09:00", "2026-11-27 18:20", freq="5min")
    idx = idx[(idx.time >= pd.Timestamp("09:00").time()) & (idx.time <= pd.Timestamp("18:20").time())]
    close = 170000 + np.cumsum(rng.normal(0, 60, len(idx))).round(-1)
    opn = np.r_[close[0], close[:-1]]
    df = pd.DataFrame({"open": opn, "high": np.maximum(opn, close) + 40,
                       "low": np.minimum(opn, close) - 40, "close": close}, index=idx)
    cfg = AgentConfig()
    journal = Journal(tmp_path / "d.db")
    broker = ReplayBroker(df, cfg.costs.slippage_points)
    strat = MACrossStrategy(5, 20)
    a = Agent(cfg, broker, journal, strat, "WIN$", mode="replay")
    b = Agent(cfg, PaperBroker(broker, "M5", cfg.costs.slippage_points), journal, strat, "WIN$",
              mode="sombra-x", label="x")
    run_replay(a, [b])
    m, s = journal.trades(mode="replay"), journal.trades(mode="sombra-x")
    assert len(m) == len(s) > 3
    assert m["pnl_brl"].sum() == pytest.approx(s["pnl_brl"].sum())
    text = build_comparison(journal.trades(), inicio="2026-11-24")
    assert "| x | simulada |" in text and "| replay | principal |" in text


def test_broken_shadow_does_not_stop_main(tmp_path, monkeypatch):
    candles = make_day([100.0] * 30)
    sig = [0, 1] * 15
    main_agent, shadow, journal, broker = setup(tmp_path, candles, sig, [0] + [1] * 29)

    def fail(*a, **k):
        raise RuntimeError("sem preço")

    shadow.broker.open_position = fail
    steps = {"n": 0}
    orig = main_agent.step

    def step_and_advance():
        r = orig()
        steps["n"] += 1
        if steps["n"] >= 20:
            (tmp_path / "PARAR").write_text("")
        return r

    main_agent.step = step_and_advance
    orig_shadow = shadow.step

    def shadow_then_advance():
        try:
            return orig_shadow()
        finally:
            broker.advance()

    shadow.step = shadow_then_advance
    monkeypatch.setattr(agent_mod.systime, "sleep", lambda s: None)
    monkeypatch.chdir(tmp_path)
    run_live(main_agent, poll_seconds=0, max_errors=3, shadows=[shadow])
    msgs = [m for (m,) in journal.db.execute("SELECT message FROM events")]
    assert any("[s1]" in m and "sombra foi desligada" in m for m in msgs)
    assert not any("Encerrando o agente" in m for m in msgs)
    assert len(journal.trades(mode="replay")) >= 1      # a principal seguiu operando


def test_shadow_config(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("""
shadows:
  - name: dolar
    symbol: "WDO$"
    trade_symbol: "WDOF27"
    point_value_brl: 10
    risk: {max_loss_per_trade_points: 6}
    costs: {slippage_points: 0.5}
""")
    cfg = load_config(p)
    s = cfg.for_shadow(cfg.shadows[0])
    assert (s.trade_symbol, s.point_value_brl, s.risk.max_loss_per_trade_points) == ("WDOF27", 10, 6)
    assert s.risk.daily_loss_limit_brl == cfg.risk.daily_loss_limit_brl   # herdado
    assert cfg.risk.max_loss_per_trade_points == 150                      # principal intacta
    with pytest.raises(ValueError):
        AgentConfig(shadows=[{"name": "a"}, {"name": "a"}])
    with pytest.raises(ValueError):
        AgentConfig(shadows=[{"name": "d", "symbol": "WDO$"}])
    with pytest.raises(ValueError):
        AgentConfig(shadows=[{"name": "d", "risk": {"max_loss_per_trade_points": -1}}])


def test_cli_replay_with_shadows_and_compare(tmp_path, capsys):
    import numpy as np

    rng = np.random.default_rng(0)
    idx = pd.date_range("2026-11-24 09:00", periods=400, freq="5min")
    close = 170000 + np.cumsum(rng.normal(0, 40, len(idx))).round(-1)
    df = pd.DataFrame({"open": close, "high": close + 30, "low": close - 30, "close": close}, index=idx)
    csv = save_candles_csv(df, tmp_path / "win.csv")
    cfg = tmp_path / "c.yaml"
    cfg.write_text("shadows:\n  - name: lenta\n    strategy: {fast: 10, slow: 30}\n")
    db = tmp_path / "r.db"
    assert main(["run", "--replay", str(csv), "--config", str(cfg), "--diario", str(db)]) == 0
    assert "| lenta | simulada |" in capsys.readouterr().out
    assert main(["relatorio", "--diario", str(db), "--comparar", "--dias", "30"]) == 0
    assert "Comparação de estratégias" in capsys.readouterr().out
    assert main(["relatorio", "--diario", str(db), "--modo", "sombra-lenta", "--dias", "30",
                 "--out", str(tmp_path / "o.md")]) == 0
