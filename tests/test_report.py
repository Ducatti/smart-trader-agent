import numpy as np
import pandas as pd

from trader_agent.cli import main
from trader_agent.journal import Journal
from trader_agent.report import build_report, feature_patterns, select_period


def fill_journal(path, n=60, mode="demo", bad_morning=True):
    """n operações: as do início do dia (poucos minutos desde a abertura) perdem."""
    j = Journal(path)
    rng = np.random.default_rng(1)
    start = pd.Timestamp("2026-11-30 09:20")
    for i in range(n):
        minutes = 20 + (i % 6) * 60
        t = start + pd.Timedelta(days=i // 6, minutes=(i % 6) * 60)
        lose = minutes < 100 if bad_morning else rng.random() < 0.5
        tid = j.open_trade(mode=mode, strategy="x", symbol="WINZ26", side=1 if i % 2 else -1,
                           contracts=1, entry_time=t, entry_price=1000, stop_price=850,
                           context={"minutos_desde_abertura": minutes, "atr14_pts": 300.0})
        exit_price = 1000 + (-150 if lose else 200) * (1 if i % 2 else -1)
        j.close_trade(tid, exit_time=t + pd.Timedelta(minutes=3 if lose else 30),
                      exit_price=exit_price, reason="stop" if lose else "sinal",
                      point_value_brl=0.2, cost_per_side_brl=0.3)
    return j


def test_report_sections_and_numbers(tmp_path):
    j = fill_journal(tmp_path / "d.db", n=12)
    j.log("ERROR", "Erro (1/10): falhou")
    trades, ini, fim = select_period(j.trades(mode="demo"), days=7)
    text = build_report(trades, j.events(), ini, fim, "demo")
    assert "| Operações | 12 |" in text
    assert "## Por dia" in text and "30/11 (seg)" in text
    assert "4 de 4 stops aconteceram em até 5 minutos" in text
    assert "O stop equivale a 0.5 candle" in text
    assert "Ainda são só 12 operações" in text          # sem hipóteses com poucos dados
    assert "| ERROR | Erro : falhou | 1 |" in text


def test_patterns_find_the_bad_bucket(tmp_path):
    j = fill_journal(tmp_path / "d.db", n=60)
    trades, *_ = select_period(j.trades(mode="demo"), days=30)
    hyps = feature_patterns(trades)
    assert hyps and hyps[0]["feature"] == "minutos_desde_abertura"
    assert hyps[0]["media"] < 0 < hyps[0]["media_resto"]


def test_no_patterns_with_few_trades(tmp_path):
    j = fill_journal(tmp_path / "d.db", n=20)
    trades, *_ = select_period(j.trades(mode="demo"), days=30)
    assert feature_patterns(trades) == []


def test_period_ignores_open_trades_and_other_weeks(tmp_path):
    j = fill_journal(tmp_path / "d.db", n=60)   # 10 dias corridos
    j.open_trade(mode="demo", strategy="x", symbol="WINZ26", side=1, contracts=1,
                 entry_time="2026-12-09 16:00", entry_price=1000)
    trades, ini, fim = select_period(j.trades(mode="demo"), days=7)
    assert trades["exit_time"].notna().all()
    assert (trades["entry_time"] >= ini).all() and len(trades) < 60


def test_cli_relatorio_writes_file(tmp_path, capsys):
    db = tmp_path / "d.db"
    fill_journal(db, n=12).close()
    out = tmp_path / "r.md"
    assert main(["relatorio", "--diario", str(db), "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("# Relatório do agente")
    assert main(["relatorio", "--diario", str(tmp_path / "nao-existe.db")]) == 1
