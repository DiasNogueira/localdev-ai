"""Configuração local do LocalDev AI (sem dependências externas).

A configuração fica em ``localdev.config.json`` na pasta atual ou na raiz
do repositório. Esse arquivo é ignorado pelo git: cada aparelho tem o seu.
Veja ``config.exemplo.json`` na raiz do repo.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

NOME_CONFIG = "localdev.config.json"


@dataclass
class Config:
    host: str = ""                 # IP do celular na rede local
    porta: int = 8080
    chave: str = "localdev"        # mesma chave do --api-key do servidor
    projeto: str = "."             # pasta do projeto no PC
    temperatura: float = 0.2       # baixa = código mais previsível
    max_passos: int = 6            # limite do loop do agente
    timeout_comando: int = 30      # segundos por comando aprovado
    max_chars_observacao: int = 4000
    contexto_servidor: int = 4096  # tokens do llama-server
    threads_servidor: int = 4
    modelo: str = ""               # caminho do .gguf (vazio = procurar)

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.porta}"


def caminhos_config() -> list[Path]:
    raiz_repo = Path(__file__).resolve().parent.parent
    return [Path.cwd() / NOME_CONFIG, raiz_repo / NOME_CONFIG,
            Path.home() / ".config" / "localdev" / "config.json"]


def carregar_config(caminho: str | Path | None = None) -> tuple[Config, Path | None]:
    """Lê a config local (se existir) e aplica variáveis de ambiente."""
    cfg = Config()
    arquivo: Path | None = None
    candidatos = [Path(caminho)] if caminho else caminhos_config()
    for candidato in candidatos:
        if candidato.is_file():
            try:
                dados = json.loads(candidato.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as erro:
                raise ValueError(f"Config inválida em {candidato}: {erro}") from erro
            if not isinstance(dados, dict):
                raise ValueError(f"Config inválida em {candidato}: esperava um objeto JSON.")
            for chave, valor in dados.items():
                if hasattr(cfg, chave):
                    setattr(cfg, chave, valor)
            arquivo = candidato
            break
    # Ambiente vence o arquivo (útil para teste rápido sem editar nada).
    if os.environ.get("LOCALDEV_HOST"):
        cfg.host = os.environ["LOCALDEV_HOST"]
    if os.environ.get("LOCALDEV_PORTA"):
        cfg.porta = int(os.environ["LOCALDEV_PORTA"])
    if os.environ.get("LOCALDEV_CHAVE") is not None:
        cfg.chave = os.environ["LOCALDEV_CHAVE"]
    return cfg, arquivo


def salvar_config(cfg: Config, caminho: str | Path | None = None) -> Path:
    destino = Path(caminho) if caminho else Path.cwd() / NOME_CONFIG
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(asdict(cfg), indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
    return destino
