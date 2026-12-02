# smart-trader-agent

Agente autônomo e parametrizável para operar **miniíndice (WIN)** na B3 através do
**MetaTrader 5**, escrito em Python.

> ⚠️ Projeto em fase de estudo. Opere **apenas em conta demo** até o agente ter
> resultados consistentes no simulador. Day trade envolve risco de perdas maiores
> que o capital investido.

## Roteiro

| Etapa | Objetivo | Status |
|---|---|---|
| 1. Corretora e ambiente | Conta demo (Clear + MT5), projeto Python, leitura de cotações e exportação de histórico | concluída |
| 2. Primeira estratégia | Conceitos básicos, estratégia simples com parâmetros, backtest em dados históricos | concluída (nenhuma vantagem robusta ainda) |
| 3. O agente | Sinal → gestão de risco → execução, configuração e diário detalhado de cada trade | **em andamento** |
| 4. Demo + aprendizado | Operar semanas no simulador, relatório semanal de erros, ajustes validados | em andamento (relatório pronto) |

## Como o projeto se divide entre Mac e Windows

A biblioteca oficial do MetaTrader 5 para Python só funciona no **Windows**. Então:

- **Mac**: você programa, estuda e roda os backtests com arquivos CSV.
- **Windows** (máquina virtual Parallels/UTM ou VPS na nuvem): roda o terminal MT5 e
  o agente, que lê cotações e, a partir da etapa 3, envia ordens.

```
Windows (MT5)                         Mac
  trader-agent download  ──CSV──▶   trader-agent summary / backtest
  trader-agent check
```

## Instalação

O passo a passo completo (conta na corretora, MT5, Windows no Mac, Python) está em
**[docs/setup.md](docs/setup.md)**. Resumo:

```bash
python3 -m venv .venv
source .venv/bin/activate          # no Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp config/config.example.yaml config/config.yaml
pytest                             # roda os testes
```

## Comandos

| Comando | Onde | O que faz |
|---|---|---|
| `trader-agent check` | Windows | Conecta no MT5, mostra a conta (avisa se for REAL) e a cotação do WIN |
| `trader-agent download --count 50000` | Windows | Exporta candles para `data/WIN_M5.csv` |
| `trader-agent summary data/WIN_M5.csv` | Mac ou Windows | Resume o arquivo: período, pregões, amplitude média por dia |
| `trader-agent run` | Windows | Liga o agente na conta demo. Veja [docs/agente.md](docs/agente.md) |
| `trader-agent run --replay data/WIN_M5.csv` | Mac ou Windows | Roda o agente sobre o histórico, sem MT5 |
| `trader-agent backtest data/WIN_M5.csv` | Mac ou Windows | Testa a estratégia no histórico com custos, stop e limites de risco. Veja [docs/conceitos.md](docs/conceitos.md) |
| `trader-agent relatorio` | Mac ou Windows | Analisa o diário: resultados da semana, maiores perdas e hipóteses. Veja [docs/agente.md](docs/agente.md) |
| `trader-agent relatorio --comparar` | Mac ou Windows | Compara a estratégia principal com as estratégias sombra (simuladas ao vivo, inclusive mini-dólar) |

## Estrutura

```
config/config.example.yaml   parâmetros do agente (ativo, tempo gráfico, limites de risco)
src/trader_agent/
  config.py                  leitura e validação da configuração
  data.py                    formato padrão dos candles e CSV
  strategy/ma_cross.py       estratégia de cruzamento de médias
  backtest.py                simulação candle a candle e métricas
  agent.py                   o agente: loop, regras de risco e travas de segurança
  journal.py                 diário de operações (SQLite)
  features.py                contexto de mercado gravado em cada entrada
  broker/replay.py           corretora simulada a partir de um CSV
  broker/mt5.py              conexão com o MetaTrader 5 (ordens só em conta demo)
  cli.py                     comandos de linha de comando
tests/                       testes automáticos (rodam no Mac)
docs/setup.md                guia de instalação
docs/conceitos.md            conceitos básicos e como ler um backtest
docs/agente.md               como ligar, desligar e acompanhar o agente
```
