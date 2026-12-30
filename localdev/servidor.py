"""Lançador do llama-server no celular (Termux) + descoberta do IP no PC.

Feito para o cenário real: llama.cpp compilado do código-fonte em
``~/llama.cpp`` (binário em ``build/bin``, fora do PATH, bibliotecas .so
espalhadas em subpastas de ``build/``) e modelo ``.gguf`` na mesma pasta.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import Config

TAMANHO_MIN_MODELO = 50 * 1024 * 1024  # vocab .gguf tem poucos MB; modelo, centenas


def esta_no_termux() -> bool:
    return "com.termux" in os.environ.get("PREFIX", "") or \
        Path("/data/data/com.termux").exists()


def achar_executavel() -> str | None:
    no_path = shutil.which("llama-server")
    if no_path:
        return no_path
    candidatos = [
        Path.cwd() / "build" / "bin" / "llama-server",
        Path.home() / "llama.cpp" / "build" / "bin" / "llama-server",
        Path.cwd() / "llama-server",
        Path.home() / "llama.cpp" / "llama-server",
        Path.home() / "bin" / "llama-server",
    ]
    for candidato in candidatos:
        if candidato.is_file() and os.access(candidato, os.X_OK):
            return str(candidato)
    return None


def achar_modelos() -> list[Path]:
    """Procura .gguf só nos lugares prováveis, sem varrer a home inteira."""
    pastas = [Path.cwd(), Path.home(), Path.home() / "llama.cpp",
              Path.home() / "modelos", Path.home() / "models",
              Path("/sdcard/Download"), Path.home() / "storage" / "downloads"]
    achados: list[Path] = []
    for pasta in pastas:
        if not pasta.is_dir():
            continue
        for caminho in pasta.glob("*.gguf"):
            try:
                if caminho.stat().st_size < TAMANHO_MIN_MODELO:
                    continue
            except OSError:
                continue
            if caminho not in achados:
                achados.append(caminho)
    achados.sort(key=lambda p: (0 if "coder" in p.name.lower() else 1,
                                p.stat().st_size))
    return achados


def escolher_modelo(informado: str, entrada=input, saida=print) -> Path | None:
    if informado:
        caminho = Path(informado).expanduser()
        if caminho.is_file():
            return caminho
        saida(f"[erro] Modelo não encontrado: {caminho}")
        return None
    modelos = achar_modelos()
    if not modelos:
        saida("[erro] Nenhum .gguf encontrado em ~, ~/llama.cpp, ~/modelos ou Downloads.")
        saida("Informe: python3 localdev.py servidor --modelo /caminho/modelo.gguf")
        return None
    if len(modelos) == 1:
        return modelos[0]
    saida("Modelos encontrados:")
    for i, modelo in enumerate(modelos, 1):
        saida(f"  {i}) {modelo.name} ({modelo.stat().st_size // (1024 * 1024)} MB)")
    try:
        escolha = entrada(f"Qual usar? [1-{len(modelos)}, Enter = 1] ").strip()
    except (EOFError, KeyboardInterrupt):
        return None
    if not escolha:
        return modelos[0]
    if escolha.isdigit() and 1 <= int(escolha) <= len(modelos):
        return modelos[int(escolha) - 1]
    saida("[erro] Escolha inválida.")
    return None


def ambiente_com_bibliotecas(executavel: str) -> dict:
    """LD_LIBRARY_PATH com todas as pastas de build/ que contêm .so."""
    ambiente = dict(os.environ)
    pasta_bin = Path(executavel).parent
    pastas = [str(pasta_bin)]
    raiz_build = pasta_bin.parent if pasta_bin.name == "bin" else None
    if raiz_build and raiz_build.is_dir():
        for so in raiz_build.rglob("*.so*"):
            if str(so.parent) not in pastas:
                pastas.append(str(so.parent))
    anterior = ambiente.get("LD_LIBRARY_PATH", "")
    ambiente["LD_LIBRARY_PATH"] = os.pathsep.join(
        pastas + ([anterior] if anterior else []))
    return ambiente


def ips_locais() -> list[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def servidor_no_ar(host: str, porta: int, chave: str, timeout: float = 3) -> bool:
    req = urllib.request.Request(
        f"http://{host}:{porta}/health",
        headers={"Authorization": f"Bearer {chave}"} if chave else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


def ram_livre_mb() -> int | None:
    try:
        for linha in Path("/proc/meminfo").read_text().splitlines():
            if linha.startswith("MemAvailable:"):
                return int(linha.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def montar_comando(executavel: str, modelo: Path, cfg: Config) -> list[str]:
    comando = [executavel, "-m", str(modelo),
               "--host", "0.0.0.0", "--port", str(cfg.porta),
               "-c", str(cfg.contexto_servidor),
               "-t", str(cfg.threads_servidor),
               "--parallel", "1"]  # 1 conversa por vez: mais RAM livre p/ contexto
    if cfg.chave:
        comando += ["--api-key", cfg.chave]
    return comando


def rodar_servidor(cfg: Config, seco: bool = False, saida=print) -> int:
    executavel = achar_executavel()
    if not executavel:
        saida("[erro] llama-server não encontrado no PATH nem em ~/llama.cpp/build/bin.")
        saida("Confira com: ls ~/llama.cpp/build/bin/ | grep llama")
        saida("Se a pasta build não existir, o llama.cpp ainda não foi compilado.")
        return 1
    modelo = escolher_modelo(cfg.modelo, saida=saida)
    if modelo is None:
        return 1
    comando = montar_comando(executavel, modelo, cfg)
    saida(f"Modelo:  {modelo}")
    livre = ram_livre_mb()
    if livre is not None:
        saida(f"RAM livre agora: ~{livre} MB")
    saida(f"Comando: {' '.join(comando)}")
    if seco:
        saida("[dry-run] Nada foi iniciado.")
        return 0
    if servidor_no_ar("127.0.0.1", cfg.porta, cfg.chave):
        saida(f"[ok] Já existe um llama-server respondendo na porta {cfg.porta}.")
        return 0

    ambiente = ambiente_com_bibliotecas(executavel)
    log = Path.cwd() / "localdev-servidor.log"
    arquivo_log = open(log, "w", encoding="utf-8", errors="replace")
    processo = subprocess.Popen(comando, env=ambiente,
                                stdout=arquivo_log, stderr=subprocess.STDOUT)
    try:
        for tentativa in range(60):  # até ~2 min carregando o modelo
            if processo.poll() is not None:
                arquivo_log.close()
                saida(f"\n[erro] O llama-server encerrou sozinho (código {processo.returncode}).")
                linhas = log.read_text(encoding="utf-8", errors="replace").splitlines()
                saida(f"Últimas linhas de {log.name}:")
                for linha in linhas[-15:]:
                    saida("  " + linha)
                saida("Causas comuns: RAM insuficiente (baixe --contexto para 2048), "
                      "biblioteca .so não encontrada ou modelo corrompido.")
                saida("Diagnóstico completo: python3 localdev.py diagnostico")
                return 1
            if servidor_no_ar("127.0.0.1", cfg.porta, cfg.chave):
                break
            if tentativa % 5 == 4:
                saida(f"  carregando o modelo... ({(tentativa + 1) * 2}s)")
            time.sleep(2)
        else:
            saida("[aviso] Demorou a responder; pode ainda estar carregando.")
        saida("\n[ok] Servidor no ar. Deixe esta tela aberta no Termux.")
        ips = ips_locais()
        if ips:
            saida("IP(s) do celular na rede: " + ", ".join(ips))
            saida("No PC, uma vez só:  python3 localdev.py config --host " + ips[0])
            saida("Depois, na pasta do projeto:  python3 localdev.py")
        saida("Ctrl+C encerra o servidor.")
        processo.wait()
    except KeyboardInterrupt:
        saida("\nEncerrando o servidor...")
        processo.terminate()
        try:
            processo.wait(timeout=10)
        except subprocess.TimeoutExpired:
            processo.kill()
    return 0


def rodar_diagnostico(cfg: Config, saida=print) -> int:
    saida("=== diagnóstico LocalDev ===")
    saida(f"python:       {sys.version.split()[0]}")
    saida(f"pasta atual:  {Path.cwd()}")
    saida(f"termux:       {esta_no_termux()}")
    saida(f"IPs locais:   {', '.join(ips_locais()) or '(nenhum)'}")
    executavel = achar_executavel()
    saida(f"llama-server: {executavel or 'NÃO ENCONTRADO'}")
    for pasta in (Path.cwd() / "build" / "bin",
                  Path.home() / "llama.cpp" / "build" / "bin"):
        if pasta.is_dir():
            nomes = sorted(p.name for p in pasta.iterdir() if p.name.startswith("llama"))
            saida(f"  {pasta}: {', '.join(nomes) or '(sem arquivos llama*)'}")
        else:
            saida(f"  {pasta}: (pasta não existe)")
    modelos = achar_modelos()
    saida("modelos .gguf:")
    for modelo in modelos:
        saida(f"  {modelo} ({modelo.stat().st_size // (1024 * 1024)} MB)")
    if not modelos:
        saida("  (nenhum encontrado)")
    saida(f"porta {cfg.porta}:    " +
          ("respondendo" if servidor_no_ar("127.0.0.1", cfg.porta, cfg.chave)
           else "livre ou sem resposta"))
    livre = ram_livre_mb()
    saida(f"RAM livre:    {f'~{livre} MB' if livre is not None else '(não deu pra ler)'}")
    if executavel:
        ambiente = ambiente_com_bibliotecas(executavel)
        saida(f"pastas .so:   {ambiente['LD_LIBRARY_PATH']}")
        try:
            resultado = subprocess.run([executavel, "--version"], capture_output=True,
                                       text=True, timeout=15, env=ambiente)
            primeira = (resultado.stdout + resultado.stderr).strip().splitlines()
            saida(f"--version:    código {resultado.returncode}" +
                  (f" | {primeira[0]}" if primeira else ""))
        except (OSError, subprocess.TimeoutExpired) as erro:
            saida(f"--version:    falhou ao executar: {erro}")
    saida("=== fim do diagnóstico ===")
    return 0


def descobrir_servidor(cfg: Config, hosts: list[str] | None = None) -> list[str]:
    """Procura o llama-server na rede local (varre o /24 do PC)."""
    if hosts is None:
        bases = ips_locais()
        if not bases:
            return []
        prefixo = ".".join(bases[0].split(".")[:3])
        hosts = [f"{prefixo}.{i}" for i in range(1, 255)]
    encontrados: list[str] = []

    def testar(host: str) -> None:
        if servidor_no_ar(host, cfg.porta, cfg.chave, timeout=0.4):
            encontrados.append(host)

    with ThreadPoolExecutor(max_workers=64) as pool:
        list(pool.map(testar, hosts))
    return sorted(encontrados)
