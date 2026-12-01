"""Diário de operações (SQLite, um único arquivo: `data/diario.db`).

Cada operação fica registrada com preços, motivo de saída, resultado e o
**contexto de mercado** no momento da entrada (veja features.py). O mesmo
formato é usado pelo agente na conta demo (modo "demo") e pelo backtest
(modo "backtest"), para que a análise da etapa 4 funcione com os dois.

Dá para abrir o arquivo com qualquer visualizador de SQLite, como o
"DB Browser for SQLite", ou com pandas: `Journal(path).trades()`.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mode TEXT NOT NULL,              -- demo | backtest
    run_id TEXT,                     -- identifica uma execução de backtest
    strategy TEXT,
    symbol TEXT,
    side INTEGER,                    -- +1 comprado, -1 vendido
    contracts INTEGER,
    entry_time TEXT,
    entry_price REAL,
    stop_price REAL,
    target_price REAL,
    exit_time TEXT,
    exit_price REAL,
    exit_reason TEXT,
    points REAL,
    pnl_brl REAL,
    ticket INTEGER,
    context TEXT                     -- JSON com o contexto de mercado na entrada
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    time TEXT,
    level TEXT,
    message TEXT
);
"""


def _ts(t) -> str | None:
    return None if t is None else pd.Timestamp(t).isoformat(sep=" ")


class Journal:
    def __init__(self, path: str | Path = "data/diario.db"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # --- escrita --------------------------------------------------------------
    def open_trade(self, *, mode: str, strategy: str, symbol: str, side: int, contracts: int,
                   entry_time, entry_price: float, stop_price: float | None = None,
                   target_price: float | None = None, ticket: int | None = None,
                   context: dict | None = None, run_id: str | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO trades (mode, run_id, strategy, symbol, side, contracts, entry_time,"
            " entry_price, stop_price, target_price, ticket, context)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (mode, run_id, strategy, symbol, side, contracts, _ts(entry_time), entry_price,
             stop_price, target_price, ticket, json.dumps(context or {})),
        )
        self.db.commit()
        return cur.lastrowid

    def close_trade(self, trade_id: int, *, exit_time, exit_price: float, reason: str,
                    point_value_brl: float, cost_per_side_brl: float) -> dict:
        side, contracts, entry = self.db.execute(
            "SELECT side, contracts, entry_price FROM trades WHERE id=?", (trade_id,)).fetchone()
        points = (exit_price - entry) * side
        pnl = points * point_value_brl * contracts - 2 * cost_per_side_brl * contracts
        self.db.execute(
            "UPDATE trades SET exit_time=?, exit_price=?, exit_reason=?, points=?, pnl_brl=?"
            " WHERE id=?",
            (_ts(exit_time), exit_price, reason, points, pnl, trade_id))
        self.db.commit()
        return {"points": points, "pnl_brl": pnl}

    def log(self, level: str, message: str, time: datetime | None = None) -> None:
        self.db.execute("INSERT INTO events (time, level, message) VALUES (?,?,?)",
                        (_ts(time or datetime.now()), level, message))
        self.db.commit()

    # --- leitura --------------------------------------------------------------
    def open_trade_for(self, symbol: str, mode: str = "demo") -> dict | None:
        row = self.db.execute(
            "SELECT id, side, entry_price, ticket, entry_time FROM trades"
            " WHERE symbol=? AND mode=? AND exit_time IS NULL ORDER BY id DESC LIMIT 1",
            (symbol, mode)).fetchone()
        if not row:
            return None
        return dict(zip(["id", "side", "entry_price", "ticket", "entry_time"], row))

    def day_stats(self, day, mode: str = "demo") -> tuple[float, int]:
        """(resultado realizado no dia em R$, número de entradas no dia)."""
        d = pd.Timestamp(day).date().isoformat()
        pnl, = self.db.execute(
            "SELECT COALESCE(SUM(pnl_brl), 0) FROM trades WHERE mode=? AND date(exit_time)=?",
            (mode, d)).fetchone()
        n, = self.db.execute(
            "SELECT COUNT(*) FROM trades WHERE mode=? AND date(entry_time)=?",
            (mode, d)).fetchone()
        return float(pnl), int(n)

    def trades(self, mode: str | None = None, run_id: str | None = None) -> pd.DataFrame:
        q, args = "SELECT * FROM trades WHERE 1=1", []
        if mode:
            q += " AND mode=?"
            args.append(mode)
        if run_id:
            q += " AND run_id=?"
            args.append(run_id)
        df = pd.read_sql_query(q, self.db, params=args)
        if df.empty:
            return df
        ctx = pd.json_normalize(df["context"].map(json.loads))
        return pd.concat([df.drop(columns="context"), ctx.set_index(df.index)], axis=1)

    def events(self, levels=("WARNING", "ERROR"), inicio=None, fim=None) -> pd.DataFrame:
        marks = ",".join("?" * len(levels))
        q, args = f"SELECT time, level, message FROM events WHERE level IN ({marks})", list(levels)
        if inicio is not None:
            q += " AND time >= ?"
            args.append(_ts(inicio))
        if fim is not None:
            q += " AND time < ?"
            args.append(_ts(fim))
        return pd.read_sql_query(q, self.db, params=args)

    # --- backtest --------------------------------------------------------------
    def save_backtest(self, trades: pd.DataFrame, candles: pd.DataFrame, *, strategy: str,
                      symbol: str, run_id: str) -> int:
        """Grava as operações de um backtest com o contexto de mercado de cada entrada."""
        from trader_agent.features import compute_features

        if trades.empty:
            return 0
        feats = compute_features(candles)
        pos = candles.index.get_indexer(pd.to_datetime(trades["entry_time"]))
        decision = feats.iloc[[max(p - 1, 0) for p in pos]]  # candle onde a decisão foi tomada
        rows = []
        for (_, t), (_, f) in zip(trades.iterrows(), decision.iterrows()):
            ctx = {k: (None if pd.isna(v) else float(v)) for k, v in f.items()}
            rows.append(("backtest", run_id, strategy, symbol, int(t["side"]), int(t["contracts"]),
                         _ts(t["entry_time"]), float(t["entry_price"]), _ts(t["exit_time"]),
                         float(t["exit_price"]), t["exit_reason"], float(t["points"]),
                         float(t["pnl_brl"]), json.dumps(ctx)))
        self.db.executemany(
            "INSERT INTO trades (mode, run_id, strategy, symbol, side, contracts, entry_time,"
            " entry_price, exit_time, exit_price, exit_reason, points, pnl_brl, context)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        self.db.commit()
        return len(rows)
