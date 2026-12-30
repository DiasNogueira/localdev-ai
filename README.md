# LocalDev AI 🤖📱

Agente de programação **100% offline** para hardware fraco: o modelo
(Qwen2.5-Coder 0.5B GGUF) roda no **celular** via `llama-server`, e o agente
com ferramentas (ler, buscar, editar, criar, rodar comando) roda no **PC**.
Foco em HTML, CSS e JavaScript puro, mas funciona com qualquer arquivo de texto.

- **Zero dependências**: só a biblioteca padrão do Python 3. Nada de `pip install`.
- **Pensado para modelo pequeno**: protocolo de ações em JSON compacto,
  contexto enxuto (trechos, não arquivos inteiros), temperatura baixa,
  limite de passos e parser tolerante aos erros de formato do modelo.
- **Você no controle**: editar, criar arquivo e rodar comando sempre mostram
  o que vão fazer (diff/comando) e pedem sua aprovação antes. Edição gera
  backup `.bak`. Nada sai da pasta do projeto.

## Como funciona

```
┌─────────────────────────────┐        rede local        ┌──────────────────────────────┐
│  Celular (Termux)           │  ◄────────────────────►  │  PC (Linux)                  │
│  llama-server + Qwen 0.5B   │   HTTP :8080 + chave     │  agente LocalDev (este repo) │
│  python3 localdev.py servidor│                          │  python3 localdev.py         │
└─────────────────────────────┘                          └──────────────────────────────┘
```

O modelo responde **uma ação por vez** em JSON compacto, por exemplo
`{"a":"ler","arquivo":"script.js"}` ou
`{"a":"editar","arquivo":"script.js","buscar":"trecho velho","trocar":"trecho novo"}`.
O agente executa a ação no PC, devolve uma observação curta e repete até o
modelo responder `{"a":"responder","texto":"..."}` (máximo de 6 passos por padrão).

## Pré-requisitos

**Celular (Termux):**
- `llama.cpp` compilado (este projeto procura o `llama-server` no PATH e em
  `~/llama.cpp/build/bin`) — ou `pkg install llama-cpp` se tiver internet uma vez.
- Um modelo `.gguf` (ex.: `qwen-coder-0.5b.gguf`) em `~/llama.cpp`, `~`,
  `~/modelos` ou Downloads. Arquivos `.gguf` menores que 50 MB (vocab) são ignorados.
- Python 3 no Termux (`pkg install python`).

**PC:** Python 3.10+ e Git. Só isso.

Os dois aparelhos precisam estar **na mesma rede**: mesmo Wi-Fi ou o hotspot
do celular. Internet **não** é necessária depois de clonar o repo.

## Instalação

### 1) Celular (Termux)

```bash
git clone <url-deste-repo> localdev-ai
cd localdev-ai
python3 localdev.py servidor
```

Ele encontra o `llama-server` (inclusive fora do PATH, em `build/bin`),
ajusta o `LD_LIBRARY_PATH` com as pastas de `build/` que têm `.so`, escolhe
o `.gguf` e sobe o servidor em `0.0.0.0:8080` com chave. Ao subir, ele mostra
o **IP do celular** na rede — anote. Deixe essa tela do Termux aberta.

Opções úteis:

```bash
python3 localdev.py servidor --contexto 2048   # se faltar RAM / Android matar o processo
python3 localdev.py servidor --modelo ~/llama.cpp/qwen-coder-0.5b.gguf
python3 localdev.py servidor --threads 4 --porta 8080 --chave localdev
python3 localdev.py diagnostico                # quando algo não sobe: mostra tudo
```

Se o servidor morrer ao iniciar, o erro aparece na tela (últimas linhas do
`localdev-servidor.log`) em vez de sumir em silêncio.

### 2) PC

```bash
git clone <url-deste-repo> localdev-ai
cd localdev-ai

# uma vez só: dizer onde está o celular (troque pelo IP que o servidor mostrou)
python3 localdev.py config --host 192.168.0.10
# ...ou deixar ele procurar o servidor na rede local:
python3 localdev.py descobrir
```

Isso cria um `localdev.config.json` local (ignorado pelo git — veja
`config.exemplo.json`). Se o IP do celular mudar, rode `descobrir` de novo.

### 3) Usar

Na pasta do **seu projeto** (ou com `--projeto caminho`):

```bash
python3 ~/localdev-ai/localdev.py                       # chat com o agente
python3 ~/localdev-ai/localdev.py "adiciona um botão que zera o contador"
python3 ~/localdev-ai/localdev.py pergunta "como uso addEventListener?"
```

Para testar sem projeto próprio, use o exemplo incluído:

```bash
cd exemplos/site
python3 ../../localdev.py "muda a cor do botão para verde no style.css"
```

Comandos dentro do chat:

| Comando | O que faz |
|---|---|
| `/arquivos` | lista os arquivos do projeto |
| `/ler script.js` | mostra um trecho com números de linha |
| `/buscar addEventListener` | procura um termo em todos os arquivos |
| `/pergunta <texto>` | pergunta direta ao modelo, sem ferramentas (streaming) |
| `/ajuda`, `/sair` | ajuda / encerra |
| qualquer outro texto | tarefa para o agente (usa as ferramentas) |

