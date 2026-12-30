"""Interface de linha de comando do LocalDev AI.

Uso rápido:
  celular (Termux):  python3 localdev.py servidor
  PC (1ª vez):       python3 localdev.py config --host IP_DO_CELULAR
                     (ou: python3 localdev.py descobrir)
  PC (uso diário):   python3 localdev.py            # chat com agente
                     python3 localdev.py "corrige o botão do index.html"
                     python3 localdev.py pergunta "como uso addEventListener?"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .agente import Agente
from .cliente import ClienteModelo
from .config import Config, carregar_config, salvar_config
from .ferramentas import ErroFerramenta, Ferramentas
from .servidor import (descobrir_servidor, esta_no_termux, rodar_diagnostico,
                       rodar_servidor)

AJUDA_CHAT = """Comandos do chat:
  /arquivos              lista os arquivos do projeto
  /ler script.js         mostra um arquivo (trecho com linhas)
  /buscar addEventListener  procura um termo no projeto
  /pergunta <texto>      pergunta direta, sem ferramentas (streaming)
  /ajuda                 esta ajuda
  /sair                  encerra
  qualquer outro texto   tarefa para o agente (ele usa as ferramentas)
"""


def _aplicar_args(cfg: Config, args: argparse.Namespace) -> Config:
    for campo in ("host", "porta", "chave", "projeto", "temperatura",
                  "max_passos", "modelo"):
        valor = getattr(args, campo, None)
        if valor not in (None, ""):
            setattr(cfg, campo, valor)
    if getattr(args, "contexto", None):
        cfg.contexto_servidor = args.contexto
    if getattr(args, "threads", None):
        cfg.threads_servidor = args.threads
    return cfg


def _exigir_host(cfg: Config) -> bool:
    if cfg.host:
        return True
    print("[erro] IP do celular não configurado.")
    print("Rode uma vez:  python3 localdev.py config --host IP_DO_CELULAR")
    print("Ou deixe ele procurar na rede:  python3 localdev.py descobrir")
    return False


def _chat(agente: Agente) -> int:
    print(f"Projeto: {agente.ferramentas.projeto}")
    print(f"Modelo:  {agente.cliente.base_url}")
    if agente.cliente.saude():
        print("[ok] Modelo respondendo.")
    else:
        print("[aviso] O modelo não respondeu ainda. Confira o servidor no celular; "
              "você pode tentar mesmo assim.")
    print("Digite /ajuda para ver os comandos.\n")
    while True:
        try:
            linha = input("você> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nAté mais!")
            return 0
        if not linha:
            continue
        if linha in ("/sair", "/exit", "/quit"):
            print("Até mais!")
            return 0
        try:
            if linha == "/ajuda":
                print(AJUDA_CHAT)
            elif linha == "/arquivos":
                print(agente.ferramentas.listar())
            elif linha.startswith("/ler "):
                print(agente.ferramentas.ler(linha[5:].strip()))
            elif linha.startswith("/buscar "):
                print(agente.ferramentas.buscar(linha[8:].strip()))
            elif linha.startswith("/pergunta "):
                agente.perguntar(linha[len("/pergunta "):].strip())
            elif linha.startswith("/"):
                print("Comando desconhecido. Digite /ajuda.")
            else:
                agente.executar_tarefa(linha)
        except ErroFerramenta as erro:
            print(f"[erro] {erro}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="localdev",
        description="LocalDev AI: agente de programação offline (modelo no celular, "
                    "ferramentas no PC). Só biblioteca padrão do Python.")
    parser.add_argument("comando", nargs="?",
                        help="servidor | agente | pergunta | config | descobrir | "
                             "diagnostico | versao — ou uma tarefa entre aspas. "
                             "Sem comando: servidor no Termux, chat no PC.")
    parser.add_argument("texto", nargs="*",
                        help="texto da pergunta/tarefa (com o comando 'pergunta')")
    parser.add_argument("--host", help="IP do celular na rede local")
    parser.add_argument("--porta", type=int)
    parser.add_argument("--chave", help="chave do llama-server (padrão: localdev)")
    parser.add_argument("--projeto", help="pasta do projeto (padrão: pasta atual)")
    parser.add_argument("--temperatura", type=float)
    parser.add_argument("--max-passos", type=int, dest="max_passos")
    parser.add_argument("--modelo", help="caminho do .gguf (servidor)")
    parser.add_argument("--contexto", type=int, help="tokens de contexto (servidor)")
    parser.add_argument("--threads", type=int, help="threads (servidor)")
    parser.add_argument("--dry-run", action="store_true",
                        help="servidor: só mostra o comando, sem iniciar")
    parser.add_argument("--config", help="arquivo de configuração alternativo")
    args = parser.parse_args(argv)

    try:
        cfg, arquivo_cfg = carregar_config(args.config)
    except ValueError as erro:
        print(f"[erro] {erro}")
        return 1
    cfg = _aplicar_args(cfg, args)
    comando = args.comando

    if comando in ("versao", "--version", "-v"):
        print(f"LocalDev AI {__version__}")
        return 0

    if comando == "config":
        if not cfg.host:
            print("[erro] Informe o IP: python3 localdev.py config --host 192.168.0.10")
            return 1
        destino = salvar_config(cfg)
        print(f"[ok] Configuração salva em {destino} (host {cfg.host}:{cfg.porta}).")
        print("Esse arquivo fica fora do git; cada aparelho tem o seu.")
        return 0

    if comando == "descobrir":
        print("Procurando o llama-server na rede local...")
        achados = descobrir_servidor(cfg)
        if not achados:
            print("[erro] Nenhum servidor encontrado. O celular está com o servidor "
                  "rodando e na mesma rede que o PC?")
            return 1
        cfg.host = achados[0]
        destino = salvar_config(cfg)
        print(f"[ok] Servidor em {cfg.host}:{cfg.porta}; salvo em {destino}.")
        if len(achados) > 1:
            print("Outros encontrados:", ", ".join(achados[1:]))
        return 0

    if comando == "diagnostico":
        return rodar_diagnostico(cfg)

    if comando == "servidor" or (comando is None and esta_no_termux()):
        return rodar_servidor(cfg, seco=args.dry_run)

    # Daqui para baixo é o lado do PC.
    if not _exigir_host(cfg):
        return 1
    try:
        agente = Agente(cfg)
    except ErroFerramenta as erro:
        print(f"[erro] {erro}")
        return 1

    if comando == "pergunta":
        pergunta = " ".join(args.texto).strip()
        if not pergunta:
            print('Uso: python3 localdev.py pergunta "sua pergunta"')
            return 1
        return 0 if agente.perguntar(pergunta) else 1

    if comando in (None, "agente", "chat"):
        if args.texto:  # tarefa solta depois de 'agente'
            agente.executar_tarefa(" ".join(args.texto))
            return 0
        return _chat(agente)

    # Qualquer outra coisa é uma tarefa direta: python3 localdev.py "corrige X"
    tarefa = " ".join([comando] + args.texto)
    agente.executar_tarefa(tarefa)
    return 0


if __name__ == "__main__":
    sys.exit(main())
