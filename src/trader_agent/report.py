"""Relatório do diário: o que funcionou, o que deu errado e em que contexto.

É a base do "aprendizado" do agente (etapa 4). O relatório NÃO muda nada
sozinho: ele mostra onde as perdas se concentram e levanta hipóteses. Cada
hipótese precisa ser testada no backtest, em um período diferente, antes de
virar regra.

Uso: `trader-agent relatorio` (últimos 7 dias da conta demo).
"""

from __future__ import annotations

import pandas as pd

# contexto gravado na entrada -> nome amigável
FEATURE_LABELS = {
    "minutos_desde_abertura": "Minutos desde a abertura",
    "gap_abertura_pts": "Gap de abertura (pts)",
    "amplitude_dia_pts": "Amplitude do dia até a entrada (pts)",
    "posicao_na_amplitude": "Posição do preço na amplitude do dia (0 = mínima, 1 = máxima)",
    "variacao_dia_pts": "Variação do dia até a entrada (pts)",
    "atr14_pts": "Volatilidade (ATR 14, pts)",
    "dist_media20_pts": "Distância do preço para a média de 20 (pts)",
    "inclinacao_media20_pts": "Inclinação da média de 20 (pts)",
    "variacao_30min_pts": "Variação dos últimos 30 minutos (pts)",
    "volume_relativo": "Volume relativo",
}
MIN_TRADES_FOR_PATTERNS = 30   # abaixo disso, padrões são só ruído
MIN_TRADES_PER_BUCKET = 10


def _brl(v: float) -> str:
    return f"R$ {v:+,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _table(headers: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _group_rows(trades: pd.DataFrame, key) -> list[list]:
    rows = []
    for name, g in trades.groupby(key, sort=True):
        wins = (g["pnl_brl"] > 0).mean() * 100
        rows.append([name, len(g), f"{wins:.0f}%", _brl(g["pnl_brl"].mean()), _brl(g["pnl_brl"].sum())])
    return rows


def _num(v: float) -> str:
    return f"{v:.2f}" if abs(v) < 10 else f"{v:.0f}"


def _range_label(bucket, all_buckets) -> str:
    if bucket == all_buckets[0]:
        return f"abaixo de {_num(bucket.right)}"
    if bucket == all_buckets[-1]:
        return f"acima de {_num(bucket.left)}"
    return f"entre {_num(bucket.left)} e {_num(bucket.right)}"


GROUP_HEADERS = ["Operações", "Acerto", "Média por operação", "Total"]


def select_period(trades: pd.DataFrame, inicio=None, fim=None, days: int = 7) -> tuple[pd.DataFrame, pd.Timestamp, pd.Timestamp]:
    """Operações ENCERRADAS com entrada em [inicio, fim). Padrão: últimos `days` dias com dados."""
    t = trades[trades["exit_time"].notna()].copy()
    t["entry_time"] = pd.to_datetime(t["entry_time"])
    t["exit_time"] = pd.to_datetime(t["exit_time"])
    if fim is None:
        last = t["entry_time"].max() if not t.empty else pd.Timestamp.now()
        fim = last.normalize() + pd.Timedelta(days=1)
    fim = pd.Timestamp(fim)
    inicio = pd.Timestamp(inicio) if inicio is not None else fim - pd.Timedelta(days=days)
    t = t[(t["entry_time"] >= inicio) & (t["entry_time"] < fim)]
    return t.sort_values("entry_time").reset_index(drop=True), inicio, fim


def feature_patterns(trades: pd.DataFrame) -> list[dict]:
    """Para cada item do contexto, divide as operações em 3 faixas e compara o resultado.

    Devolve as faixas claramente piores que o resto: são as "hipóteses".
    """
    out = []
    if len(trades) < MIN_TRADES_FOR_PATTERNS:
        return out
    overall = trades["pnl_brl"].mean()
    for col, label in FEATURE_LABELS.items():
        if col not in trades or trades[col].notna().sum() < MIN_TRADES_FOR_PATTERNS:
            continue
        try:
            buckets = pd.qcut(trades[col], 3, duplicates="drop")
        except ValueError:
            continue
        stats = trades.groupby(buckets, observed=True)["pnl_brl"].agg(["count", "mean", "sum"])
        if len(stats) < 2:
            continue
        worst = stats["mean"].idxmin()
        w = stats.loc[worst]
        rest = trades[buckets != worst]["pnl_brl"]
        if w["count"] < MIN_TRADES_PER_BUCKET or w["mean"] >= 0 or rest.empty:
            continue
        gap = rest.mean() - w["mean"]
        in_worst = trades[buckets == worst]["pnl_brl"]
        # erro padrão da diferença: se a diferença for menor que 2 erros, é ruído
        se = (in_worst.var() / len(in_worst) + rest.var() / len(rest)) ** 0.5
        if not se or gap < 2 * se:
            continue
        out.append({"feature": col, "label": label, "faixa": _range_label(worst, stats.index),
                    "n": int(w["count"]), "media": float(w["mean"]), "total": float(w["sum"]),
                    "media_resto": float(rest.mean()), "media_geral": float(overall), "gap": float(gap)})
    return sorted(out, key=lambda h: -h["gap"])


