"""O agente: decide e opera sozinho, seguindo as mesmas regras do backtest.

A cada volta do loop (`step`), o agente:

1. Confere se a corretora encerrou a posição sozinha (stop ou alvo) e registra
   no diário.
2. Zera a posição se já passou do horário limite (`close_all_at`).
3. Quando fecha um candle novo, calcula o sinal da estratégia e:
   - sai da posição se o sinal mudou;
   - entra se todas as regras de risco permitirem (horário, stop diário,
     limite de operações, sem reentrada sem o sinal mudar).

Toda ordem já vai para a corretora com o STOP (e o alvo, se houver). Assim,
mesmo que o computador desligue, a posição fica protegida.

Travas de segurança:
- só opera conta DEMO (a MT5Client recusa conta real);
- ao iniciar, espera o sinal MUDAR antes da primeira entrada (não entra
  "atrasado" num sinal antigo);
- arquivo `PARAR` na pasta do projeto, ou Ctrl+C: zera a posição e encerra.
"""

from __future__ import annotations

import logging
import time as systime
from pathlib import Path

from trader_agent.broker.base import Broker
from trader_agent.config import AgentConfig
from trader_agent.features import features_at
from trader_agent.journal import Journal

log = logging.getLogger("trader_agent")

STOP_FILE = Path("PARAR")
LOOKBACK = 300  # candles usados para calcular sinais e contexto


def _px(v: float) -> str:
    """Preço sem casas inúteis: 177595 (índice) ou 5432.5 (dólar)."""
    return f"{v:.1f}".rstrip("0").rstrip(".")


def _pts(v: float) -> str:
    return f"{v:+.1f}".rstrip("0").rstrip(".")


