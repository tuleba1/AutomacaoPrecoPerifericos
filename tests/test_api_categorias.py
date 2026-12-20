"""API e dashboard por categoria/grupo, 100% offline (sessao falsa). Integracao opcional com RUN_DB_INTEGRATION=1."""

import os
import re
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

try:
    from fastapi.testclient import TestClient
except Exception:
    TestClient = None

from api.services import consultas
from api.services.consultas import RELEVANCIA_NOME, categoria_canonica, normalizar, tipos_da_categoria, tipos_do_grupo
from app.scrapers.categorias import GRUPO_POR_CANONICO, canonicos_do_grupo

WEB = Path(__file__).resolve().parents[1] / "web"


def linha(tipo, nome, preco=100.0, loja="Kabum", id_site=1, marca="X", disponivel=True):
    return {"id_site": id_site, "nome_site": loja, "tipo_produto": tipo, "nome_produto": nome, "marca": marca,
            "preco": preco, "preco_original": None, "disponivel": disponivel, "url_produto": "https://x/p",
            "data_pesquisa": datetime.now()}


class SessaoCaptura:
    """Sessao falsa: guarda (sql, params) e devolve linhas fixas."""

    def __init__(self, linhas_all=()):
        self.chamadas = []
        self.linhas_all = list(linhas_all)

    def execute(self, sql, params=None):
        self.chamadas.append((str(sql), params or {}))
        r = MagicMock()
        r.all.return_value = self.linhas_all
        r.mappings.return_value.all.return_value = []
        return r


class TiposTests(unittest.TestCase):
    def test_categoria_gpu_igual_placa_de_video(self):
        self.assertEqual(tipos_da_categoria("gpu"), tipos_da_categoria("placa-de-video"))
        # a forma bruta digitada entra no filtro (superset inofensivo); canonicas e aliases coincidem
        self.assertTrue(set(tipos_da_categoria("gpu")) <= set(tipos_da_categoria("Placa de Video")))
        self.assertEqual(tipos_da_categoria("GPU"), tipos_da_categoria("gpu"))

    def test_tipos_legados_continuam_contados(self):
        self.assertTrue({"fone", "fone-de-ouvido", "headset", "headsets", "fones"} <= set(tipos_da_categoria("headset")))
        self.assertIn("caixa de som", tipos_da_categoria("caixa-de-som"))
        self.assertIn("acessórios", tipos_da_categoria("acessorios"))
        self.assertIn("mouses", tipos_da_categoria("mouse"))

    def test_categoria_desconhecida_vira_so_ela_mesma(self):
        self.assertEqual(tipos_da_categoria("Abacaxi"), ["abacaxi"])
        self.assertEqual(tipos_da_categoria(""), [""])

    def test_tipos_do_grupo(self):
        hw = set(tipos_do_grupo("hardware"))
        self.assertTrue({"processador", "cpu", "gpu", "placa-de-video", "ram", "psu"} <= hw)
        self.assertFalse({"mouse", "headset", "monitores-gamer"} & hw)
        self.assertEqual(tipos_do_grupo("nada"), [])

    def test_categoria_canonica(self):
        self.assertEqual(categoria_canonica("caixa de som"), "caixa-de-som")
        self.assertEqual(categoria_canonica("Fone"), "headset")
        self.assertEqual(categoria_canonica("estranho"), "estranho")
        self.assertEqual(categoria_canonica(None), "")


