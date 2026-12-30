"""Loop do agente: pensado para um modelo de 0.5B rodando no celular.

Estratégia para modelo pequeno ser rápido e útil:
- prompt de sistema curto, com o protocolo de ações e exemplos;
- uma ação por vez, JSON compacto (poucos tokens de saída);
- observações truncadas: trechos, nunca o projeto inteiro;
- limite de passos; se o JSON falhar 2 vezes, o texto vira a resposta;
- editar/criar/comando SEMPRE mostram o que vão fazer e pedem aprovação.
"""

from __future__ import annotations

from collections.abc import Callable

from .cliente import ClienteModelo, ErroModelo
from .config import Config
from .ferramentas import ErroFerramenta, Ferramentas
from .protocolo import parse_acao

PROMPT_SISTEMA = """Você é o LocalDev, agente de programação offline. Foco: HTML, CSS e JS puro, sem frameworks nem CDN. Responda em português brasileiro, curto e direto. Nunca invente arquivo ou função: confira com as ferramentas.

Você responde SOMENTE com um JSON de uma ação, sem texto fora dele:
{"a":"listar"}
{"a":"ler","arquivo":"script.js","inicio":1,"fim":60}
{"a":"buscar","termo":"addEventListener"}
{"a":"editar","arquivo":"script.js","buscar":"trecho exato atual","trocar":"trecho novo"}
{"a":"criar","arquivo":"pagina.html","conteudo":"conteúdo completo"}
{"a":"comando","comando":"node --check script.js"}
{"a":"responder","texto":"resposta final curta"}

Regras:
- Antes de editar, leia o arquivo e copie o trecho exato em "buscar" (único no arquivo).
- Edite o mínimo necessário. Um passo de cada vez.
- Depois de editar/criar, termine com "responder" explicando em 1-2 frases.
- Pergunta simples sem precisar de arquivo: responda direto com "responder".
- Se a observação disser que o usuário negou, não tente de novo: responda final."""

PROMPT_PERGUNTA = """Você é um mentor de programação front-end offline. Responda em português brasileiro, direto e curto. HTML, CSS e JavaScript puro, sem frameworks nem CDN, salvo pedido explícito. Explique o conceito em 2-3 frases e mostre um trecho pequeno. Prefira querySelector, addEventListener e textContent. Se não tiver certeza, diga que não sabe."""


