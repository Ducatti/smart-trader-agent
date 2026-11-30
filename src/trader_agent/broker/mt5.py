"""Conexão com o terminal MetaTrader 5 instalado no Windows.

A biblioteca `MetaTrader5` conversa com o terminal MT5 aberto na mesma
máquina. Por isso este módulo só funciona no Windows (ou numa máquina virtual
/ VPS Windows). Nesta etapa ele apenas LÊ dados: não envia ordens.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd

from trader_agent.config import MT5Config, Timeframe
from trader_agent.data import normalize_candles

try:  # a biblioteca não existe fora do Windows
    import MetaTrader5 as mt5
except ImportError:  # pragma: no cover - depende do sistema operacional
    mt5 = None


class MT5Error(RuntimeError):
    pass


@dataclass
class AccountSummary:
    login: int
    server: str
    name: str
    balance: float
    currency: str
    is_demo: bool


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
            time=datetime.fromtimestamp(tick.time, tz=timezone.utc).replace(tzinfo=None),
            bid=tick.bid,
            ask=tick.ask,
            last=tick.last,
        )

    def candles(self, symbol: str, timeframe: Timeframe, count: int) -> pd.DataFrame:
        """Últimos `count` candles. Os horários vêm no fuso do servidor da corretora."""
        self._select(symbol)
        tf = getattr(mt5, f"TIMEFRAME_{timeframe}")
        rates = mt5.copy_rates_from_pos(symbol, tf, 0, count)
        if rates is None or len(rates) == 0:
            raise MT5Error(f"Sem histórico para {symbol} {timeframe}: {mt5.last_error()}")
        df = pd.DataFrame(rates)
        df["time"] = pd.to_datetime(df["time"], unit="s")
        return normalize_candles(df.set_index("time"))