def build_report(trades: pd.DataFrame, events: pd.DataFrame | None, inicio, fim, mode: str) -> str:
    L: list[str] = []
    last_day = (fim - pd.Timedelta(days=1)).date()
    L.append(f"# Relatório do agente: {inicio.date():%d/%m/%Y} a {last_day:%d/%m/%Y} (modo {mode})")
    if trades.empty:
        L.append("\nNenhuma operação encerrada neste período.")
        return "\n".join(L) + "\n"

    pnl = trades["pnl_brl"]
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    pf = wins.sum() / -losses.sum() if losses.sum() < 0 else float("inf")
    daily = trades.groupby(trades["entry_time"].dt.date)["pnl_brl"].sum()
    L.append("\n## Resumo\n")
    L.append(_table(["", ""], [
        ["Operações", len(trades)],
        ["Resultado", _brl(pnl.sum())],
        ["Taxa de acerto", f"{len(wins) / len(trades) * 100:.0f}% ({len(wins)} ganhos, {len(losses)} perdas)"],
        ["Fator de lucro (ganhos ÷ perdas)", "sem perdas" if pf == float("inf") else f"{pf:.2f}"],
        ["Ganho médio", _brl(wins.mean()) if len(wins) else "-"],
        ["Perda média", _brl(losses.mean()) if len(losses) else "-"],
        ["Melhor operação", _brl(pnl.max())],
        ["Pior operação", _brl(pnl.min())],
        ["Dias operados", f"{len(daily)} ({(daily > 0).sum()} positivos, {(daily <= 0).sum()} negativos)"],
    ]))

    L.append("\n## Por dia\n")
    L.append(_table(["Dia", *GROUP_HEADERS], [
        [f"{d:%d/%m} ({'seg ter qua qui sex sáb dom'.split()[d.weekday()]})", *r[1:]]
        for d, r in ((r[0], r) for r in _group_rows(trades, trades["entry_time"].dt.date))]))

    L.append("\n## Por motivo de saída\n")
    L.append(_table(["Saída", *GROUP_HEADERS], _group_rows(trades, "exit_reason")))

    L.append("\n## Compra x venda\n")
    L.append(_table(["Lado", *GROUP_HEADERS],
                    _group_rows(trades, trades["side"].map({1: "Compra", -1: "Venda"}))))

    L.append("\n## Por hora da entrada\n")
    L.append(_table(["Hora", *GROUP_HEADERS],
                    [[f"{h:02d}h", *r] for h, *r in _group_rows(trades, trades["entry_time"].dt.hour)]))

    worst = trades[trades["pnl_brl"] < 0].nsmallest(10, "pnl_brl")
    if not worst.empty:
        L.append(f"\n## As {len(worst)} maiores perdas\n" if len(worst) > 1 else "\n## A perda do período\n")
        cols = [("atr14_pts", "ATR"), ("dist_media20_pts", "Dist. média 20"),
                ("variacao_30min_pts", "Var. 30 min"), ("posicao_na_amplitude", "Pos. na amplitude")]
        cols = [(c, n) for c, n in cols if c in trades]
        rows = []
        for _, t in worst.iterrows():
            dur = (t["exit_time"] - t["entry_time"]).total_seconds() / 60
            rows.append([f"{t['entry_time']:%d/%m %H:%M}", "Compra" if t["side"] > 0 else "Venda",
                         t["exit_reason"], f"{dur:.0f} min", f"{t['points']:+.0f}", _brl(t["pnl_brl"]),
                         *[("-" if pd.isna(t[c]) else f"{t[c]:.2f}" if abs(t[c]) < 10 else f"{t[c]:.0f}")
                           for c, _ in cols]])
        L.append(_table(["Entrada", "Lado", "Saída", "Duração", "Pontos", "Resultado",
                         *[n for _, n in cols]], rows))
        quick = trades[(trades["exit_reason"] == "stop")
                       & ((trades["exit_time"] - trades["entry_time"]).dt.total_seconds() <= 300)]
        if len(quick):
            L.append(f"\n{len(quick)} de {int((trades['exit_reason'] == 'stop').sum())} stops aconteceram em até "
                     "5 minutos depois da entrada. Stop muito rápido costuma indicar stop curto demais "
                     "para a volatilidade do momento (compare com a coluna ATR).")

    if "atr14_pts" in trades and trades["stop_price"].notna().any():
        dist = (trades["entry_price"] - trades["stop_price"]).abs().median()
        atr = trades["atr14_pts"].median()
        if atr and atr == atr:
            L.append(f"\nStop típico: {dist:.0f} pts. ATR típico na entrada: {atr:.0f} pts (o quanto um candle "
                     f"costuma andar). O stop equivale a {dist / atr:.1f} candle(s) de movimento normal."
                     + (" Abaixo de 1, o stop tende a ser acionado pelo sobe e desce comum, "
                        "mesmo quando a direção estava certa." if dist / atr < 1 else ""))

    L.append("\n## Onde as perdas se concentram (hipóteses)\n")
    if len(trades) < MIN_TRADES_FOR_PATTERNS:
        L.append(f"Ainda são só {len(trades)} operações. Com menos de {MIN_TRADES_FOR_PATTERNS}, qualquer "
                 "padrão seria coincidência, então esta seção fica vazia por enquanto. "
                 "Deixe o agente rodar mais dias, ou use `--inicio` para analisar um período maior.")
    else:
        hyps = feature_patterns(trades)
        if not hyps:
            L.append("Nenhuma faixa de contexto ficou claramente pior que as outras neste período.")
        for i, h in enumerate(hyps[:5], 1):
            L.append(f"{i}. **{h['label']}** {h['faixa']}: {h['n']} operações, média de "
                     f"{_brl(h['media'])} por operação (total {_brl(h['total'])}). "
                     f"Nas demais operações a média foi {_brl(h['media_resto'])}.")
        if hyps:
            L.append("\n**Atenção:** isto são hipóteses, não regras. Procurar padrões em poucas operações "
                     "sempre encontra algum por acaso. Antes de mudar o agente, teste a ideia no backtest "
                     "em um período que **não** foi usado para encontrá-la.")

    if events is not None and not events.empty:
        L.append("\n## Avisos e erros do agente\n")
        ev = events.copy()
        ev["message"] = ev["message"].str.replace(r"\(\d+/\d+\)", "", regex=True).str.strip()
        counts = ev.groupby(["level", "message"]).size().sort_values(ascending=False)
        L.append(_table(["Nível", "Mensagem", "Vezes"],
                        [[lvl, msg, n] for (lvl, msg), n in counts.head(10).items()]))
    return "\n".join(L) + "\n"