class Agente:
    def __init__(self, cfg: Config, cliente: ClienteModelo | None = None,
                 ferramentas: Ferramentas | None = None,
                 entrada: Callable[[str], str] = input,
                 saida: Callable[..., None] = print):
        self.cfg = cfg
        self.cliente = cliente or ClienteModelo(cfg.base_url, cfg.chave, cfg.temperatura)
        self.ferramentas = ferramentas or Ferramentas(cfg.projeto, cfg.max_chars_observacao)
        self.entrada = entrada
        self.saida = saida

    # ---------- aprovação ----------

    def _aprovar(self, titulo: str, detalhe: str) -> bool:
        self.saida(f"\n--- {titulo} ---")
        self.saida(detalhe)
        try:
            resposta = self.entrada("Aprovar? [s/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            resposta = ""
        aprovado = resposta in ("s", "sim")
        self.saida("[ok] Aprovado." if aprovado else "[cancelado] Nada foi feito.")
        return aprovado

    # ---------- execução de uma ação ----------

    def executar_acao(self, acao: dict) -> str:
        """Executa a ação e devolve a observação (texto curto) para o modelo."""
        nome = acao["a"]
        f = self.ferramentas
        try:
            if nome == "listar":
                return f.listar()
            if nome == "ler":
                return f.ler(acao.get("arquivo", ""), acao.get("inicio"), acao.get("fim"))
            if nome == "buscar":
                return f.buscar(acao.get("termo", ""))
            if nome == "editar":
                arquivo = acao.get("arquivo", "")
                diff, novo = f.propor_edicao(arquivo, acao.get("buscar", ""),
                                             acao.get("trocar", ""))
                if not self._aprovar(f"editar {arquivo}", diff):
                    return "O usuário NEGOU a edição. Não tente de novo; responda final."
                return f.gravar(arquivo, novo)
            if nome == "criar":
                arquivo = acao.get("arquivo", "")
                conteudo = f.propor_criacao(arquivo, acao.get("conteudo", ""))
                if not self._aprovar(f"criar {arquivo}", conteudo):
                    return "O usuário NEGOU a criação. Não tente de novo; responda final."
                return f.gravar(arquivo, conteudo)
            if nome == "comando":
                comando = f.validar_comando(acao.get("comando", ""))
                if not self._aprovar("rodar comando", comando):
                    return "O usuário NEGOU o comando. Não tente de novo; responda final."
                return f.rodar_comando(comando, timeout=self.cfg.timeout_comando)
            return f"[erro] Ação desconhecida: {nome}"
        except ErroFerramenta as erro:
            return f"[erro] {erro}"

    # ---------- loop principal ----------

    def executar_tarefa(self, tarefa: str) -> str:
        arquivos = ", ".join(self.ferramentas.nomes_arquivos()) or "(projeto vazio)"
        mensagens = [
            {"role": "system", "content": PROMPT_SISTEMA},
            {"role": "user", "content":
                f"Arquivos do projeto: {arquivos}\n\nTarefa: {tarefa}"},
        ]
        falhas_parse = 0
        for passo in range(1, self.cfg.max_passos + 1):
            self.saida(f"\n[passo {passo}/{self.cfg.max_passos}] pensando...", end="", flush=True)
            try:
                resposta = self.cliente.chat(
                    mensagens, max_tokens=700,
                    ao_receber=lambda _p: self.saida(".", end="", flush=True))
            except ErroModelo as erro:
                self.saida(f"\n[erro] {erro}")
                return ""
            self.saida()  # quebra a linha dos pontinhos

            acao = parse_acao(resposta)
            if acao is None:
                falhas_parse += 1
                if falhas_parse >= 2 or not resposta.strip():
                    # Modelo não seguiu o protocolo: entrega o texto como resposta.
                    texto = resposta.strip() or "(o modelo não respondeu; tente de novo)"
                    self.saida(texto)
                    return texto
                mensagens.append({"role": "assistant", "content": resposta[:500]})
                mensagens.append({"role": "user", "content":
                    "Isso não é um JSON de ação válido. Responda SOMENTE com um "
                    'JSON, ex.: {"a":"responder","texto":"sua resposta"}'})
                continue

            if acao["a"] == "responder":
                texto = str(acao.get("texto", "")).strip() or "(sem resposta)"
                self.saida(texto)
                return texto

            self.saida(f"[ação] {acao['a']} {acao.get('arquivo') or acao.get('termo') or acao.get('comando') or ''}".rstrip())
            observacao = self.executar_acao(acao)
            if len(observacao) > self.cfg.max_chars_observacao:
                observacao = observacao[:self.cfg.max_chars_observacao] + "\n[...cortado...]"
            # Histórico enxuto: guarda sistema + tarefa + últimas trocas.
            mensagens.append({"role": "assistant", "content": resposta[:700]})
            mensagens.append({"role": "user", "content": f"Observação:\n{observacao}"})
            if len(mensagens) > 9:
                mensagens = mensagens[:2] + mensagens[-6:]

        self.saida("\n[aviso] Limite de passos atingido. Divida o pedido em partes menores.")
        return ""

    def perguntar(self, pergunta: str, contexto: str = "") -> str:
        """Pergunta única com streaming direto na tela (sem loop de ferramentas)."""
        conteudo = (contexto + "\n\n" if contexto else "") + pergunta
        mensagens = [{"role": "system", "content": PROMPT_PERGUNTA},
                     {"role": "user", "content": conteudo}]
        try:
            texto = self.cliente.chat(
                mensagens, max_tokens=1024,
                ao_receber=lambda pedaco: self.saida(pedaco, end="", flush=True))
        except ErroModelo as erro:
            self.saida(f"\n[erro] {erro}")
            return ""
        self.saida()
        return texto