class Agent:
    def __init__(self, cfg: AgentConfig, broker: Broker, journal: Journal, strategy,
                 symbol: str, mode: str = "demo", label: str = "", log_candles: bool = True):
        self.cfg, self.broker, self.journal, self.strategy = cfg, broker, journal, strategy
        self.symbol, self.mode = symbol, mode
        self.label = f"[{label}] " if label else ""   # identifica as sombras no log
        self.log_candles = log_candles
        self.last_candle = None
        self.last_signal = 0
        self.wait_signal: int | None = None
        self.started = False
        self.waiting_open = False

    # ------------------------------------------------------------------ utils
    def _event(self, level: str, msg: str, when=None) -> None:
        msg = self.label + msg
        getattr(log, level)(msg)
        self.journal.log(level.upper(), msg, when)

    def _close(self, reason: str, when) -> None:
        trade = self.journal.open_trade_for(self.symbol, self.mode)
        fill = self.broker.close_position(self.symbol, f"agente: {reason}")
        if trade:
            res = self.journal.close_trade(
                trade["id"], exit_time=fill.time, exit_price=fill.price, reason=reason,
                point_value_brl=self.cfg.point_value_brl,
                cost_per_side_brl=self.cfg.costs.per_contract_per_side_brl)
            self._event("info", f"SAÍDA ({reason}) a {_px(fill.price)}: "
                                f"{_pts(res['points'])} pts, R$ {res['pnl_brl']:+.2f}", when)
        else:
            self._event("info", f"SAÍDA ({reason}) a {_px(fill.price)}", when)
        if reason != "sinal":
            self.wait_signal = self.last_signal

    def _sync_with_broker(self, now) -> None:
        """Registra no diário posições que a corretora encerrou sozinha (stop/alvo)."""
        trade = self.journal.open_trade_for(self.symbol, self.mode)
        pos = self.broker.position(self.symbol)
        if trade and pos is None:
            info = self.broker.closed_info(trade["ticket"]) if trade["ticket"] else None
            price = info.price if info else trade["entry_price"]
            reason = info.reason if info else "desconhecido"
            res = self.journal.close_trade(
                trade["id"], exit_time=info.time if info else now, exit_price=price,
                reason=reason, point_value_brl=self.cfg.point_value_brl,
                cost_per_side_brl=self.cfg.costs.per_contract_per_side_brl)
            self._event("info", f"SAÍDA ({reason}, pela corretora) a {_px(price)}: "
                                f"{_pts(res['points'])} pts, R$ {res['pnl_brl']:+.2f}", now)
            self.wait_signal = self.last_signal
        elif pos and not trade:
            self._event("warning", "Há uma posição aberta que não foi o agente que abriu. "
                                   "Ela será zerada no horário limite.", now)

    def _can_enter(self, now, signal: int) -> tuple[bool, str]:
        risk = self.cfg.risk
        if signal == 0:
            return False, "sem sinal"
        if self.wait_signal is not None:
            return False, "aguardando o sinal mudar"
        if not (risk.trading_start <= now.time() < risk.trading_end):
            return False, "fora do horário de entradas"
        day_pnl, day_trades = self.journal.day_stats(now, self.mode)
        if day_pnl <= -risk.daily_loss_limit_brl:
            return False, f"stop diário atingido (R$ {day_pnl:.2f})"
        if day_trades >= risk.max_trades_per_day:
            return False, f"limite de {risk.max_trades_per_day} operações no dia"
        return True, ""

    # ------------------------------------------------------------------- loop
    def step(self) -> bool:
        """Uma volta do loop. Retorna True quando processou um candle novo."""
        risk = self.cfg.risk
        now = self.broker.now()
        self._sync_with_broker(now)

        if self.broker.position(self.symbol) and now.time() >= risk.close_all_at:
            self._close("horário limite", now)

        candles = self.broker.candles(self.symbol, self.cfg.timeframe, LOOKBACK)
        if candles.empty:
            return False
        last = candles.index[-1]
        # Só candles NOVOS: às vezes o MT5 devolve um candle mais antigo que o anterior
        # (por exemplo enquanto monta o histórico, na abertura).
        if self.last_candle is not None and last <= self.last_candle:
            return False
        # Antes do primeiro candle fechado de hoje (pré-abertura, leilão), os dados
        # ainda são os de ontem e podem estar instáveis: não decide nada.
        if last.date() != now.date():
            if not self.waiting_open:
                self.waiting_open = True
                self._event("info", "Aguardando o primeiro candle de hoje fechar "
                                    "para começar a acompanhar o sinal.", now)
            return False
        self.waiting_open = False
        self.last_candle = last
        signal = int(self.strategy.signals(candles).iloc[-1])
        self.last_signal = signal
        self._log_candle(candles, signal)

        if not self.started:
            self.started = True
            if signal != 0:
                self.wait_signal = signal
                self._event("info", f"Iniciado com sinal {signal:+d} (candle das {last:%H:%M}): "
                                    "aguardando o sinal mudar antes da primeira entrada.", now)
        elif self.wait_signal is not None and signal != self.wait_signal:
            self.wait_signal = None

        pos = self.broker.position(self.symbol)
        if pos and signal != pos.side:
            self._close("sinal", now)
            pos = None

        if pos is None:
            ok, why = self._can_enter(now, signal)
            if ok:
                self._open(signal, candles, now)
            elif signal != 0 and why not in ("aguardando o sinal mudar", "sem sinal"):
                log.debug("Entrada bloqueada: %s", why)
        return True

    def _log_candle(self, candles, signal: int) -> None:
        """Mostra, a cada candle fechado, o sinal e os indicadores que o geraram."""
        if not self.log_candles:
            return
        nome = {1: "COMPRA (+1)", -1: "VENDA (-1)", 0: "FORA (0)"}[signal]
        detalhes = ""
        if hasattr(self.strategy, "indicators"):
            last = self.strategy.indicators(candles).iloc[-1]
            partes = [f"{k} {v:.1f}" if abs(v) < 100 else f"{k} {v:.0f}" for k, v in last.items()
                      if isinstance(v, (int, float)) and v == v]
            detalhes = " | " + ", ".join(partes) if partes else ""
        espera = " | aguardando o sinal mudar" if self.wait_signal is not None else ""
        log.info("Candle %s fechou a %.0f | sinal %s%s%s", f"{candles.index[-1]:%H:%M}",
                 candles["close"].iloc[-1], nome, detalhes, espera)

    def _open(self, side: int, candles, now) -> None:
        risk, tp = self.cfg.risk, self.cfg.strategy.take_profit_points
        fill = self.broker.open_position(self.symbol, side, risk.max_contracts,
                                         risk.max_loss_per_trade_points, tp,
                                         f"agente: {self.strategy.name}")
        pos = self.broker.position(self.symbol)
        ticket = pos.ticket if pos else fill.ticket
        stop = fill.price - risk.max_loss_per_trade_points * side
        target = fill.price + tp * side if tp else None
        self.journal.open_trade(
            mode=self.mode, strategy=self.strategy.name, symbol=self.symbol, side=side,
            contracts=risk.max_contracts, entry_time=fill.time, entry_price=fill.price,
            stop_price=stop, target_price=target, ticket=ticket,
            context=features_at(candles, candles.index[-1]))
        lado = "COMPRA" if side > 0 else "VENDA"
        alvo = f", alvo {_px(target)}" if target else ""
        self._event("info", f"ENTRADA {lado} {risk.max_contracts}x a {_px(fill.price)} "
                            f"(stop {_px(stop)}{alvo})", now)

    def shutdown(self, reason: str) -> None:
        if self.broker.position(self.symbol):
            self._close(reason, self.broker.now())


