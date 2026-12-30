"""Ferramentas do agente sobre a pasta do projeto.

Regras de segurança (valem mesmo se o modelo pedir o contrário):
- nada sai da pasta do projeto;
- só arquivos de texto com extensão conhecida;
- edição é search-replace exato e único (nada de reescrever o arquivo todo);
- gravar e rodar comando só acontecem depois da aprovação do usuário,
  que é responsabilidade de quem chama (ver agente.py).
"""

from __future__ import annotations

import difflib
import re
import subprocess
from pathlib import Path

EXTENSOES_OK = {
    ".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx",
    ".json", ".md", ".txt", ".py", ".sh", ".svg", ".xml", ".yml", ".yaml",
    ".toml", ".ini", ".cfg",
}
IGNORAR_PASTAS = {".git", "node_modules", "__pycache__", ".venv", "venv",
                  "dist", "build", ".next"}
MAX_ARQUIVOS_LISTA = 200

# Comandos que nem com aprovação rodam: destrutivos ou de sistema.
COMANDOS_BLOQUEADOS = [
    r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\b.*(/|~|\*)",
    r"\bsudo\b", r"\bshutdown\b", r"\breboot\b", r"\bmkfs\b",
    r"\bdd\s+.*of=/dev/", r">\s*/dev/(sd|nvme|mmcblk)",
    r"\bchmod\s+-R\s+777\s+/", r":\(\)\s*\{",
]


class ErroFerramenta(Exception):
    pass