class RelevanciaTests(unittest.TestCase):
    DENTRO = {
        "mouse": ["Mouse Gamer Logitech G203"], "teclado": ["Teclado Mecanico Redragon"],
        "headset": ["Headset Gamer HyperX", "Fone de Ouvido JBL"],
        "mousepad": ["Mousepad Gamer Pichau", "Mouse Pad Speed Grande"], "microfone": ["Microfone Condensador Fifine"],
        "webcam": ["Webcam Logitech C920"], "caixa-de-som": ["Caixa de Som JBL Flip", "Soundbar Samsung"],
        "processador": ["Processador AMD Ryzen 5 5600"], "placa-mae": ["Placa-Mãe MSI B550", "Placa Mãe Gigabyte"],
        "memoria": ["Memória RAM Kingston 16GB"], "placa-de-video": ["Placa de Vídeo RTX 4060", "GPU Zotac"],
        "hd": ["HD Seagate 2TB", "HDD WD Blue", "Disco Rígido Toshiba"], "ssd": ["SSD Kingston NV2 1TB"],
        "fonte": ["Fonte 650W Corsair CV650 80 Plus", "Fonte de Alimentação MSI"], "gabinete": ["Gabinete Gamer Pichau"],
        "monitores-gamer": ["Monitor Gamer AOC 24", "Monitores LG"],
    }
    FORA = {
        "mouse": ["Suporte para Mouse", "Mousepad Gamer"], "teclado": ["Mouse e Teclado Combo"],
        "mousepad": ["Mouse Gamer Logitech"], "processador": ["Cooler para Processador", "Water Cooler Processador"],
        "placa-de-video": ["Cabo para placa de vídeo", "Suporte para Placa de Vídeo"], "placa-mae": ["Cooler Placa Mãe"],
        "memoria": ["Cooler para Memória", "Pasta Térmica"], "fonte": ["Cabo para Fonte", "Suporte de Fonte"],
        "monitores-gamer": ["Smart TV SEMP", "Suporte para Monitor", "Cabo HDMI para Monitor", "Lightbar para Monitor"],
        "ssd": ["Gabinete para SSD", "Case para SSD externo"], "hd": ["Gaveta para HD"],
        "gabinete": ["Fan para Gabinete"], "caixa-de-som": ["Suporte para Caixa de Som"], "webcam": ["Suporte para Webcam"],
    }

    def test_regras_cobrem_categorias_conhecidas(self):
        for c in GRUPO_POR_CANONICO:
            if c != "acessorios":
                self.assertIn(c, RELEVANCIA_NOME, c)
        self.assertNotIn("acessorios", RELEVANCIA_NOME)
        for c in RELEVANCIA_NOME:
            self.assertIn(c, GRUPO_POR_CANONICO)

    def test_nomes_relevantes_passam(self):
        for c, nomes in self.DENTRO.items():
            for n in nomes:
                with self.subTest(c=c, nome=n):
                    self.assertTrue(RELEVANCIA_NOME[c].search(normalizar(n)))

    def test_acessorios_e_impostores_ficam_fora(self):
        for c, nomes in self.FORA.items():
            for n in nomes:
                with self.subTest(c=c, nome=n):
                    self.assertFalse(RELEVANCIA_NOME[c].search(normalizar(n)))

    def test_menores_precos_aplica_relevancia(self):
        rows = [
            linha("placa-de-video", "Cabo para placa de vídeo", 10), linha("placa-de-video", "Placa de Vídeo RTX 4060", 1800, marca="Zotac"),
            linha("fonte", "Fonte 650W Corsair CV650", 350, marca="Corsair"), linha("acessorios", "Qualquer coisa", 5),
        ]
        with patch.object(consultas, "buscar_precos_atuais", return_value=rows):
            r = consultas.menores_precos(MagicMock(), categoria=None, limite=5)
        nomes = {c["categoria"]: [i["nome"] for i in c["itens"]] for c in r}
        self.assertEqual(nomes["placa-de-video"], ["Placa de Vídeo RTX 4060"])
        self.assertEqual(nomes["fonte"], ["Fonte 650W Corsair CV650"])
        self.assertEqual(nomes["acessorios"], ["Qualquer coisa"])  # sem regra = sem filtro
        self.assertEqual({c["categoria"]: c["grupo"] for c in r}["fonte"], "hardware")
        # ordenado por grupo e depois nome
        grupos = [c["grupo"] for c in r]
        self.assertEqual(grupos, sorted(grupos))

    def test_menores_precos_processador_dentro_e_cooler_fora(self):
        """BUG consultas.py:223 - regex '^processadores?\\b' nao casa 'processador' (so 'processadore(s)')."""
        rows = [linha("processador", "Cooler para Processador", 50), linha("processador", "Processador AMD Ryzen 5", 700, marca="AMD")]
        with patch.object(consultas, "buscar_precos_atuais", return_value=rows):
            r = consultas.menores_precos(MagicMock(), categoria=None, limite=5)
        self.assertEqual([[i["nome"] for i in c["itens"]] for c in r if c["categoria"] == "processador"], [["Processador AMD Ryzen 5"]])

    def test_menores_precos_alias_legado_agrupa_na_canonica_e_limite(self):
        rows = [linha("fone", f"Headset {i}", 10 + i, marca=f"M{i}") for i in range(4)] + [linha("caixa de som", "Caixa de Som JBL", 99)]
        with patch.object(consultas, "buscar_precos_atuais", return_value=rows):
            r = consultas.menores_precos(MagicMock(), categoria=None, limite=2)
        por = {c["categoria"]: c for c in r}
        self.assertEqual(len(por["headset"]["itens"]), 2)
        self.assertEqual(por["headset"]["itens"][0]["preco"], 10)
        self.assertIn("caixa-de-som", por)

    def test_menores_precos_ignora_indisponivel_e_antigo(self):
        antigo = linha("mouse", "Mouse Velho", 1)
        antigo["data_pesquisa"] = datetime(2020, 1, 1)
        with patch.object(consultas, "buscar_precos_atuais", return_value=[antigo, linha("mouse", "Mouse Esgotado", 2, disponivel=False)]):
            self.assertEqual(consultas.menores_precos(MagicMock(), categoria=None, limite=5), [])


