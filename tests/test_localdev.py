"""Testes do LocalDev AI com servidor falso (sem celular, sem modelo).

Rode com:  python3 -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from localdev.agente import Agente
from localdev.cliente import ClienteModelo, ErroModelo
from localdev.config import Config, carregar_config, salvar_config
from localdev.ferramentas import ErroFerramenta, Ferramentas
from localdev.protocolo import parse_acao
from localdev.servidor import descobrir_servidor, montar_comando


class ServidorFalso:
    """Imita o llama-server: /health e /v1/chat/completions com streaming SSE.

    ``respostas`` é uma fila: cada chamada de chat consome a próxima.
    """

    def __init__(self, respostas, chave="localdev"):
        self.respostas = list(respostas)
        self.chave = chave
        self.pedidos = []
        falso = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _autorizado(self):
                return self.headers.get("Authorization") == f"Bearer {falso.chave}"

            def do_GET(self):
                if not self._autorizado():
                    self.send_response(401); self.end_headers(); return
                corpo = b'{"status":"ok"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def do_POST(self):
                if not self._autorizado():
                    self.send_response(401); self.end_headers(); return
                tamanho = int(self.headers.get("Content-Length", 0))
                falso.pedidos.append(json.loads(self.rfile.read(tamanho) or b"{}"))
                texto = falso.respostas.pop(0) if falso.respostas else \
                    '{"a":"responder","texto":"fim"}'
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for i in range(0, len(texto), 7):  # pedaços pequenos = streaming
                    pedaco = json.dumps(
                        {"choices": [{"delta": {"content": texto[i:i + 7]}}]})
                    self.wfile.write(f"data: {pedaco}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.porta = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()


def criar_projeto(pasta: Path) -> Path:
    (pasta / "index.html").write_text(
        '<button id="botao">Oi</button>\n<script src="script.js"></script>\n',
        encoding="utf-8")
    (pasta / "script.js").write_text(
        'const botao = document.querySelector("#botao");\n'
        'botao.addEventListener("click", () => {\n'
        '  console.log("clicou");\n});\n', encoding="utf-8")
    return pasta


class TesteProtocolo(unittest.TestCase):
    def test_json_limpo(self):
        self.assertEqual(parse_acao('{"a":"ler","arquivo":"script.js"}'),
                         {"a": "ler", "arquivo": "script.js"})

    def test_com_cerca_e_texto_antes(self):
        texto = 'Claro! Aqui vai:\n```json\n{"a":"listar"}\n```'
        self.assertEqual(parse_acao(texto), {"a": "listar"})

    def test_virgula_sobrando_e_alias(self):
        acao = parse_acao('{"action":"read","file":"a.js",}')
        self.assertEqual(acao, {"a": "ler", "arquivo": "a.js"})

    def test_aspas_simples(self):
        self.assertEqual(parse_acao("{'a':'listar'}"), {"a": "listar"})

    def test_buscar_termo_no_campo_errado(self):
        acao = parse_acao('{"a":"buscar","buscar":"click"}')
        self.assertEqual(acao["termo"], "click")

    def test_texto_sem_json(self):
        self.assertIsNone(parse_acao("Desculpa, não sei."))
        self.assertIsNone(parse_acao(""))
        self.assertIsNone(parse_acao('{"a":"voar"}'))


class TesteFerramentas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projeto = criar_projeto(Path(self.tmp.name))
        self.f = Ferramentas(self.projeto)

    def tearDown(self):
        self.tmp.cleanup()

    def test_listar_ler_buscar(self):
        self.assertIn("script.js", self.f.listar())
        trecho = self.f.ler("script.js", 2, 3)
        self.assertIn("2: botao.addEventListener", trecho)
        self.assertIn("script.js:2", self.f.buscar("addEventListener"))
        self.assertIn("nada encontrado", self.f.buscar("xyzzy"))

    def test_bloqueia_fora_do_projeto_e_extensao(self):
        with self.assertRaises(ErroFerramenta):
            self.f.ler("../fora.js")
        with self.assertRaises(ErroFerramenta):
            self.f.ler("programa.exe")

    def test_edicao_search_replace(self):
        diff, novo = self.f.propor_edicao("script.js", '"clicou"', '"clicou!"')
        self.assertIn('+  console.log("clicou!");', diff)
        self.f.gravar("script.js", novo)
        self.assertIn("clicou!", (self.projeto / "script.js").read_text())
        self.assertTrue((self.projeto / "script.js.bak").exists())

    def test_edicao_invalida(self):
        with self.assertRaises(ErroFerramenta):  # trecho não existe
            self.f.propor_edicao("script.js", "não existe", "x")
        with self.assertRaises(ErroFerramenta):  # trecho repetido
            self.f.propor_edicao("script.js", "botao", "b")

    def test_criar_nao_sobrescreve(self):
        with self.assertRaises(ErroFerramenta):
            self.f.propor_criacao("script.js", "x")
        self.f.gravar("novo.html", self.f.propor_criacao("novo.html", "<p>oi</p>"))
        self.assertTrue((self.projeto / "novo.html").exists())

    def test_comando_e_bloqueios(self):
        self.assertIn("olá", self.f.rodar_comando("echo olá", timeout=5))
        with self.assertRaises(ErroFerramenta):
            self.f.validar_comando("sudo rm -rf /")
        self.assertIn("interrompido", self.f.rodar_comando("sleep 2", timeout=1))


class TesteClienteEAgente(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projeto = criar_projeto(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def _agente(self, servidor, respostas_usuario):
        cfg = Config(host="127.0.0.1", porta=servidor.porta,
                     projeto=str(self.projeto), max_passos=6)
        saidas = []
        fila = list(respostas_usuario)
        agente = Agente(cfg, entrada=lambda _p: fila.pop(0) if fila else "n",
                        saida=lambda *a, **k: saidas.append(" ".join(map(str, a))))
        return agente, saidas

    def test_cliente_streaming_e_chave(self):
        with ServidorFalso(["Olá, mundo!"]) as servidor:
            cliente = ClienteModelo(f"http://127.0.0.1:{servidor.porta}", "localdev")
            self.assertTrue(cliente.saude())
            pedacos = []
            texto = cliente.chat([{"role": "user", "content": "oi"}],
                                 ao_receber=pedacos.append)
            self.assertEqual(texto, "Olá, mundo!")
            self.assertGreater(len(pedacos), 1)  # veio em streaming
            errado = ClienteModelo(f"http://127.0.0.1:{servidor.porta}", "errada")
            with self.assertRaises(ErroModelo):
                errado.chat([{"role": "user", "content": "oi"}])

    def test_agente_edita_com_aprovacao(self):
        respostas = [
            '{"a":"ler","arquivo":"script.js"}',
            '{"a":"editar","arquivo":"script.js","buscar":"\\"clicou\\"",'
            '"trocar":"\\"clicou no botão!\\""}',
            '{"a":"responder","texto":"Troquei a mensagem do clique."}',
        ]
        with ServidorFalso(respostas) as servidor:
            agente, _ = self._agente(servidor, ["s"])
            resultado = agente.executar_tarefa("muda a mensagem do clique")
        self.assertIn("Troquei", resultado)
        self.assertIn("clicou no botão!", (self.projeto / "script.js").read_text())

    def test_agente_respeita_negacao(self):
        respostas = [
            '{"a":"editar","arquivo":"script.js","buscar":"\\"clicou\\"",'
            '"trocar":"\\"mudou\\""}',
            '{"a":"responder","texto":"Beleza, não mexi em nada."}',
        ]
        with ServidorFalso(respostas) as servidor:
            agente, _ = self._agente(servidor, ["n"])
            agente.executar_tarefa("muda a mensagem")
            # A observação de negação chegou ao modelo:
            ultima = servidor.pedidos[-1]["messages"][-1]["content"]
        self.assertIn("NEGOU", ultima)
        self.assertIn('"clicou"', (self.projeto / "script.js").read_text())

    def test_agente_comando_com_aprovacao(self):
        respostas = [
            '{"a":"comando","comando":"echo teste-ok"}',
            '{"a":"responder","texto":"Comando rodou."}',
        ]
        with ServidorFalso(respostas) as servidor:
            agente, _ = self._agente(servidor, ["s"])
            agente.executar_tarefa("roda um teste")
            ultima = servidor.pedidos[-1]["messages"][-1]["content"]
        self.assertIn("teste-ok", ultima)

    def test_parse_falho_vira_resposta(self):
        with ServidorFalso(["Não sei fazer isso.", "Sério, não sei."]) as servidor:
            agente, _ = self._agente(servidor, [])
            resultado = agente.executar_tarefa("faz algo impossível")
        self.assertEqual(resultado, "Sério, não sei.")

    def test_limite_de_passos(self):
        with ServidorFalso(['{"a":"listar"}'] * 10) as servidor:
            agente, saidas = self._agente(servidor, [])
            agente.cfg.max_passos = 3
            agente.executar_tarefa("lista sem parar")
        self.assertTrue(any("Limite de passos" in s for s in saidas))

    def test_descoberta(self):
        with ServidorFalso([]) as servidor:
            cfg = Config(porta=servidor.porta, chave="localdev")
            achados = descobrir_servidor(cfg, hosts=["127.0.0.1", "127.0.0.2"])
        self.assertEqual(achados, ["127.0.0.1"])


class TesteConfigEServidor(unittest.TestCase):
    def test_config_salvar_e_carregar(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "localdev.config.json"
            salvar_config(Config(host="192.168.0.10"), caminho)
            cfg, arquivo = carregar_config(caminho)
            self.assertEqual(cfg.host, "192.168.0.10")
            self.assertEqual(arquivo, caminho)

    def test_montar_comando_servidor(self):
        cfg = Config(porta=8080, chave="localdev", contexto_servidor=2048)
        comando = montar_comando("/home/x/llama.cpp/build/bin/llama-server",
                                 Path("/home/x/llama.cpp/qwen-coder-0.5b.gguf"), cfg)
        self.assertIn("--host", comando)
        self.assertIn("0.0.0.0", comando)
        self.assertIn("2048", comando)
        self.assertIn("--api-key", comando)


if __name__ == "__main__":
    unittest.main()
