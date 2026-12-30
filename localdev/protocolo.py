"""Protocolo de ações: JSON compacto, tolerante aos erros de um modelo 0.5B.

O modelo responde UMA ação por vez, por exemplo::

    {"a":"ler","arquivo":"script.js","inicio":1,"fim":60}
    {"a":"editar","arquivo":"script.js","buscar":"texto velho","trocar":"texto novo"}
    {"a":"responder","texto":"resposta final para o usuário"}

Modelos pequenos erram o formato: colocam cerca de código, texto antes do
JSON, vírgula sobrando, aspas simples... O parser abaixo tenta recuperar.
Se nada der certo, devolve ``None`` e o agente trata o texto como resposta.
"""

from __future__ import annotations

import json
import re

# Nomes aceitos para cada ação (o modelo pode variar).
ALIASES_ACAO = {
    "responder": "responder", "resposta": "responder", "final": "responder",
    "listar": "listar", "list": "listar", "arquivos": "listar",
    "ler": "ler", "read": "ler", "abrir": "ler",
    "buscar": "buscar", "search": "buscar", "grep": "buscar", "procurar": "buscar",
    "editar": "editar", "edit": "editar", "alterar": "editar",
    "criar": "criar", "create": "criar", "novo": "criar",
    "comando": "comando", "rodar": "comando", "executar": "comando", "run": "comando",
}

# Nomes aceitos para os campos.
ALIASES_CAMPOS = {
    "a": "a", "acao": "a", "ação": "a", "action": "a", "tool": "a", "ferramenta": "a",
    "arquivo": "arquivo", "file": "arquivo", "path": "arquivo", "caminho": "arquivo",
    "inicio": "inicio", "start": "inicio", "de": "inicio",
    "fim": "fim", "end": "fim", "ate": "fim", "até": "fim",
    "termo": "termo", "query": "termo", "texto_busca": "termo",
    "buscar": "buscar", "old": "buscar", "antes": "buscar", "search": "buscar",
    "trocar": "trocar", "new": "trocar", "depois": "trocar", "replace": "trocar",
    "conteudo": "conteudo", "content": "conteudo", "codigo": "conteudo",
    "comando": "comando", "command": "comando", "cmd": "comando",
    "texto": "texto", "resposta": "texto", "mensagem": "texto",
}


def _extrair_objeto(texto: str) -> str | None:
    """Acha o primeiro objeto {...} balanceado, respeitando strings."""
    inicio = texto.find("{")
    if inicio < 0:
        return None
    profundidade = 0
    em_string = False
    escape = False
    for i in range(inicio, len(texto)):
        c = texto[i]
        if em_string:
            if escape:
                escape = False
            elif c == "\\":
                escape = True
            elif c == '"':
                em_string = False
            continue
        if c == '"':
            em_string = True
        elif c == "{":
            profundidade += 1
        elif c == "}":
            profundidade -= 1
            if profundidade == 0:
                return texto[inicio:i + 1]
    return texto[inicio:]  # sem fechar: tenta reparar depois


def _reparar(bruto: str) -> str:
    texto = bruto.strip()
    # Remove cercas de código que o modelo insiste em colocar.
    texto = re.sub(r"^```(?:json)?\s*", "", texto)
    texto = re.sub(r"\s*```$", "", texto)
    # Vírgula sobrando antes de } ou ].
    texto = re.sub(r",\s*([}\]])", r"\1", texto)
    # Fecha chaves que ficaram abertas (resposta cortada no meio).
    abertas = texto.count("{") - texto.count("}")
    if abertas > 0:
        texto += "}" * abertas
    return texto


def parse_acao(texto: str) -> dict | None:
    """Converte a resposta do modelo numa ação normalizada, ou None."""
    if not texto:
        return None
    bruto = _extrair_objeto(texto)
    if bruto is None:
        return None
    dados = None
    for tentativa in (bruto, _reparar(bruto)):
        try:
            dados = json.loads(tentativa)
            break
        except json.JSONDecodeError:
            continue
    if dados is None:
        # Último recurso: aspas simples viram duplas (só se não houver duplas
        # dentro do conteúdo, senão quebra código JS com strings).
        if bruto.count('"') <= 2:
            try:
                dados = json.loads(_reparar(bruto.replace("'", '"')))
            except json.JSONDecodeError:
                dados = None
    if not isinstance(dados, dict):
        return None

    acao: dict = {}
    for chave, valor in dados.items():
        canonica = ALIASES_CAMPOS.get(str(chave).strip().lower())
        if canonica and canonica not in acao:
            acao[canonica] = valor
    nome = str(acao.get("a", "")).strip().lower()
    nome = ALIASES_ACAO.get(nome)
    if not nome:
        return None
    acao["a"] = nome
    # buscar é ação e também campo da edição: se a ação é editar, o campo
    # "buscar" já está no lugar certo; se a ação é buscar, o termo pode ter
    # vindo no campo "buscar".
    if nome == "buscar" and "termo" not in acao and "buscar" in acao:
        acao["termo"] = acao.pop("buscar")
    return acao