class SqlParamsTests(unittest.TestCase):
    def test_categoria_alias_e_canonico_geram_mesmos_tipos(self):
        a, b = SessaoCaptura(), SessaoCaptura()
        consultas.buscar_precos_atuais(a, categoria="gpu")
        consultas.buscar_precos_atuais(b, categoria="placa-de-video")
        self.assertEqual(a.chamadas[0][1]["tipos"], b.chamadas[0][1]["tipos"])

    def test_grupo_filtra_so_tipos_do_grupo_e_usa_bind(self):
        s = SessaoCaptura()
        consultas.buscar_precos_atuais(s, grupo="hardware", q="x'; DROP TABLE y;--")
        sql, params = s.chamadas[0]
        self.assertIn(":tipos_grupo", sql)
        self.assertNotIn("DROP", sql)
        tipos = set(params["tipos_grupo"])
        self.assertTrue({"processador", "gpu", "ssd"} <= tipos)
        self.assertFalse({"mouse", "teclado", "headset"} & tipos)

    def test_sem_filtros_sem_params_de_tipo(self):
        s = SessaoCaptura()
        consultas.buscar_precos_atuais(s)
        self.assertNotIn("tipos", s.chamadas[0][1])
        self.assertNotIn("tipos_grupo", s.chamadas[0][1])


class CategoriasConsultaTests(unittest.TestCase):
    def test_categorias_devolve_grupo_ordem_e_soma_legados(self):
        s = SessaoCaptura([("fone", 3), ("headset", 2), ("caixa de som", 1), ("gpu", 4), ("monitores-gamer", 5), ("mouse", 7), ("esquisito", 1)])
        r = consultas.categorias(s)
        por = {d["categoria"]: d for d in r}
        self.assertEqual(por["headset"], {"categoria": "headset", "grupo": "perifericos", "produtos": 5})
        self.assertEqual(por["caixa-de-som"]["produtos"], 1)
        self.assertEqual(por["placa-de-video"]["grupo"], "hardware")
        self.assertEqual(por["monitores-gamer"]["grupo"], "monitores")
        self.assertIsNone(por["esquisito"]["grupo"])
        ordem = [(d["grupo"] is None, d["grupo"] or "", d["categoria"]) for d in r]
        self.assertEqual(ordem, sorted(ordem))
        self.assertEqual(r[-1]["categoria"], "esquisito")  # desconhecido por ultimo