class Ferramentas:
    def __init__(self, projeto: str | Path, max_chars: int = 4000):
        self.projeto = Path(projeto).expanduser().resolve()
        if not self.projeto.is_dir():
            raise ErroFerramenta(f"Pasta do projeto não existe: {self.projeto}")
        self.max_chars = max_chars

    # ---------- caminhos ----------

    def caminho_seguro(self, nome: str) -> Path:
        if not nome or not str(nome).strip():
            raise ErroFerramenta("Nome de arquivo vazio.")
        caminho = (self.projeto / str(nome)).resolve()
        if caminho != self.projeto and self.projeto not in caminho.parents:
            raise ErroFerramenta(f"'{nome}' está fora da pasta do projeto. Bloqueado.")
        if caminho.suffix.lower() not in EXTENSOES_OK:
            raise ErroFerramenta(
                f"Extensão não permitida: {caminho.suffix or '(sem extensão)'}. "
                f"Permitidas: {', '.join(sorted(EXTENSOES_OK))}")
        return caminho

    def _arquivos(self) -> list[Path]:
        achados = []
        for caminho in sorted(self.projeto.rglob("*")):
            if any(parte in IGNORAR_PASTAS for parte in caminho.parts):
                continue
            if caminho.is_file() and caminho.suffix.lower() in EXTENSOES_OK \
                    and not caminho.name.endswith(".bak"):
                achados.append(caminho)
            if len(achados) >= MAX_ARQUIVOS_LISTA:
                break
        return achados

    # ---------- leitura ----------

    def listar(self) -> str:
        arquivos = self._arquivos()
        if not arquivos:
            return "(nenhum arquivo de texto encontrado no projeto)"
        linhas = []
        for caminho in arquivos:
            rel = caminho.relative_to(self.projeto)
            linhas.append(f"{rel} ({caminho.stat().st_size} bytes)")
        return "\n".join(linhas)

    def nomes_arquivos(self, limite: int = 40) -> list[str]:
        return [str(c.relative_to(self.projeto)) for c in self._arquivos()[:limite]]

    def ler(self, nome: str, inicio: int | None = None, fim: int | None = None) -> str:
        """Lê um trecho com números de linha (contexto enxuto p/ modelo pequeno)."""
        caminho = self.caminho_seguro(nome)
        if not caminho.is_file():
            raise ErroFerramenta(f"Arquivo não encontrado: {nome}. "
                                 "Use a ação listar para ver os nomes certos.")
        linhas = caminho.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(linhas)
        ini = max(1, int(inicio)) if inicio else 1
        limite_linhas = 120
        if fim:
            fim = min(total, int(fim))
        else:
            fim = min(total, ini + limite_linhas - 1)
        if ini > total:
            raise ErroFerramenta(f"{nome} tem {total} linhas; início {ini} está fora.")
        trecho = linhas[ini - 1:fim]
        numerado = "\n".join(f"{ini + i}: {linha}" for i, linha in enumerate(trecho))
        cabecalho = f"{nome} (linhas {ini}-{fim} de {total})"
        if fim < total:
            cabecalho += f" — continua; peça ler com inicio={fim + 1} se precisar"
        texto = f"{cabecalho}\n{numerado}"
        if len(texto) > self.max_chars:
            texto = texto[:self.max_chars] + "\n[...trecho cortado para caber no contexto...]"
        return texto

    def buscar(self, termo: str, max_resultados: int = 20) -> str:
        if not termo or not str(termo).strip():
            raise ErroFerramenta("Termo de busca vazio.")
        termo = str(termo)
        resultados: list[str] = []
        for caminho in self._arquivos():
            try:
                linhas = caminho.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            rel = caminho.relative_to(self.projeto)
            for i, linha in enumerate(linhas, 1):
                if termo.lower() in linha.lower():
                    resultados.append(f"{rel}:{i}: {linha.strip()[:160]}")
                    if len(resultados) >= max_resultados:
                        return "\n".join(resultados) + "\n[...mais resultados cortados...]"
        if not resultados:
            return f"(nada encontrado para '{termo}')"
        return "\n".join(resultados)

    # ---------- escrita (só após aprovação de quem chama) ----------

    def propor_edicao(self, nome: str, buscar: str, trocar: str) -> tuple[str, str]:
        """Valida o search-replace e devolve (diff, conteúdo novo) sem gravar."""
        caminho = self.caminho_seguro(nome)
        if not caminho.is_file():
            raise ErroFerramenta(f"Arquivo não encontrado: {nome}")
        if not buscar:
            raise ErroFerramenta("Edição sem o trecho 'buscar'. Peça ler o arquivo antes.")
        atual = caminho.read_text(encoding="utf-8", errors="replace")
        ocorrencias = atual.count(buscar)
        if ocorrencias == 0:
            raise ErroFerramenta(
                f"O trecho 'buscar' não existe em {nome} (precisa ser idêntico, "
                "incluindo espaços). Leia o arquivo e copie o trecho exato.")
        if ocorrencias > 1:
            raise ErroFerramenta(
                f"O trecho 'buscar' aparece {ocorrencias} vezes em {nome}. "
                "Inclua mais linhas ao redor para ele ficar único.")
        novo = atual.replace(buscar, trocar, 1)
        diff = "\n".join(difflib.unified_diff(
            atual.splitlines(), novo.splitlines(),
            fromfile=f"{nome} (atual)", tofile=f"{nome} (proposto)", lineterm=""))
        return diff, novo

    def gravar(self, nome: str, conteudo: str) -> str:
        caminho = self.caminho_seguro(nome)
        if caminho.exists():
            backup = caminho.with_suffix(caminho.suffix + ".bak")
            backup.write_text(caminho.read_text(encoding="utf-8", errors="replace"),
                              encoding="utf-8")
            msg_backup = f" Backup em {backup.name}."
        else:
            msg_backup = ""
        caminho.parent.mkdir(parents=True, exist_ok=True)
        if not conteudo.endswith("\n"):
            conteudo += "\n"
        caminho.write_text(conteudo, encoding="utf-8")
        return f"[ok] {nome} gravado.{msg_backup}"

    def propor_criacao(self, nome: str, conteudo: str) -> str:
        caminho = self.caminho_seguro(nome)
        if caminho.exists():
            raise ErroFerramenta(f"{nome} já existe. Use editar em vez de criar.")
        if not conteudo:
            raise ErroFerramenta("Criação sem conteúdo.")
        return conteudo

    # ---------- comando (só após aprovação de quem chama) ----------

    def validar_comando(self, comando: str) -> str:
        comando = str(comando or "").strip()
        if not comando:
            raise ErroFerramenta("Comando vazio.")
        for padrao in COMANDOS_BLOQUEADOS:
            if re.search(padrao, comando):
                raise ErroFerramenta(
                    "Comando bloqueado por segurança (destrutivo ou de sistema). "
                    "Se precisar mesmo, rode você mesmo no terminal.")
        return comando

    def rodar_comando(self, comando: str, timeout: int = 30) -> str:
        comando = self.validar_comando(comando)
        try:
            resultado = subprocess.run(
                comando, shell=True, cwd=self.projeto, capture_output=True,
                text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return f"[erro] Comando passou de {timeout}s e foi interrompido: {comando}"
        saida = (resultado.stdout or "") + (resultado.stderr or "")
        saida = saida.strip()
        if len(saida) > self.max_chars:
            saida = saida[:self.max_chars] + "\n[...saída cortada...]"
        return f"(código de saída {resultado.returncode})\n{saida or '(sem saída)'}"