Quando o agente propõe **editar, criar ou rodar comando**, ele mostra o
diff/conteúdo/comando e pergunta `Aprovar? [s/N]`. Negou, nada acontece —
e o modelo é avisado para não insistir.

## Configuração

`localdev.config.json` (criado pelo comando `config`, fora do git):

| Campo | Padrão | Significado |
|---|---|---|
| `host` | — | IP do celular na rede local |
| `porta` | `8080` | porta do llama-server |
| `chave` | `localdev` | mesma chave do `--api-key` do servidor |
| `projeto` | `.` | pasta do projeto |
| `temperatura` | `0.2` | baixa = código mais previsível |
| `max_passos` | `6` | limite de ações por tarefa |
| `timeout_comando` | `30` | segundos por comando aprovado |
| `contexto_servidor` | `4096` | tokens de contexto do servidor |
| `threads_servidor` | `4` | threads de CPU do servidor |
| `modelo` | `""` | caminho do `.gguf` (vazio = procurar) |

Também dá para sobrescrever por variável de ambiente (`LOCALDEV_HOST`,
`LOCALDEV_PORTA`, `LOCALDEV_CHAVE`) ou por flag (`--host`, `--porta`, ...).

## Segurança na rede local

- O servidor escuta em `0.0.0.0` **para o PC conseguir conectar** — isso expõe
  a porta para a rede local inteira. A **chave** (`--api-key`) é a proteção:
  troque a padrão por uma sua (`--chave alguma-coisa` nos dois lados) se a
  rede tiver outras pessoas.
- **Não** abra a porta 8080 no roteador para a internet. Rede local/hotspot, só.
- No PC, o agente só enxerga a pasta do projeto, só arquivos de texto com
  extensão conhecida, e comandos destrutivos/de sistema (`sudo`, `rm -rf /`,
  `shutdown`...) são bloqueados mesmo com aprovação.
- Edições geram backup `.bak` ao lado do arquivo.

## Limites honestos de um modelo 0.5B

Um Qwen Coder de 0.5B é **rápido e offline**, mas é pequeno. Espere:

- ✅ Bom em: explicar trecho de código, HTML/CSS simples, JS vanilla curto,
  corrigir erro pontual, gerar função pequena, renomear/mudar texto e estilo.
- ⚠️ Fraco em: projeto grande ou vários arquivos de uma vez, lógica complexa,
  lembrar de contexto longo, acertar API pouco conhecida (ele pode inventar).
- Ele erra o formato do JSON às vezes — o parser tolera cerca de código,
  vírgula sobrando e texto antes do JSON, e se falhar 2 vezes a resposta
  vira texto comum. Mesmo assim, **revise o diff antes de aprovar**: é para
  isso que a aprovação existe.
- Velocidade típica num Snapdragon 660: poucos tokens por segundo. Respostas
  curtas = sensação de rapidez; por isso o protocolo é compacto.

## Dicas de velocidade

1. **Pedidos pequenos e específicos**: "muda a cor do botão" > "melhora o site".
2. **Contexto 2048** (`--contexto 2048`) se o Android matar o servidor ou se
   quiser respostas mais rápidas; 4096 só se precisar ler arquivos maiores.
3. Feche apps pesados no celular e deixe o Termux em primeiro plano
   (o Android pode matar processo em segundo plano; `termux-wake-lock` ajuda).
4. Use `/pergunta` para dúvida rápida — pula o loop de ferramentas.
5. Arquivos menores = leitura mais rápida. Quebre JS grande em módulos.

## Estrutura do repositório

```
localdev.py            ponto de entrada (servidor no Termux, agente no PC)
localdev/
  cli.py               comandos: servidor, agente, pergunta, config, descobrir...
  agente.py            loop do agente + aprovação do usuário
  protocolo.py         parser tolerante do JSON de ações
  ferramentas.py       listar/ler/buscar/editar/criar/comando (com travas)
  cliente.py           cliente HTTP com streaming do llama-server
  servidor.py          lançador do llama-server + diagnóstico + descoberta
  config.py            configuração local (fora do git)
config.exemplo.json    modelo de configuração
exemplos/site/         sitezinho para testar (contador de cliques)
tests/test_localdev.py testes com servidor falso (sem celular)
```

## Testes

```bash
python3 -m unittest discover -s tests -v
```

Os testes sobem um llama-server falso local e cobrem: parse de ação
(inclusive formatos quebrados), ferramentas, edição com aprovação
aprovada/negada, comando com timeout, cliente HTTP com streaming e chave,
descoberta na rede e montagem do comando do servidor.

## Problemas comuns

| Sintoma | Causa provável |
|---|---|
| `llama-server não encontrado` | não compilado ou fora dos caminhos conhecidos → `python3 localdev.py diagnostico` |
| Servidor encerra ao subir | RAM ou `.so` faltando → veja o log na tela; tente `--contexto 2048` |
| PC não conecta (timeout) | redes diferentes ou IP mudou → mesmo Wi-Fi/hotspot + `descobrir` |
| `connection refused` | servidor parado no celular |
| Erro 401 | chave diferente entre PC e servidor |
| Modelo responde texto em vez de ação | normal num 0.5B; reformule o pedido, mais curto e específico |

## Licença

MIT — use, modifique e compartilhe.