@unittest.skipIf(TestClient is None, "httpx nao instalado")
class RotasOfflineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from api.deps import get_session
        from api.main import app

        cls.app = app
        cls.sessao = SessaoCaptura()
        app.dependency_overrides[get_session] = lambda: cls.sessao
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.app.dependency_overrides.clear()

    def setUp(self):
        self.sessao.chamadas.clear()
        self.sessao.linhas_all = []

    def test_api_categorias_devolve_grupo(self):
        self.sessao.linhas_all = [("gpu", 2), ("mouse", 1), ("monitor", 3)]
        r = self.client.get("/api/categorias")
        self.assertEqual(r.status_code, 200)
        dados = {d["categoria"]: d for d in r.json()}
        self.assertEqual(dados["placa-de-video"]["grupo"], "hardware")
        self.assertEqual(dados["mouse"]["grupo"], "perifericos")
        self.assertEqual(dados["monitores-gamer"], {"categoria": "monitores-gamer", "grupo": "monitores", "produtos": 3})

    def test_produtos_categoria_alias_igual_canonico(self):
        self.client.get("/api/produtos", params={"categoria": "gpu"})
        self.client.get("/api/produtos", params={"categoria": "placa-de-video"})
        self.assertEqual(self.sessao.chamadas[0][1]["tipos"], self.sessao.chamadas[1][1]["tipos"])

    def test_produtos_grupo_hardware_filtra(self):
        r = self.client.get("/api/produtos", params={"grupo": "hardware"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["total"], 0)
        tipos = set(self.sessao.chamadas[0][1]["tipos_grupo"])
        self.assertIn("processador", tipos)
        self.assertNotIn("mouse", tipos)

    def test_menores_precos_com_grupo(self):
        r = self.client.get("/api/menores-precos", params={"grupo": "monitores"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(self.sessao.chamadas[0][1]["tipos_grupo"]), set(tipos_do_grupo("monitores")))

    def test_todos_os_grupos_validos(self):
        for g in ("perifericos", "hardware", "monitores"):
            for rota in ("/api/produtos", "/api/menores-precos", "/api/maiores-precos"):
                self.assertEqual(self.client.get(rota, params={"grupo": g}).status_code, 200, (rota, g))

    def test_grupo_invalido_422(self):
        for g in ("games", "", "Hardware", "hardware ", "hardware\n", "todas", "hardware|mouse", "../x"):
            for rota in ("/api/produtos", "/api/menores-precos", "/api/maiores-precos"):
                with self.subTest(rota=rota, grupo=g):
                    self.assertEqual(self.client.get(rota, params={"grupo": g}).status_code, 422)

    def test_nul_422(self):
        for rota, campo in (("/api/produtos", "q"), ("/api/produtos", "loja"), ("/api/produtos", "categoria"), ("/api/menores-precos", "categoria"), ("/api/maiores-precos", "categoria")):
            with self.subTest(rota=rota, campo=campo):
                self.assertEqual(self.client.get(f"{rota}?{campo}=a%00b").status_code, 422)
        self.assertEqual(self.client.get("/api/produtos?grupo=hardware%00").status_code, 422)
        self.assertEqual(self.sessao.chamadas, [])  # nada chegou ao banco

    def test_limites_de_tamanho(self):
        self.assertEqual(self.client.get("/api/produtos", params={"categoria": "a" * 51}).status_code, 422)
        self.assertEqual(self.client.get("/api/produtos", params={"q": "a" * 101}).status_code, 422)

    def test_categoria_desconhecida_nao_quebra(self):
        r = self.client.get("/api/produtos", params={"categoria": "abacaxi"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.sessao.chamadas[0][1]["tipos"], ["abacaxi"])

    def test_grupo_e_categoria_juntos_aplicam_ambos(self):
        self.client.get("/api/produtos", params={"grupo": "hardware", "categoria": "mouse"})
        p = self.sessao.chamadas[0][1]
        self.assertIn("tipos", p)
        self.assertIn("tipos_grupo", p)

    def test_schema_categoria_tem_grupo(self):
        from api import schemas

        self.assertIn("grupo", schemas.Categoria.model_fields)
        self.assertIsNone(schemas.Categoria(categoria="x", produtos=1).grupo)


class WebSegurancaTests(unittest.TestCase):
    def test_app_js_sem_innerhtml_e_afins(self):
        js = (WEB / "app.js").read_text(encoding="utf-8")
        for proibido in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setAttribute(\"on", "setTimeout(\""):
            self.assertNotIn(proibido, js, proibido)

    def test_index_sem_handlers_inline_e_com_filtro_de_grupo(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", html, re.I), "handler inline encontrado")
        self.assertIn('id="filtro-grupo"', html)
        for g in ("perifericos", "hardware", "monitores"):
            self.assertIn(f'data-grupo="{g}"', html)
        self.assertIn('data-grupo=""', html)  # aba "Todos"

    def test_app_js_envia_grupo_e_usa_optgroup(self):
        js = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("optgroup", js)
        self.assertGreaterEqual(js.count("grupo: estado.grupo"), 2)  # produtos e ranking


@unittest.skipUnless(os.getenv("RUN_DB_INTEGRATION") == "1", "defina RUN_DB_INTEGRATION=1 (somente leitura, transacao desfeita)")
class IntegracaoBancoTests(unittest.TestCase):
    def test_categorias_reais_somente_leitura(self):
        from database.connection import SessionLocal

        with SessionLocal() as session:
            try:
                r = consultas.categorias(session)
                self.assertTrue(r)
                for d in r:
                    self.assertEqual(d["categoria"], categoria_canonica(d["categoria"]))
                    self.assertEqual(d["grupo"], GRUPO_POR_CANONICO.get(d["categoria"]))
                for g in ("perifericos", "hardware", "monitores"):
                    itens = consultas.listar_produtos(session, q=None, loja=None, categoria=None, grupo=g, ordem="menor_preco", pagina=1, por_pagina=5)["itens"]
                    self.assertTrue(all(i["categoria"] in canonicos_do_grupo(g) for i in itens))
            finally:
                session.rollback()


if __name__ == "__main__":
    unittest.main()
