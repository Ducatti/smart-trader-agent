"""Linha de comando do agente.

Comandos:
  trader-agent check     -> (Windows) conecta no MT5, mostra a conta e a cotação
  trader-agent download  -> (Windows) exporta candles do MT5 para CSV
  trader-agent summary   -> (Mac ou Windows) resume um CSV de candles
  trader-agent backtest  -> (Mac ou Windows) testa a estratégia em dados históricos
  trader-agent run       -> (Windows) roda o agente na conta demo do MT5
  trader-agent run --replay CSV -> (Mac ou Windows) roda o agente sobre um histórico
  trader-agent relatorio -> (Mac ou Windows) analisa o diário: resultados, perdas e hipóteses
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
    if args.sombra:
        found = [s for s in cfg.shadows if s.name == args.sombra]
        if not found:
            print(f"Não existe sombra chamada '{args.sombra}' no config.", file=sys.stderr)
            return 1
        cfg = cfg.for_shadow(found[0])   # usa ativo, risco, custos e estratégia da sombra
    overrides = {k: v for k, v in {"name": args.estrategia, "fast": args.fast, "slow": args.slow,
                                   "opening_minutes": args.abertura,
                                   "stretch_atr": args.esticao,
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
    if args.diario:
        from datetime import datetime

        from trader_agent.journal import Journal

        run_id = f"bt-{datetime.now():%Y%m%d-%H%M%S}"
        j = Journal(args.diario)
        n = j.save_backtest(result.trades, candles, strategy=strategy.name,
                            symbol=cfg.symbol, run_id=run_id)
        j.close()
        print(f"{n} operações gravadas no diário {args.diario} (execução {run_id})")
    return 0


def _setup_logging() -> None:
    import logging

    Path("logs").mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    logger = logging.getLogger("trader_agent")
    logger.setLevel(logging.INFO)
    for h in (logging.StreamHandler(), logging.FileHandler("logs/agente.log", encoding="utf-8")):
        h.setFormatter(fmt)
        logger.addHandler(h)


def cmd_run(args: argparse.Namespace) -> int:
    from trader_agent.agent import Agent, run_live, run_replay
    from trader_agent.backtest import compute_metrics, format_metrics, _daily_table
    from trader_agent.broker.paper import PaperBroker
    from trader_agent.config import AgentConfig, shadow_mode
    from trader_agent.journal import Journal
    from trader_agent.strategy import build_strategy

    if args.replay and not Path(args.config).exists():
        cfg = AgentConfig()  # no replay, o config é opcional
    else:
        cfg = load_config(args.config)
    strategy = build_strategy(cfg.strategy)

    if args.replay:
        from trader_agent.broker.replay import ReplayBroker

        candles = load_candles_csv(args.replay)
        if args.inicio:
            candles = candles[candles.index >= args.inicio]
        if args.fim:
            candles = candles[candles.index < args.fim]
        db = Path(args.diario or "data/replay.db")
        if db.exists() and not args.diario:
            db.unlink()  # o replay padrão começa sempre do zero
        journal = Journal(db)
        broker = ReplayBroker(candles, cfg.costs.slippage_points)
        agent = Agent(cfg, broker, journal, strategy, cfg.symbol, mode="replay")
        shadows = []
        for sh in cfg.shadows:
            scfg = cfg.for_shadow(sh)
            if scfg.symbol != cfg.symbol:
                print(f"Sombra '{sh.name}' ignorada no replay: ela usa outro ativo ({scfg.symbol}).")
                continue
            paper = PaperBroker(broker, cfg.timeframe, scfg.costs.slippage_points)
            shadows.append(Agent(scfg, paper, journal, build_strategy(sh.strategy), cfg.symbol,
                                 mode=shadow_mode(sh.name), label=sh.name, log_candles=False))
        if args.detalhes:
            _setup_logging()
        run_replay(agent, shadows)
        trades = journal.trades(mode="replay")
        if shadows:
            from trader_agent.report import build_comparison

            print(build_comparison(journal.trades(), inicio=candles.index[0].normalize()))
        journal.close()
        print(f"Replay: {strategy.name}, {candles.index[0]:%Y-%m-%d} até {candles.index[-1]:%Y-%m-%d}")
        if trades.empty:
            print("Nenhuma operação.")
            return 0
        daily = _daily_table(trades, set())
        print(format_metrics(compute_metrics(trades, daily)))
        print(f"Diário com o contexto de cada operação: {db}")
        return 0

    from trader_agent.broker.mt5 import MT5Client

    symbol = cfg.trade_symbol
    if not symbol or symbol.endswith("$"):
        print("Configure `trade_symbol` no config.yaml com o contrato vigente (ex.: WINZ26). "
              "O WIN$ é só uma série de histórico e não aceita ordens.", file=sys.stderr)
        return 1
    _setup_logging()
    with MT5Client(cfg.mt5) as client:
        client.ref_symbol = symbol
        acc = client.account()
        if not acc.is_demo:
            print("Conta REAL detectada. Nesta fase o agente só roda em conta DEMO.", file=sys.stderr)
            return 1
        if not client.algo_trading_enabled():
            print("O botão \"Algo Trading\" do MT5 está desligado: as ordens seriam recusadas "
                  "(código 10027). Clique nele na barra de ferramentas do MT5 (fica verde) "
                  "e rode de novo.", file=sys.stderr)
            return 1
        days = client.days_to_expiration(symbol)
        if days is not None and days <= 0:
            print(f"O contrato {symbol} já venceu. Atualize o trade_symbol.", file=sys.stderr)
            return 1
        if days is not None and days < 5:
            print(f"Atenção: {symbol} vence em {days:.1f} dias. Considere trocar de contrato.")
        journal = Journal(args.diario or "data/diario.db")
        print(f"Conta {acc.login} (DEMO) | {symbol} | {strategy.name} | "
              f"stop {cfg.risk.max_loss_per_trade_points:.0f} pts | "
              f"stop diário R$ {cfg.risk.daily_loss_limit_brl:.0f}")
        shadows = []
        for sh in cfg.shadows:
            scfg = cfg.for_shadow(sh)
            ssym = scfg.trade_symbol
            try:
                client.candles(ssym, cfg.timeframe, 5)   # o ativo existe e tem histórico?
                sdays = client.days_to_expiration(ssym)
                if sdays is not None and sdays <= 0:
                    raise RuntimeError("contrato vencido")
            except Exception as e:
                print(f"Sombra '{sh.name}' NÃO vai rodar ({ssym}): {e}")
                continue
            sstrat = build_strategy(sh.strategy)
            paper = PaperBroker(client, cfg.timeframe, scfg.costs.slippage_points)
            shadows.append(Agent(scfg, paper, journal, sstrat, ssym, mode=shadow_mode(sh.name),
                                 label=sh.name, log_candles=False))
            print(f"Sombra '{sh.name}' (simulada) | {ssym} | {sstrat.name} | "
                  f"stop {scfg.risk.max_loss_per_trade_points:g} pts")
        run_live(Agent(cfg, client, journal, strategy, symbol, mode="demo"), args.intervalo,
                 shadows=shadows)
        journal.close()
    return 0


def cmd_relatorio(args: argparse.Namespace) -> int:
    from trader_agent.journal import Journal
    from trader_agent.report import build_report, select_period

    if not Path(args.diario).exists():
        print(f"Diário não encontrado: {args.diario}", file=sys.stderr)
        return 1
    j = Journal(args.diario)
    if args.comparar:
        from trader_agent.report import build_comparison

        text = build_comparison(j.trades(), args.inicio, args.fim, args.dias)
        j.close()
        print(text)
        return 0
    all_trades = j.trades(mode=args.modo, run_id=args.execucao)
    if all_trades.empty:
        print(f"O diário {args.diario} não tem operações no modo '{args.modo}'.")
        j.close()
        return 0
    trades, inicio, fim = select_period(all_trades, args.inicio, args.fim, args.dias)
    events = j.events(inicio=inicio, fim=fim) if args.modo == "demo" else None
    j.close()
    text = build_report(trades, events, inicio, fim, args.modo)
    print(text)
    out = Path(args.out) if args.out else Path("relatorios") / (
        f"relatorio-{args.modo}-{inicio:%Y%m%d}-{fim - __import__('datetime').timedelta(days=1):%Y%m%d}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"Relatório salvo em {out}")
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
    b.add_argument("--estrategia", choices=["ma_cross", "opening_range", "day_reversion"],
                   help="ma_cross (cruzamento de médias), opening_range (rompimento da abertura) "
                        "ou day_reversion (reversão à média do dia)")
    b.add_argument("--esticao", type=float, help="esticão mínimo em ATRs (day_reversion)")
    b.add_argument("--abertura", type=int, help="minutos da faixa de abertura (opening_range)")
    b.add_argument("--fast", type=int, help="período da média rápida")
    b.add_argument("--slow", type=int, help="período da média lenta")
    b.add_argument("--stop", type=float, help="stop por operação, em pontos")
    b.add_argument("--alvo", type=float, help="alvo de lucro, em pontos")
    b.add_argument("--so-compra", action="store_true", help="não opera vendido")
    b.add_argument("--inicio", help="data inicial, ex.: 2025-06-01")
    b.add_argument("--fim", help="data final (exclusiva), ex.: 2026-01-01")
    b.add_argument("--out", help="salva as operações neste CSV")
    b.add_argument("--diario", help="grava as operações com contexto neste diário (ex.: data/diario.db)")
    b.add_argument("--sombra", help="testa uma estratégia sombra do config (ativo, risco e parâmetros dela)")
    b.set_defaults(func=cmd_backtest)

    r = sub.add_parser("run", help="roda o agente (conta demo no Windows, ou --replay em qualquer lugar)")
    r.add_argument("--config", default=DEFAULT_CONFIG)
    r.add_argument("--replay", help="CSV de candles: roda o agente sobre o histórico, sem MT5")
    r.add_argument("--inicio", help="(replay) data inicial")
    r.add_argument("--fim", help="(replay) data final, exclusiva")
    r.add_argument("--diario", help="arquivo do diário (padrão: data/diario.db; replay: data/replay.db)")
    r.add_argument("--intervalo", type=float, default=5.0, help="segundos entre verificações")
    r.add_argument("--detalhes", action="store_true", help="(replay) mostra cada entrada e saída")
    r.set_defaults(func=cmd_run)

    w = sub.add_parser("relatorio", help="analisa o diário: resultados, perdas e hipóteses")
    w.add_argument("--diario", default="data/diario.db")
    w.add_argument("--modo", default="demo",
                   help="demo (padrão), replay, backtest ou sombra-<nome> para uma estratégia sombra")
    w.add_argument("--comparar", action="store_true",
                   help="compara a estratégia principal e as sombras lado a lado")
    w.add_argument("--execucao", help="(backtest) id da execução, ex.: bt-20261201-101500")
    w.add_argument("--dias", type=int, default=7, help="tamanho do período em dias (padrão: 7)")
    w.add_argument("--inicio", help="data inicial, ex.: 2026-12-01")
    w.add_argument("--fim", help="data final (exclusiva)")
    w.add_argument("--out", help="arquivo de saída (padrão: relatorios/relatorio-<modo>-<período>.md)")
    w.set_defaults(func=cmd_relatorio)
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