def run_live(agent: Agent, poll_seconds: float = 5.0, max_errors: int = 10,
             shadows: list[Agent] | None = None) -> None:
    """Roda até o arquivo PARAR aparecer ou até Ctrl+C.

    `shadows` são agentes de estratégias sombra (ordens simuladas). Um erro numa
    sombra nunca derruba o agente principal: depois de `max_errors` erros
    seguidos, só aquela sombra é desligada.
    """
    errors = 0
    shadows = list(shadows or [])
    shadow_errors = {id(s): 0 for s in shadows}
    log.info("Agente rodando. Para parar: Ctrl+C ou crie um arquivo chamado PARAR nesta pasta.")
    try:
        while not STOP_FILE.exists():
            try:
                if agent.step():
                    errors = 0  # só zera depois de processar um candle inteiro sem erro
            except Exception as e:  # rede, MT5 fechado etc.
                errors += 1
                agent._event("error", f"Erro ({errors}/{max_errors}): {e}")
                if errors >= max_errors:
                    agent._event("error", "Muitos erros seguidos. Encerrando o agente.")
                    break
            for sh in list(shadows):
                try:
                    if sh.step():
                        shadow_errors[id(sh)] = 0
                except Exception as e:
                    shadow_errors[id(sh)] += 1
                    n = shadow_errors[id(sh)]
                    sh._event("warning", f"Erro na sombra ({n}/{max_errors}): {e}")
                    if n >= max_errors:
                        sh._event("warning", "Muitos erros seguidos. Esta sombra foi desligada; "
                                             "o agente principal continua.")
                        shadows.remove(sh)
            systime.sleep(poll_seconds)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            for sh in shadows:
                try:
                    sh.shutdown("agente parado")
                except Exception as e:
                    sh._event("warning", f"Não foi possível encerrar a sombra: {e}")
            agent.shutdown("agente parado")
        finally:
            if STOP_FILE.exists():
                STOP_FILE.unlink()
            log.info("Agente encerrado.")


def run_replay(agent: Agent, shadows: list[Agent] | None = None) -> None:
    """Roda o agente (e as sombras, se houver) sobre um ReplayBroker até acabar o histórico."""
    broker = agent.broker
    shadows = shadows or []
    while not broker.finished:
        agent.step()
        for sh in shadows:
            sh.step()
        broker.advance()
    broker.i = len(broker.df) - 1
    for sh in shadows:
        sh.shutdown("fim do replay")
    agent.shutdown("fim do replay")
