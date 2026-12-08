# Conceitos básicos (etapa 2)

Um guia curto com o mínimo para entender o que o agente faz e ler os
resultados de um backtest.

## 1. O miniíndice (WIN)

- É um **contrato futuro** do Ibovespa. Você não compra ações: você aposta se
  o índice vai subir (**comprado**) ou cair (**vendido**).
- **1 ponto = R$ 0,20 por contrato.** Se você compra em 177.000 e vende em
  177.500, ganha 500 pontos, ou seja, R$ 100 com 1 contrato.
- O preço anda de 5 em 5 pontos. Esse passo mínimo se chama **tick**.
- O contrato vence a cada dois meses (meses pares). `WINZ26` é o de
  dezembro/2026. O `WIN$` é uma série contínua que emenda os contratos, boa para
  estudar o histórico.
- Quem vende não precisa ter o contrato antes. Ganhar com a queda é tão normal
  quanto ganhar com a alta.

## 2. Candles

Cada candle resume um período (no nosso caso, **5 minutos**) com 4 preços:

```
   máxima ─┬─
           │
  abertura ┤██  ← corpo: da abertura ao fechamento
           │██
fechamento ┤██
           │
   mínima ─┴─
```

Verde (ou vazado) = fechou acima da abertura. Vermelho (ou cheio) = fechou abaixo.

## 3. Médias móveis e a estratégia de cruzamento

A **média móvel de 9** é a média dos fechamentos dos últimos 9 candles. A cada
candle novo, ela "anda" um passo. Ela suaviza o ruído e mostra a direção.

- **Média rápida** (poucos candles, ex.: 9): reage logo.
- **Média lenta** (muitos candles, ex.: 21): reage devagar.

**Regra:** rápida acima da lenta, fica comprado. Rápida abaixo da lenta, fica
vendido.

- ✅ Funciona bem em dias de **tendência**, quando o preço anda numa direção.
- ❌ Sofre em dias **laterais**, quando as médias se cruzam várias vezes, cada
  cruzamento vira uma operação, e os custos e pequenos prejuízos se acumulam.

## 3b. Rompimento da faixa de abertura

Os primeiros minutos do pregão (ex.: 9h00 às 9h15) formam uma **faixa**, com a
máxima e a mínima desse período. Se um candle fechar **acima da máxima**, a
estratégia compra. Se fechar **abaixo da mínima**, vende. A ideia é que quem
"vence" a disputa da abertura costuma comandar o dia.

```bash
trader-agent backtest data/WIN_M5.csv --estrategia opening_range --abertura 15 --stop 500 --alvo 600
```

## 3c. Reversão à média do dia

É o oposto do cruzamento de médias. Em vez de seguir o movimento, ela aposta
que um movimento **exagerado** vai voltar pelo menos em parte.

- Calcula o **preço médio do dia** (desde a abertura).
- Mede o **esticão**: a distância do preço até essa média, em ATRs. O ATR é o
  quanto um candle costuma andar, então "5 ATRs" quer dizer "cinco candles
  típicos de distância".
- Preço muito **abaixo** da média do dia: compra. Muito **acima**: vende.
- Sai quando o preço volta a cruzar a média do dia, ou no stop.

Ela costuma ir bem em dias que vão e voltam, e mal em dias de tendência forte,
quando o preço estica e continua esticando.

```bash
trader-agent backtest data/WIN_M5.csv --estrategia day_reversion --esticao 5 --stop 300
```

No histórico de 2025 e 2026 ela foi a primeira ideia com resultado positivo
nos dois anos em parâmetros vizinhos (esticão de 5 a 6 ATRs, stop de 300 a 400
pontos), mas com ressalvas sérias: são só umas 100 operações por ano, o lucro
de 2026 depende de poucos dias, e fora dessa faixa estreita o resultado some.
Trate como **candidata em observação**, rodando como sombra, e não como
estratégia validada.

## 4. Gestão de risco (mais importante que a estratégia)

| Regra | O que faz | Padrão |
|---|---|---|
| Stop por operação | Zera a posição se perder X pontos | 150 pts (R$ 30) |
| Stop diário | Para de operar no dia ao perder R$ X | R$ 100 |
| Máximo de operações | Limita trades por dia | 5 |
| Horário | Só entra entre 9h15 e 17h e zera tudo às 17h50 | — |

Estratégias medianas sobrevivem com boa gestão de risco. Estratégias boas
quebram sem ela.

## 5. Backtest: lendo os números

O backtest roda a estratégia sobre o passado, candle a candle, como se fosse ao
vivo: decide no fechamento e executa na abertura do candle seguinte, pagando
custos e derrapagem.

| Métrica | O que significa | Referência |
|---|---|---|
| Taxa de acerto | % de operações com lucro | Sozinha não diz nada |
| Payoff | Ganho médio ÷ perda média | Acerto 35% com payoff 2,5 dá lucro |
| **Fator de lucro** | Soma dos ganhos ÷ soma das perdas | **< 1 perde dinheiro**; > 1,3 é interessante |
| Maior queda acumulada | Pior sequência de perdas desde um topo | Você aguentaria passar por ela? |
| Dias que bateram o stop diário | Quantas vezes o limite foi acionado | Muitos = estratégia ou parâmetros ruins |

A conta que importa: **lucro esperado por trade = acerto × ganho médio − erro × perda média − custos**.

## 6. A armadilha do *overfitting*

Se você testar 500 combinações de parâmetros, alguma vai parecer ótima **por
sorte**. É o agente "decorar o passado". Para se proteger:

1. **Separe os dados.** Escolha os parâmetros com um período (ex.: 2025) e
   **confirme** num período que não usou (ex.: 2026). Se o resultado desabar,
   era sorte.
2. **Prefira parâmetros "em platô".** Se 9/21 dá lucro mas 8/21 e 10/21 dão
   prejuízo, desconfie. Bons parâmetros têm vizinhos parecidos.
3. **Poucas regras.** Cada regra nova é mais uma chance de decorar o passado.

## 7. Comandos

```bash
# padrão do config (médias 9/21, stop 150)
trader-agent backtest data/WIN_M5.csv

# testando outros parâmetros
trader-agent backtest data/WIN_M5.csv --fast 20 --slow 50 --stop 200 --alvo 400

# separando os períodos (escolhe no primeiro, confirma no segundo)
trader-agent backtest data/WIN_M5.csv --fim 2026-01-01
trader-agent backtest data/WIN_M5.csv --inicio 2026-01-01

# salvando cada operação para analisar numa planilha
trader-agent backtest data/WIN_M5.csv --out data/operacoes.csv
```
