"""Conexão com o terminal MetaTrader 5 instalado no Windows.

A biblioteca `MetaTrader5` conversa com o terminal MT5 aberto na mesma
máquina. Por isso este módulo só funciona no Windows (ou numa máquina virtual
/ VPS Windows).

Envio de ordens: só é permitido em conta DEMO. Em conta real, `open_position`
e `close_position` recusam a operação (trava de segurança desta fase).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd

from trader_agent.broker.base import AccountSummary, ClosedInfo, Fill, Position
from trader_agent.config import MT5Config, Timeframe
from trader_agent.data import normalize_candles

try:  # a biblioteca não existe fora do Windows
    import MetaTrader5 as mt5
except ImportError:  # pragma: no cover - depende do sistema operacional
    mt5 = None


class MT5Error(RuntimeError):
    pass


@dataclass
class Quote:
    symbol: str
    time: datetime
    bid: float
    ask: float
    last: float


def _require_mt5():
    if mt5 is None:
        raise MT5Error(
            "A biblioteca MetaTrader5 não está instalada. Ela só funciona no Windows: "
            "rode este comando dentro da máquina virtual ou do VPS Windows."
        )
    return mt5


def _server_time(epoch: float) -> datetime:
    """O MT5 entrega horários no fuso do servidor; não aplicamos fuso local."""
    return datetime.fromtimestamp(epoch, tz=timezone.utc).replace(tzinfo=None)


def safe_comment(text: str, max_len: int = 25) -> str:
    """O MT5 só aceita comentários curtos e sem acentos/símbolos especiais."""
    import re
    import unicodedata

    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    ascii_text = re.sub(r"[^A-Za-z0-9 _./-]", "", ascii_text)
    return ascii_text.strip()[:max_len]


MAGIC = 20261128  # identifica as ordens enviadas por este agente


class MT5Client:
    """Uso: `with MT5Client(cfg.mt5) as client: client.quote("WIN$")`."""

    def __init__(self, config: MT5Config):
        self.config = config

    def __enter__(self) -> "MT5Client":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.disconnect()

    def connect(self) -> None:
        lib = _require_mt5()
        kwargs = {}
        if self.config.terminal_path:
            kwargs["path"] = self.config.terminal_path
        if self.config.login:
            kwargs.update(
                login=self.config.login,
                password=self.config.resolved_password(),
                server=self.config.server,
            )
        if not lib.initialize(**kwargs):
            raise MT5Error(f"Falha ao conectar no MT5: {lib.last_error()}")

    def disconnect(self) -> None:
        if mt5 is not None:
            mt5.shutdown()

    def account(self) -> AccountSummary:
        info = _require_mt5().account_info()
        if info is None:
            raise MT5Error(f"Não foi possível ler a conta: {mt5.last_error()}")
        return AccountSummary(
            login=info.login,
            server=info.server,
            name=info.name,
            balance=info.balance,
            currency=info.currency,
            is_demo=info.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO,
        )

    def _select(self, symbol: str) -> None:
        if not _require_mt5().symbol_select(symbol, True):
            raise MT5Error(
                f"Ativo '{symbol}' não encontrado. Confira o nome na janela "
                f"'Observação do Mercado' do MT5. Erro: {mt5.last_error()}"
            )

    def quote(self, symbol: str) -> Quote:
        self._select(symbol)
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            raise MT5Error(f"Sem cotação para {symbol}: {mt5.last_error()}")
        return Quote(
            symbol=symbol,
            # O MT5 entrega o horário no fuso do servidor da corretora (não em UTC),
            # por isso convertemos sem aplicar fuso local.
            time=_server_time(tick.time),
            bid=tick.bid,
            ask=tick.ask,
            last=tick.last,
        )

    def candles(self, symbol: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        """Últimos `count` candles já fechados (sem o candle em formação).

        Os horários vêm no fuso do servidor da corretora.
        """
        self._select(symbol)
        tf = getattr(mt5, f"TIMEFRAME_{timeframe}")
        rates = mt5.copy_rates_from_pos(symbol, tf, 1, count)
        if rates is None or len(rates) == 0:
            raise MT5Error(f"Sem histórico para {symbol} {timeframe}: {mt5.last_error()}")
        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        return normalize_candles(df.set_index("time"))

    # ------------------------------------------------------------------
    # Funções usadas pelo agente (etapa 3)
    # ------------------------------------------------------------------

    ref_symbol = "WIN$"  # ativo usado como "relógio" do servidor

    def now(self) -> datetime:
        """Horário do servidor, pelo último tick do ativo de referência."""
        tick = _require_mt5().symbol_info_tick(self.ref_symbol)
        if tick is None:
            raise MT5Error(f"Não foi possível ler o horário do servidor: {mt5.last_error()}")
        return _server_time(tick.time)

    def price(self, symbol: str, side: int) -> float:
        """Preço para comprar (ask) ou vender (bid); usa o último negócio se não houver oferta."""
        q = self.quote(symbol)
        px = q.ask if side > 0 else q.bid
        px = px or q.last
        if not px:
            raise MT5Error(f"Sem preço para {symbol} agora")
        return px

    def position(self, symbol: str) -> Position | None:
        positions = _require_mt5().positions_get(symbol=symbol)
        if not positions:
            return None
        p = positions[0]  # conta netting: no máximo uma posição por ativo
        side = 1 if p.type == mt5.POSITION_TYPE_BUY else -1
        return Position(ticket=p.ticket, side=side, volume=int(p.volume),
                        price=p.price_open, sl=p.sl, tp=p.tp)

    def algo_trading_enabled(self) -> bool:
        """Botão "Algo Trading" do MT5 ligado (sem ele toda ordem é recusada, código 10027)."""
        info = _require_mt5().terminal_info()
        return bool(info and info.trade_allowed)

    def _require_demo(self) -> None:
        if not self.account().is_demo:
            raise MT5Error("Conta REAL detectada. Nesta fase o agente só envia ordens em conta DEMO.")

    def _filling(self, symbol: str) -> int:
        mode = mt5.symbol_info(symbol).filling_mode
        if mode & 1:   # SYMBOL_FILLING_FOK
            return mt5.ORDER_FILLING_FOK
        if mode & 2:   # SYMBOL_FILLING_IOC
            return mt5.ORDER_FILLING_IOC
        return mt5.ORDER_FILLING_RETURN

    def _round_price(self, symbol: str, price: float) -> float:
        tick = mt5.symbol_info(symbol).trade_tick_size or 5
        return round(round(price / tick) * tick, 2)

    def _send(self, request: dict) -> Fill:
        result = mt5.order_send(request)
        if result is None:
            raise MT5Error(f"Ordem não enviada: {mt5.last_error()}")
        if result.retcode not in (mt5.TRADE_RETCODE_DONE, mt5.TRADE_RETCODE_PLACED):
            raise MT5Error(f"Ordem recusada (código {result.retcode}): {result.comment}")
        price = result.price or request["price"]
        return Fill(ticket=result.order, price=price, time=self.now())

    def open_position(self, symbol: str, side: int, volume: int, sl_points: float,
                      tp_points: float | None, comment: str) -> Fill:
        self._require_demo()
        self._select(symbol)
        tick = mt5.symbol_info_tick(symbol)
        price = tick.ask if side > 0 else tick.bid
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": float(volume),
            "type": mt5.ORDER_TYPE_BUY if side > 0 else mt5.ORDER_TYPE_SELL,
            "price": price,
            "sl": self._round_price(symbol, price - sl_points * side),
            "tp": self._round_price(symbol, price + tp_points * side) if tp_points else 0.0,
            "deviation": 20,
            "magic": MAGIC,
            "comment": safe_comment(comment),
            "type_time": mt5.ORDER_TIME_DAY,
            "type_filling": self._filling(symbol),
        }
        return self._send(request)

    def close_position(self, symbol: str, comment: str) -> Fill:
        self._require_demo()
        pos = self.position(symbol)
        if pos is None:
            raise MT5Error(f"Não há posição aberta em {symbol} para fechar")
        tick = mt5.symbol_info_tick(symbol)
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": float(pos.volume),
            "type": mt5.ORDER_TYPE_SELL if pos.side > 0 else mt5.ORDER_TYPE_BUY,
            "position": pos.ticket,
            "price": tick.bid if pos.side > 0 else tick.ask,
            "deviation": 20,
            "magic": MAGIC,
            "comment": safe_comment(comment),
            "type_time": mt5.ORDER_TIME_DAY,
            "type_filling": self._filling(symbol),
        }
        return self._send(request)

    def closed_info(self, ticket: int) -> ClosedInfo | None:
        deals = _require_mt5().history_deals_get(position=ticket)
        if not deals:
            return None
        exits = [d for d in deals if d.entry in (mt5.DEAL_ENTRY_OUT, mt5.DEAL_ENTRY_OUT_BY)]
        if not exits:
            return None
        last = exits[-1]
        reasons = {getattr(mt5, "DEAL_REASON_SL", -1): "stop",
                   getattr(mt5, "DEAL_REASON_TP", -2): "alvo"}
        return ClosedInfo(time=_server_time(last.time), price=last.price,
                          reason=reasons.get(last.reason, "corretora"))

    def days_to_expiration(self, symbol: str) -> float | None:
        info = _require_mt5().symbol_info(symbol)
        if info is None or not info.expiration_time:
            return None
        return (_server_time(info.expiration_time) - self.now()).total_seconds() / 86400
