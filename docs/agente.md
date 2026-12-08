# O agente (etapa 3)

O agente usa a estratégia e as regras de risco do `config.yaml` para operar
**sozinho** na conta demo do MT5. Cada operação fica registrada no diário
(`data/diario.db`) junto com o contexto de mercado do momento da entrada.

## Antes de ligar

1. Faça `git pull` e `pip install -e ".[dev]"` no Windows.
2. No `config\config.yaml`, confira:
   - `trade_symbol: "WINZ26"`, o contrato vigente. O `WIN$` não aceita ordens.
     **Troque a cada vencimento** (meses pares, perto do dia 15). Depois do
     WINZ26 vem o WING27.
   - `strategy`, `risk` e `costs`, iguais aos que você testou no backtest.
3. No MT5: login na **conta demo** e o botão **Algotrading** ligado (verde).
4. **Adicione o contrato vigente** na *Observação do Mercado* (ex.: `WINZ26`).

## Ligar

```powershell
.venv\Scripts\activate
trader-agent run
```

Deixe a janela aberta durante o pregão. Você verá algo assim:

```
Conta 1290366443 (DEMO) | WINZ26 | Cruzamento de médias 9/21 | stop 150 pts | stop diário R$ 100
2026-12-01 09:20:00 INFO Iniciado com sinal +1: aguardando o sinal mudar antes da primeira entrada.
2026-12-01 10:05:03 INFO ENTRADA VENDA 1x a 177250 (stop 177400)
2026-12-01 10:41:07 INFO SAÍDA (sinal) a 176900: +350 pts, R$ +69.40
```

O mesmo registro fica em `logs\agente.log`.

## Desligar

- **Ctrl+C** na janela, ou
- crie um arquivo chamado `PARAR` (sem extensão) na pasta do projeto.

Nos dois casos, o agente **zera a posição aberta** antes de sair.

## Travas de segurança

| Trava | O que faz |
|---|---|
| Só conta demo | Recusa iniciar e recusa ordens se a conta for REAL |
| Stop na corretora | Toda entrada já vai com o stop (e o alvo) registrado no MT5. Se o PC desligar, a posição continua protegida |
| Início sem pressa | Ao ligar, espera o sinal **mudar** antes da primeira entrada, para não entrar atrasado |
| Stop diário e limite de operações | Lidos do diário, então valem mesmo se você reiniciar o agente no meio do dia |
| Horário limite | Zera tudo em `close_all_at` (padrão 17h50) |
| Muitos erros seguidos | Depois de 10 erros seguidos (MT5 fechado, sem internet), zera e encerra |
| Vencimento | Avisa quando faltarem menos de 5 dias para o contrato vencer, e recusa contrato vencido |

## Testar sem MT5 (no Mac): replay

O replay roda **exatamente o mesmo código do agente** sobre um CSV histórico,
candle a candle, como se fosse ao vivo:

```bash
trader-agent run --replay data/WIN_M5.csv --inicio 2026-11-01 --detalhes
```

O resultado deve ficar muito próximo do `backtest` no mesmo período. Os
testes automáticos conferem isso.

## O diário

`data/diario.db` é um banco SQLite. Para olhar no Python:

```python
from trader_agent.journal import Journal
t = Journal("data/diario.db").trades(mode="demo")
t[["entry_time", "side", "entry_price", "exit_reason", "pnl_brl", "hora", "atr14_pts"]]
```

Ou abra com o programa gratuito **DB Browser for SQLite**.

Você também pode **preencher o diário com o backtest**, para já ter centenas de
operações com contexto para a etapa 4:

```bash
trader-agent backtest data/WIN_M5.csv --diario data/diario.db
```

O contexto gravado em cada entrada: hora, minutos desde a abertura, gap de
abertura, amplitude e variação do dia até ali, posição do preço na amplitude
do dia, volatilidade (ATR 14), distância e inclinação da média de 20, variação
dos últimos 30 minutos e volume relativo.

## O relatório (etapa 4: aprender com as operações)

```powershell
trader-agent relatorio
```

Mostra os últimos 7 dias da conta demo e salva uma cópia em `relatorios/`.
Rode toda sexta depois do fechamento. O que ele traz:

