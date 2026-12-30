"""Cliente HTTP do llama-server (API compatível com OpenAI), só stdlib."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator


class ErroModelo(Exception):
    """Erro de comunicação com o llama-server, com mensagem em PT-BR."""


class ClienteModelo:
    def __init__(self, base_url: str, chave: str = "", temperatura: float = 0.2,
                 timeout: int = 600):
        self.base_url = base_url.rstrip("/")
        self.chave = chave
        self.temperatura = temperatura
        self.timeout = timeout

    def _cabecalhos(self) -> dict:
        cab = {"Content-Type": "application/json"}
        if self.chave:
            cab["Authorization"] = f"Bearer {self.chave}"
        return cab

    def saude(self, timeout: float = 3) -> bool:
        for rota in ("/health", "/v1/models"):
            try:
                req = urllib.request.Request(self.base_url + rota,
                                             headers=self._cabecalhos())
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    if resp.status == 200:
                        return True
            except (urllib.error.URLError, OSError):
                continue
        return False

    def chat_stream(self, mensagens: list[dict], max_tokens: int = 1024) -> Iterator[str]:
        """Gera os pedaços da resposta conforme chegam (SSE do llama-server)."""
        corpo = json.dumps({
            "messages": mensagens,
            "temperature": self.temperatura,
            "stream": True,
            "max_tokens": max_tokens,
            # Penalidade leve contra repetição, comum em modelo pequeno.
            "repeat_penalty": 1.05,
        }).encode("utf-8")
        req = urllib.request.Request(self.base_url + "/v1/chat/completions",
                                     data=corpo, headers=self._cabecalhos())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                for linha_bruta in resp:
                    linha = linha_bruta.decode("utf-8", errors="ignore").strip()
                    if not linha.startswith("data:"):
                        continue
                    dados = linha[5:].strip()
                    if dados == "[DONE]":
                        break
                    try:
                        pedaco = json.loads(dados)["choices"][0]["delta"].get("content", "")
                    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                        continue
                    if pedaco:
                        yield pedaco
        except urllib.error.HTTPError as erro:
            detalhe = ""
            try:
                detalhe = erro.read().decode("utf-8", errors="replace")[:300]
            except OSError:
                pass
            if erro.code == 401:
                raise ErroModelo(
                    "O servidor recusou a chave (401). Confira se a chave do PC é a "
                    "mesma do servidor (--chave / config).") from erro
            raise ErroModelo(f"O llama-server respondeu HTTP {erro.code}. {detalhe}") from erro
        except (urllib.error.URLError, OSError) as erro:
            raise ErroModelo(
                f"Não consegui falar com o modelo em {self.base_url}: {erro}. "
                "Confira se o servidor está rodando no celular, se os dois estão "
                "na mesma rede e se o IP está certo (python3 localdev.py descobrir)."
            ) from erro

    def chat(self, mensagens: list[dict], max_tokens: int = 1024,
             ao_receber: Callable[[str], None] | None = None) -> str:
        partes: list[str] = []
        for pedaco in self.chat_stream(mensagens, max_tokens=max_tokens):
            partes.append(pedaco)
            if ao_receber:
                ao_receber(pedaco)
        return "".join(partes)
