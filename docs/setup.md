# Guia de instalação

Este guia leva você do zero até o comando `trader-agent check` mostrando a
cotação do miniíndice na sua conta demo.

## 1. Conta na corretora (Clear)

Qualquer corretora brasileira que ofereça o MetaTrader 5 conectado à B3 serve.
Recomendamos a Clear porque a página dela confirma o MT5 e a conta demo.
A Rico chegou a ser considerada, mas em novembro de 2026 o MT5 não aparecia na
lista de plataformas dela.

1. Abra uma conta na Clear.
2. Na área do cliente, contrate o **MetaTrader 5** com **conta demo**
   (R$ 9,90/mês segundo o site da Clear em 2026; a conta real é gratuita).
3. Anote o **número da conta demo**, a **senha** e o **nome do servidor** que
   aparecem na ativação. Você vai precisar deles no passo 4.

> Os nomes de menu mudam com o tempo. Se não encontrar, procure por
> "MetaTrader" ou "Plataformas" na área do cliente, ou fale com o atendimento.

## 2. Windows para rodar o MT5

Escolha uma das opções:

**Opção A: máquina virtual no Mac (bom para começar)**
- Em Macs com chip Apple (M1 a M4), use o **Parallels Desktop** (pago) ou o
  **UTM** (gratuito) com Windows 11 para ARM.
- O Windows 11 ARM roda programas x64 por emulação, o que inclui o MT5. Use o
  **instalador x64 do Python** (python.org → Windows installer 64-bit), porque a
  biblioteca `MetaTrader5` não tem versão ARM.
- Limitação: o Mac precisa ficar ligado durante o pregão.

**Opção B: VPS Windows na nuvem (melhor para o agente rodar sozinho)**
- Um servidor Windows alugado, ligado 24h. Prefira provedores com servidor em
  São Paulo, perto da B3.
- Fica para a etapa 4, quando o agente rodar por semanas.

## 3. Instalar o MT5 e o Python no Windows

1. Baixe o MetaTrader 5 **pelo site da corretora** (não pelo site da MetaQuotes),
   assim ele já vem com os servidores da corretora.
2. Abra o MT5, faça login com a conta demo e confirme que o **WIN$** aparece na
   janela *Observação do Mercado* (Ctrl+M).
3. Em *Ferramentas → Opções → Expert Advisors*, marque **Permitir negociação
   algorítmica**. Nesta etapa só lemos dados, mas isso será necessário depois.
4. Instale o **Python 3.11 ou mais novo** (x64), marcando *Add python.exe to PATH*.
5. Instale o **Git** (git-scm.com) e clone o repositório:

```powershell
git clone https://github.com/Ducatti/smart-trader-agent.git
cd smart-trader-agent
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

## 4. Configurar

```powershell
copy config\config.example.yaml config\config.yaml
```

Abra `config\config.yaml` e preencha a seção `mt5`. Se o terminal MT5 já
estiver aberto e logado na conta demo, você pode deixar tudo vazio.

A senha não precisa ficar no arquivo. Você pode defini-la só na sessão:

```powershell
$env:MT5_PASSWORD = "sua-senha"
```

O `config.yaml` não vai para o GitHub (está no `.gitignore`).

## 5. Testar

Com o MT5 aberto:

```powershell
trader-agent check
```

Saída esperada (valores ilustrativos):

```
Conectado: conta 1234567 (DEMO) em ClearInvestimentos-DEMO
Saldo: 100,000.00 BRL
WIN$: último 158250.0  compra 158245.0  venda 158250.0  (2026-12-01 10:30:05, horário do servidor)
```

Se aparecer **REAL** no lugar de **DEMO**, pare e troque para a conta demo no MT5.

Depois exporte o histórico para a etapa 2:

```powershell
trader-agent download --count 50000
```

Copie o arquivo `data\WIN_M5.csv` para a pasta `data/` do projeto no Mac (pela
pasta compartilhada do Parallels/UTM, por exemplo) e confira:

```bash
trader-agent summary data/WIN_M5.csv
```

## 6. No Mac (para estudar e fazer backtests)

```bash
git clone https://github.com/Ducatti/smart-trader-agent.git
cd smart-trader-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

No Mac, a biblioteca do MT5 não é instalada. Isso é esperado: os comandos
`check` e `download` só funcionam no Windows.

## Problemas comuns

| Mensagem | Causa provável |
|---|---|
| `Falha ao conectar no MT5` | Terminal MT5 fechado, ou login/servidor errados no `config.yaml` |
| `Ativo 'WIN$' não encontrado` | O nome do ativo é diferente na sua corretora. Veja na *Observação do Mercado* |
| `A biblioteca MetaTrader5 não está instalada` | Você está no Mac, ou instalou o Python ARM no Windows. Use o Python x64 |