- **Resumo**: resultado, taxa de acerto, fator de lucro, ganho e perda médios.
- **Por dia, por motivo de saída, compra x venda e por hora da entrada.**
- **As maiores perdas**, uma a uma, com o contexto de mercado na entrada.
- **Stop x volatilidade**: compara o stop com o ATR (o quanto um candle
  costuma andar) e conta quantos stops saíram em até 5 minutos.
- **Hipóteses**: faixas de contexto onde as perdas se concentram (por exemplo,
  "entradas nos primeiros 40 minutos perdem mais"). Só aparece com 30 ou mais
  operações, porque com menos qualquer padrão é coincidência.
- **Avisos e erros** que o agente registrou.

Opções úteis:

```powershell
trader-agent relatorio --dias 30                      # período maior
trader-agent relatorio --inicio 2026-12-01 --fim 2026-12-06
trader-agent relatorio --modo backtest --inicio 2025-01-01   # analisa um backtest gravado com --diario
```

**O relatório não muda o agente.** Ele levanta hipóteses. O caminho de uma
hipótese até virar regra é:

1. O relatório aponta um padrão.
2. Você testa a mudança no `backtest`, em um período **diferente** do que
   gerou a hipótese.
3. Se melhorar lá também, e os parâmetros vizinhos também funcionarem, você
   aprova e a regra entra no agente.

## Várias estratégias ao mesmo tempo: as "sombras"

A conta demo guarda **uma posição por ativo**, então só uma estratégia pode
enviar ordens de verdade no mini-índice. Para testar outras ideias ao mesmo
tempo, use estratégias **sombra**: elas rodam junto com a principal, recebem
os mesmos preços ao vivo, mas só **simulam** as operações. Nenhuma ordem
delas chega ao MT5.

Configure no `config/config.yaml` (há um exemplo comentado no
`config.example.yaml`):

```yaml
shadows:
  - name: medias-20-50
    strategy: {name: ma_cross, fast: 20, slow: 50}
    risk: {max_loss_per_trade_points: 500}
  - name: reversao-5atr
    strategy: {name: day_reversion, stretch_atr: 5}
    risk: {max_loss_per_trade_points: 300}
  - name: dolar-9-21
    symbol: "WDO$"
    trade_symbol: "WDOF27"
    point_value_brl: 10
    strategy: {name: ma_cross, fast: 9, slow: 21}
    risk: {max_loss_per_trade_points: 6}
    costs: {slippage_points: 0.5}
```

Cada sombra herda da configuração principal tudo o que ela não informar
(horários, stop diário, limite de operações etc.).

Ao rodar `trader-agent run`, as sombras aparecem na partida e no log com o
nome entre colchetes, por exemplo `[medias-20-50] ENTRADA COMPRA ...`. Um erro
numa sombra nunca para o agente principal: depois de 10 erros seguidos, só
aquela sombra é desligada.

Para comparar:

```powershell
trader-agent relatorio --comparar              # todas lado a lado, últimos 7 dias
trader-agent relatorio --modo sombra-medias-20-50   # relatório completo de uma sombra
```

Limitações das sombras:

- O preço de execução é uma estimativa (preço atual mais a derrapagem do
  config). O resultado real costuma ser um pouco pior.
- A posição simulada vive na memória. Se você reiniciar o agente com uma
  operação sombra aberta, ela é encerrada no diário como "desconhecido", sem
  resultado.

### Mini-dólar (WDO)

O mini-dólar entra como sombra, com ativo e valores próprios:

- 1 ponto = R$ 10 por contrato, e o preço anda de 0,5 em 0,5 ponto. Um stop de
  6 pontos equivale a R$ 60.
- O contrato vence **todo mês** (no mini-índice é a cada dois meses). Em
  dezembro de 2026 o contrato negociado é o `WDOF27`. Confira o nome na janela
  "Observação do Mercado" do MT5 e troque no começo de cada mês.

Antes de ligar a sombra, baixe o histórico e rode o backtest com os valores
dela:

```powershell
trader-agent download --symbol "WDO$"
trader-agent backtest data/WDO_M5.csv --sombra dolar-9-21
```

O replay (`run --replay`) roda as sombras do mesmo ativo do CSV e ignora as
de outro ativo.