def build_comparison(all_trades: pd.DataFrame, inicio=None, fim=None, days: int = 7) -> str:
    """Tabela comparando a estratégia principal (demo/replay) e cada sombra no mesmo período."""
    if all_trades.empty:
        return "O diário ainda não tem operações.\n"
    live = all_trades[all_trades["mode"] != "backtest"]
    trades, inicio, fim = select_period(live, inicio, fim, days)
    last_day = (fim - pd.Timedelta(days=1)).date()
    L = [f"# Comparação de estratégias: {inicio.date():%d/%m/%Y} a {last_day:%d/%m/%Y}\n"]
    if trades.empty:
        return L[0] + "\nNenhuma operação encerrada neste período.\n"
    rows = []
    for mode, g in trades.groupby("mode", sort=False):
        pnl = g["pnl_brl"]
        gains, losses = pnl[pnl > 0].sum(), -pnl[pnl <= 0].sum()
        daily = g.groupby(g["entry_time"].dt.date)["pnl_brl"].sum()
        tipo = "simulada" if mode.startswith("sombra-") else "principal"
        rows.append((pnl.sum(), [mode.removeprefix("sombra-"), tipo, g["strategy"].iloc[-1],
                                 g["symbol"].iloc[-1], len(g), f"{(pnl > 0).mean() * 100:.0f}%",
                                 "sem perdas" if not losses else f"{gains / losses:.2f}",
                                 _brl(daily.min()), _brl(pnl.sum())]))
    rows.sort(key=lambda r: -r[0])
    L.append(_table(["Nome", "Tipo", "Estratégia", "Ativo", "Operações", "Acerto", "Fator de lucro",
                     "Pior dia", "Resultado"], [r for _, r in rows]))
    L.append("\nAs sombras são simuladas com os preços ao vivo: o resultado real tende a ser um "
             "pouco pior. Poucos dias não bastam para escolher uma vencedora: compare por algumas "
             "semanas e confirme no backtest antes de promover uma sombra a principal.")
    return "\n".join(L) + "\n"
