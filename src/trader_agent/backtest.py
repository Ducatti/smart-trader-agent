"""Motor de backtest: simula a estratégia candle a candle sobre dados históricos.

Regras da simulação (as mesmas que o agente vai seguir de verdade na etapa 3):

1. **Sem olhar o futuro.** O sinal calculado no fechamento do candle N só é
   executado na abertura do candle N+1.
2. **Custos reais.** Cada entrada e saída paga custo por contrato e derrapagem
   (slippage) em pontos.
3. **Stop por operação.** Se o preço andar `max_loss_per_trade_points` contra a
   posição, ela é zerada. Se o mesmo candle tocar o stop e o alvo, consideramos
   que o stop veio primeiro (hipótese pessimista, de propósito).
4. **Horário.** Entradas só entre `trading_start` e `trading_end`. A partir de
   `close_all_at`, ou no último candle do dia, a posição é zerada: é day trade,
   nada fica aberto de um dia para o outro.
5. **Limites diários.** Ao perder `daily_loss_limit_brl` no dia, ou ao atingir
   `max_trades_per_day`, não há novas entradas até o dia seguinte.
6. **Sem reentrada automática.** Depois de um stop, alvo ou fechamento por
   horário, só entra de novo quando o sinal mudar.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from trader_agent.config import AgentConfig


@dataclass
class Trade:
    entry_time: pd.Timestamp
    side: int  # +1 comprado, -1 vendido
    entry_price: float
    contracts: int
    exit_time: pd.Timestamp | None = None
    exit_price: float | None = None
    exit_reason: str = ""
    points: float = 0.0
    pnl_brl: float = 0.0


@dataclass
class BacktestResult:
    trades: pd.DataFrame
    daily: pd.DataFrame
    metrics: dict = field(default_factory=dict)


TRADE_COLUMNS = [
    "entry_time", "exit_time", "side", "contracts", "entry_price", "exit_price",
    "points", "pnl_brl", "exit_reason",
]


def run_backtest(candles: pd.DataFrame, signals: pd.Series, cfg: AgentConfig,
                 take_profit_points: float | None = None) -> BacktestResult:
    risk, costs = cfg.risk, cfg.costs
    slip = costs.slippage_points
    contracts = risk.max_contracts
    stop_pts = risk.max_loss_per_trade_points

    idx = candles.index
    o = candles["open"].to_numpy(float)
    h = candles["high"].to_numpy(float)
    lo = candles["low"].to_numpy(float)
    c = candles["close"].to_numpy(float)
    sig = signals.reindex(idx).fillna(0).astype(int).to_numpy()
    dates = idx.normalize()
    times = idx.time
    is_last_of_day = np.append(dates[1:] != dates[:-1], True)

    trades: list[Trade] = []
    open_trade: Trade | None = None
    day = None
    day_pnl = 0.0
    day_trades = 0
    day_blocked = False
    blocked_days: set = set()
    wait_signal: int | None = None  # sinal que precisa MUDAR antes de reentrar

    def close(i: int, price: float, reason: str) -> None:
        nonlocal open_trade, day_pnl, day_blocked, wait_signal
        t = open_trade
        fill = price - slip * t.side  # derrapagem sempre contra nós
        t.exit_time, t.exit_price, t.exit_reason = idx[i], fill, reason
        t.points = (fill - t.entry_price) * t.side
        t.pnl_brl = (t.points * cfg.point_value_brl * t.contracts
                     - 2 * costs.per_contract_per_side_brl * t.contracts)
        trades.append(t)
        open_trade = None
        day_pnl += t.pnl_brl
        if reason != "sinal":
            wait_signal = int(sig[i - 1]) if i > 0 else 0
        if day_pnl <= -risk.daily_loss_limit_brl and not day_blocked:
            day_blocked = True
            blocked_days.add(dates[i])

    for i in range(1, len(idx)):
        if dates[i] != day:
            day, day_pnl, day_trades, day_blocked = dates[i], 0.0, 0, False

        desired = int(sig[i - 1])  # decisão tomada no fechamento do candle anterior
        if wait_signal is not None and desired != wait_signal:
            wait_signal = None

        # 1) Horário limite: zera na abertura.
        if open_trade and times[i] >= risk.close_all_at:
            close(i, o[i], "horário limite")

        # 2) Sinal mudou: sai da posição atual.
        if open_trade and desired != open_trade.side:
            close(i, o[i], "sinal")

        # 3) Entrada, se todas as regras permitirem.
        can_enter = (
            open_trade is None
            and desired != 0
            and wait_signal is None
            and not day_blocked
            and day_trades < risk.max_trades_per_day
            and risk.trading_start <= times[i] < risk.trading_end
            and not is_last_of_day[i]
        )
        if can_enter:
            open_trade = Trade(idx[i], desired, o[i] + slip * desired, contracts)
            day_trades += 1

        # 4) Stop e alvo dentro do candle.
        if open_trade:
            t = open_trade
            stop = t.entry_price - stop_pts * t.side
            target = (t.entry_price + take_profit_points * t.side
                      if take_profit_points else None)
            hit_stop = lo[i] <= stop if t.side > 0 else h[i] >= stop
            hit_target = target is not None and (h[i] >= target if t.side > 0 else lo[i] <= target)
            if hit_stop:
                gap = o[i] <= stop if t.side > 0 else o[i] >= stop
                close(i, o[i] if gap and t.entry_time != idx[i] else stop, "stop")
            elif hit_target:
                close(i, target, "alvo")

        # 5) Fim do dia: nada fica aberto para o dia seguinte.
        if open_trade and is_last_of_day[i]:
            close(i, c[i], "fim do dia")

    trades_df = pd.DataFrame([t.__dict__ for t in trades], columns=TRADE_COLUMNS)
    daily = _daily_table(trades_df, blocked_days)
    return BacktestResult(trades_df, daily, compute_metrics(trades_df, daily))


def _daily_table(trades: pd.DataFrame, blocked_days: set) -> pd.DataFrame:
    if trades.empty:
        return pd.DataFrame(columns=["pnl_brl", "trades", "equity_brl", "hit_daily_limit"])
    day = pd.to_datetime(trades["exit_time"]).dt.normalize()
    daily = trades.groupby(day).agg(pnl_brl=("pnl_brl", "sum"), trades=("pnl_brl", "size"))
    daily.index.name = "date"
    daily["equity_brl"] = daily["pnl_brl"].cumsum()
    daily["hit_daily_limit"] = daily.index.isin(list(blocked_days))
    return daily


def compute_metrics(trades: pd.DataFrame, daily: pd.DataFrame) -> dict:
    if trades.empty:
        return {"trades": 0}
    pnl = trades["pnl_brl"]
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    equity = daily["equity_brl"]
    drawdown = equity - equity.cummax().clip(lower=0)
    gross_loss = -losses.sum()
    return {
        "trades": int(len(trades)),
        "dias_operados": int(len(daily)),
        "taxa_acerto_pct": round(100 * len(wins) / len(trades), 1),
        "resultado_total_brl": round(float(pnl.sum()), 2),
        "media_por_trade_brl": round(float(pnl.mean()), 2),
        "ganho_medio_brl": round(float(wins.mean()), 2) if len(wins) else 0.0,
        "perda_media_brl": round(float(losses.mean()), 2) if len(losses) else 0.0,
        "payoff": round(float(wins.mean() / -losses.mean()), 2) if len(wins) and losses.mean() < 0 else None,
        "fator_lucro": round(float(wins.sum() / gross_loss), 2) if gross_loss > 0 else None,
        "max_drawdown_brl": round(float(drawdown.min()), 2),
        "melhor_dia_brl": round(float(daily["pnl_brl"].max()), 2),
        "pior_dia_brl": round(float(daily["pnl_brl"].min()), 2),
        "dias_positivos_pct": round(100 * float((daily["pnl_brl"] > 0).mean()), 1),
        "dias_no_limite_diario": int(daily["hit_daily_limit"].sum()),
        "saidas": trades["exit_reason"].value_counts().to_dict(),
    }


METRIC_LABELS = {
    "trades": "Operações",
    "dias_operados": "Dias com operação",
    "taxa_acerto_pct": "Taxa de acerto (%)",
    "resultado_total_brl": "Resultado total (R$)",
    "media_por_trade_brl": "Média por operação (R$)",
    "ganho_medio_brl": "Ganho médio (R$)",
    "perda_media_brl": "Perda média (R$)",
    "payoff": "Payoff (ganho médio / perda média)",
    "fator_lucro": "Fator de lucro (ganhos / perdas)",
    "max_drawdown_brl": "Maior queda acumulada (R$)",
    "melhor_dia_brl": "Melhor dia (R$)",
    "pior_dia_brl": "Pior dia (R$)",
    "dias_positivos_pct": "Dias positivos (%)",
    "dias_no_limite_diario": "Dias que bateram o stop diário",
    "saidas": "Motivos de saída",
}


def format_metrics(metrics: dict) -> str:
    lines = []
    for key, label in METRIC_LABELS.items():
        if key in metrics:
            lines.append(f"  {label:<38} {metrics[key]}")
    return "\n".join(lines)
