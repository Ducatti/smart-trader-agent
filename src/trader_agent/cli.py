"""Linha de comando do agente.

Comandos:
  trader-agent check     -> (Windows) conecta no MT5, mostra a conta e a cotação
  trader-agent download  -> (Windows) exporta candles do MT5 para CSV
  trader-agent summary   -> (Mac ou Windows) resume um CSV de candles
  trader-agent backtest  -> (Mac ou Windows) testa a estratégia em dados históricos
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from trader_agent.config import load_config
from trader_agent.data import load_candles_csv, save_candles_csv

DEFAULT_CONFIG = "config/config.yaml"


def cmd_check(args: argparse.Namespace) -> int:
    from trader_agent.broker.mt5 import MT5Client

    cfg = load_config(args.config)
    with MT5Client(cfg.mt5) as client:
        acc = client.account()
        tipo = "DEMO" if acc.is_demo else "REAL"
        print(f"Conectado: conta {acc.login} ({tipo}) em {acc.server}")
        print(f"Saldo: {acc.balance:,.2f} {acc.currency}")
        if not acc.is_demo:
            print("ATENÇÃO: esta é uma conta REAL. Nesta fase use apenas a conta demo.")
        q = client.quote(cfg.symbol)
        print(f"{q.symbol}: último {q.last}  compra {q.bid}  venda {q.ask}  ({q.time:%Y-%m-%d %H:%M:%S}, horário do servidor)")
        if q.bid == 0 and q.ask == 0:
            print("Compra/venda zeradas: o mercado está fechado agora. Isso é normal fora do pregão.")
    return 0


def cmd_download(args: argparse.Namespace) -> int:
    from trader_agent.broker.mt5 import MT5Client

    cfg = load_config(args.config)
    symbol = args.symbol or cfg.symbol
    timeframe = args.timeframe or cfg.timeframe
    out = Path(args.out or f"data/{symbol.replace('$', '')}_{timeframe}.csv")
    with MT5Client(cfg.mt5) as client:
        df = client.candles(symbol, timeframe, args.count)
    save_candles_csv(df, out)
    print(f"{len(df)} candles salvos em {out} ({df.index[0]} até {df.index[-1]})")
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    df = load_candles_csv(args.csv)
    days = df.index.normalize().nunique()
    print(f"Arquivo: {args.csv}")
    print(f"Candles: {len(df)} em {days} pregões ({df.index[0]} até {df.index[-1]})")
    print(f"Mínima: {df['low'].min():.0f}  Máxima: {df['high'].max():.0f}  Último fechamento: {df['close'].iloc[-1]:.0f}")
    daily_range = (df["high"].groupby(df.index.date).max() - df["low"].groupby(df.index.date).min())
    print(f"Amplitude média por dia: {daily_range.mean():.0f} pontos")
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    from trader_agent.backtest import format_metrics, run_backtest
    from trader_agent.config import AgentConfig, StrategyConfig
    from trader_agent.strategy import build_strategy

    cfg = load_config(args.config) if Path(args.config).exists() else AgentConfig()
    overrides = {k: v for k, v in {"name": args.estrategia, "fast": args.fast, "slow": args.slow,
                                   "opening_minutes": args.abertura,
                                   "take_profit_points": args.alvo}.items() if v is not None}
    if args.so_compra:
        overrides["allow_short"] = False
    scfg = StrategyConfig.model_validate({**cfg.strategy.model_dump(), **overrides})
    if args.stop is not None:
        cfg.risk.max_loss_per_trade_points = args.stop

    candles = load_candles_csv(args.csv)
    if args.inicio:
        candles = candles[candles.index >= args.inicio]
    if args.fim:
        candles = candles[candles.index < args.fim]
    if candles.empty:
        print("Nenhum candle no período escolhido.", file=sys.stderr)
        return 1

    strategy = build_strategy(scfg)
    result = run_backtest(candles, strategy.signals(candles), cfg, scfg.take_profit_points)

    print(f"Estratégia: {strategy.name}" + (" (só compra)" if not scfg.allow_short else ""))
    print(f"Período: {candles.index[0]:%Y-%m-%d} até {candles.index[-1]:%Y-%m-%d}")
    alvo = f"{scfg.take_profit_points:.0f} pts" if scfg.take_profit_points else "sem alvo"
    print(f"Stop: {cfg.risk.max_loss_per_trade_points:.0f} pts | Alvo: {alvo} | "
          f"Contratos: {cfg.risk.max_contracts} | Stop diário: R$ {cfg.risk.daily_loss_limit_brl:.0f}")
    print(format_metrics(result.metrics))
    if args.out:
        result.trades.to_csv(args.out, index=False)
        print(f"Operações salvas em {args.out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="trader-agent", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("check", help="testa a conexão com o MT5 (Windows)")
    c.add_argument("--config", default=DEFAULT_CONFIG)
    c.set_defaults(func=cmd_check)

    d = sub.add_parser("download", help="exporta candles do MT5 para CSV (Windows)")
    d.add_argument("--config", default=DEFAULT_CONFIG)
    d.add_argument("--symbol")
    d.add_argument("--timeframe")
    d.add_argument("--count", type=int, default=50_000, help="quantidade de candles")
    d.add_argument("--out", help="arquivo de saída (padrão: data/<ativo>_<tempo>.csv)")
    d.set_defaults(func=cmd_download)

    s = sub.add_parser("summary", help="resume um CSV de candles (Mac ou Windows)")
    s.add_argument("csv")
    s.set_defaults(func=cmd_summary)
    b = sub.add_parser("backtest", help="testa a estratégia em dados históricos (Mac ou Windows)")
    b.add_argument("csv")
    b.add_argument("--config", default=DEFAULT_CONFIG,
                   help="se o arquivo não existir, usa os valores padrão")
    b.add_argument("--estrategia", choices=["ma_cross", "opening_range"],
                   help="ma_cross (cruzamento de médias) ou opening_range (rompimento da abertura)")
    b.add_argument("--abertura", type=int, help="minutos da faixa de abertura (opening_range)")
    b.add_argument("--fast", type=int, help="período da média rápida")
    b.add_argument("--slow", type=int, help="período da média lenta")
    b.add_argument("--stop", type=float, help="stop por operação, em pontos")
    b.add_argument("--alvo", type=float, help="alvo de lucro, em pontos")
    b.add_argument("--so-compra", action="store_true", help="não opera vendido")
    b.add_argument("--inicio", help="data inicial, ex.: 2025-06-01")
    b.add_argument("--fim", help="data final (exclusiva), ex.: 2026-01-01")
    b.add_argument("--out", help="salva as operações neste CSV")
    b.set_defaults(func=cmd_backtest)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as e:
        print(f"Arquivo não encontrado: {e.filename}", file=sys.stderr)
        if getattr(args, "config", None) == DEFAULT_CONFIG:
            print("Dica: copie config/config.example.yaml para config/config.yaml", file=sys.stderr)
        return 1
    except Exception as e:  # mensagens amigáveis para iniciantes
        print(f"Erro: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
