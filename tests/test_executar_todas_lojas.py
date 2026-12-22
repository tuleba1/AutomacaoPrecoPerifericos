"""tools/executar_todas_lojas.py: descoberta, plano, circuit breaker e CLI (sem rede, sem banco)."""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from app.scrapers.site_factory import SiteFactory  # noqa: F401 - ajusta sys.path antes de patches 'scrapers.*'
from app.scrapers.base.produto_utils import RespostaPagina
from app.scrapers.categorias import GRUPO_POR_CANONICO, canonicos_do_grupo, suporta

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import executar_todas_lojas as etl  # noqa: E402


def sessao_falsa(linhas):
    sessao = MagicMock()
    sessao.__enter__.return_value = sessao
    sessao.execute.return_value.all.return_value = linhas
    return Mock(return_value=sessao)


def descobrir(linhas):
    with patch("database.connection.SessionLocal", sessao_falsa(linhas)):
        return etl.descobrir_categorias()


class DescobrirCategoriasTests(unittest.TestCase):
    def test_aliases_viram_canonico_com_dedup_e_ordem(self):
        linhas = [("mouse", "perifericos"), ("mouses", "perifericos"), ("fone", "perifericos"), ("headset", "perifericos"),
                  ("Caixa de Som", "perifericos"), ("gpu", "hardware"), ("placa-de-video", "hardware")]
        self.assertEqual(descobrir(linhas), ["mouse", "headset", "caixa-de-som", "placa-de-video"])

    def test_meta_e_desconhecido_ignorados(self):
        linhas = [("perifericos", None), ("periferico", None), ("abacaxi", "x"), ("teclado", "perifericos")]
        with self.assertLogs("executar_todas_lojas", "WARNING") as logs:
            self.assertEqual(descobrir(linhas), ["teclado"])
        self.assertTrue(any("abacaxi" in l for l in logs.output))

    def test_vazio(self):
        self.assertEqual(descobrir([]), [])

    def test_so_executa_select_com_filtro_ativo(self):
        factory = sessao_falsa([("mouse", "perifericos")])
        with patch("database.connection.SessionLocal", factory):
            etl.descobrir_categorias()
        sql = str(factory.return_value.execute.call_args.args[0]).upper()
        self.assertTrue(sql.lstrip().startswith("SELECT"))
        self.assertIn("ATIVO", sql)
        for proibido in ("INSERT", "UPDATE", "DELETE", "DROP"):
            self.assertNotIn(proibido, sql)
        factory.return_value.commit.assert_not_called()

    def test_categoria_template_divergente_gera_warning_e_usa_codigo(self):
        with self.assertLogs("executar_todas_lojas", "WARNING") as logs:
            self.assertEqual(descobrir([("ssd", "perifericos")]), ["ssd"])
        self.assertTrue(any("diverge" in l for l in logs.output))

    def test_categoria_template_igual_nao_gera_warning(self):
        with self.assertNoLogs("executar_todas_lojas", "WARNING"):
            descobrir([("ssd", "hardware"), ("mouse", None), ("teclado", "")])

    def test_canonico_inativo_e_pulado(self):
        # so o alias esta ativo no banco; o canonico (linha propria) nao: nao grava no id do alias
        with self.assertLogs("executar_todas_lojas", "ERROR"):
            self.assertEqual(descobrir([("fone", "perifericos"), ("mouse", "perifericos")]), ["mouse"])


class ResolverCategoriasTests(unittest.TestCase):
    def test_gpu_mouses(self):
        self.assertEqual(etl.resolver_categorias(["gpu", "mouses"]), ["placa-de-video", "mouse"])

    def test_hardware_expande_para_8(self):
        r = etl.resolver_categorias(["hardware"])
        self.assertEqual(len(r), 8)
        self.assertEqual(r, canonicos_do_grupo("hardware"))

    def test_grupos_todas_e_dedup(self):
        self.assertEqual(len(etl.resolver_categorias(["todas"])), len(GRUPO_POR_CANONICO))
        self.assertEqual(etl.resolver_categorias(["monitores", "monitor", "hardware", "gpu"])[0], "monitores-gamer")
        r = etl.resolver_categorias(["hardware", "gpu"])
        self.assertEqual(len(r), len(set(r)))

    def test_invalidos(self):
        for termo in ("abacaxi", "perifericos2", "periferico", "", "--x"):
            with self.subTest(termo=termo), self.assertRaises(ValueError):
                etl.resolver_categorias([termo])

    def test_argparse_erro_em_argumento_invalido(self):
        for argv in (["--categorias", "abacaxi"], ["--lojas", "amazon"], ["--max-paginas", "0"], ["--pausa", "-1"], ["--max-paginas", "x"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    etl._argumentos(argv)
                self.assertEqual(ctx.exception.code, 2)

    def test_argparse_categorias_validas(self):
        args = etl._argumentos(["--categorias", "gpu", "mouses", "--lojas", "kabum", "--pausa", "0"])
        self.assertEqual(args.categorias, ["placa-de-video", "mouse"])
        self.assertEqual(args.lojas, ["kabum"])
        self.assertIsNone(etl._argumentos([]).categorias)


class ScraperFalso:
    url = "https://www.kabum.com.br"
    fechado = False

    def acessar_pagina(self, url):
        return RespostaPagina(200, url, "x")

    def pesquisar_produto(self, produto):
        return RespostaPagina(200, self.url, "x")

    def extrair_produtos(self):
        from decimal import Decimal
        from app.scrapers.base.produto_utils import ProdutoColetado

        return [ProdutoColetado("Placa de Video X", "Marca", Decimal("100.00"), url="https://www.kabum.com.br/p/1")], 0

    def fechar(self):
        self.fechado = True


class ExecutarUmaTests(unittest.TestCase):
    def test_pulado_sem_caminho_nao_chama_execucao_nem_factory(self):
        with patch("app.scrapers.base.execucao.ExecucaoPesquisa") as exec_mock, \
             patch.object(SiteFactory, "criar_template_categoria") as fab:
            linha = etl.executar_uma("kabum", "acessorios")
        self.assertEqual(linha["status"], "pulado")
        exec_mock.assert_not_called()
        fab.assert_not_called()

    def test_pulado_categoria_desconhecida_e_meta(self):
        with patch("app.scrapers.base.execucao.ExecucaoPesquisa") as exec_mock:
            for cat in ("abacaxi", "perifericos"):
                self.assertEqual(etl.executar_uma("kabum", cat)["status"], "pulado")
            self.assertEqual(etl.executar_uma("loja-x", "mouse")["status"], "pulado")
        exec_mock.assert_not_called()

    def test_pulado_sem_template_registrado(self):
        with patch.object(SiteFactory, "criar_template_categoria", return_value=None), \
             patch("app.scrapers.base.execucao.ExecucaoPesquisa") as exec_mock:
            self.assertEqual(etl.executar_uma("kabum", "mouse")["status"], "pulado")
        exec_mock.assert_not_called()

    def test_obter_id_tipo_produto_recebe_canonico_e_template_do_grupo(self):
        repo = Mock()
        repo.obter_id_tipo_produto.return_value = None  # aborta cedo: nada e gravado
        repo.obter_site_por_nome.return_value = Mock(id_site=1, ativo=True)
        with patch("app.scrapers.base.execucao.ScraperRepository", return_value=repo), \
             patch.object(SiteFactory, "criar_template_categoria", return_value=ScraperFalso()) as fab:
            linha = etl.executar_uma("kabum", "GPU")
        fab.assert_called_once_with("kabum", "hardware")
        repo.obter_id_tipo_produto.assert_called_once_with("placa-de-video")
        self.assertEqual(linha["status"], "falha")
        repo.persistir_pesquisa_resumo_e_catalogo.assert_not_called()

    def test_sucesso_grava_com_id_do_canonico(self):
        repo = Mock()
        repo.obter_site_por_nome.return_value = Mock(id_site=7, ativo=True)
        repo.obter_id_tipo_produto.return_value = 33
        repo.valores_status_execucao.return_value = {"sucesso", "falha"}
        repo.persistir_pesquisa_resumo_e_catalogo.side_effect = lambda **kw: (len(kw["itens"]), 0)
        with patch("app.scrapers.base.execucao.ScraperRepository", return_value=repo), \
             patch.object(SiteFactory, "criar_template_categoria", return_value=ScraperFalso()):
            linha = etl.executar_uma("kabum", "gpu")
        self.assertEqual((linha["status"], linha["gravados"], linha["categoria"]), ("sucesso", 1, "gpu"))
        self.assertEqual(repo.persistir_pesquisa_resumo_e_catalogo.call_args.kwargs["id_tipo_produto"], 33)

    def test_excecao_vira_falha_sem_propagar(self):
        with patch.object(SiteFactory, "criar_template_categoria", side_effect=RuntimeError("boom")):
            linha = etl.executar_uma("kabum", "mouse")
        self.assertEqual(linha["status"], "falha")
        self.assertIn("boom", linha["erro"])


def _falso(mapa):
    """mapa[(loja, categoria)] -> status/erro; padrao sucesso."""
    chamadas = []

    def func(loja, categoria):
        chamadas.append((loja, categoria))
        base = etl._linha_base(loja, categoria)
        status, erro = mapa.get((loja, categoria), ("sucesso", None))
        return {**base, "status": status, "erro": erro}

    func.chamadas = chamadas
    return func


class PlanoTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(etl.time, "sleep")
        self.sleep = p.start()
        self.addCleanup(p.stop)

    def test_falha_de_uma_loja_nao_interrompe_outras(self):
        f = _falso({("pichau", "mouse"): ("falha", "ValueError: x")})
        linhas = etl.executar_plano(["pichau", "kabum"], ["mouse", "teclado"], 0, f)
        self.assertEqual(len(linhas), 4)
        self.assertIn(("kabum", "teclado"), f.chamadas)
        self.assertIn(("pichau", "teclado"), f.chamadas)  # falha comum nao e bloqueio

    def test_excecao_em_executar_uma_real_nao_derruba_outras_lojas(self):
        with patch.object(SiteFactory, "criar_template_categoria", side_effect=RuntimeError("x")):
            linhas = etl.executar_plano(["pichau", "kabum"], ["mouse"], 0)
        self.assertEqual([l["status"] for l in linhas], ["falha", "falha"])

    def test_circuit_breaker_apos_3_bloqueios(self):
        mapa = {("kabum", c): ("falha", "HTTP 403 Forbidden") for c in ("mouse", "teclado", "headset", "webcam", "fonte")}
        f = _falso(mapa)
        linhas = etl.executar_plano(["kabum", "pichau"], ["mouse", "teclado", "headset", "webcam", "fonte"], 0, f)
        self.assertEqual([c for l, c in f.chamadas if l == "kabum"], ["mouse", "teclado", "headset"])
        self.assertEqual(len([1 for l, _ in f.chamadas if l == "pichau"]), 5)  # outra loja segue
        restantes = [x for x in linhas if x["loja"] == "kabum"][3:]
        self.assertTrue(all(x["status"] == "pulado" and "bloqueada" in x["erro"] for x in restantes))

    def test_bloqueios_nao_consecutivos_nao_acionam(self):
        mapa = {("kabum", "mouse"): ("falha", "HTTP 429"), ("kabum", "teclado"): ("falha", "HTTP 503"),
                ("kabum", "headset"): ("sucesso", None), ("kabum", "webcam"): ("falha", "Cloudflare challenge")}
        f = _falso(mapa)
        etl.executar_plano(["kabum"], ["mouse", "teclado", "headset", "webcam", "fonte"], 0, f)
        self.assertEqual(len(f.chamadas), 5)

    def test_pulado_nao_zera_nem_conta_bloqueio_e_nao_dorme(self):
        mapa = {("kabum", "mouse"): ("falha", "HTTP 403"), ("kabum", "teclado"): ("falha", "HTTP 403"),
                ("kabum", "acessorios"): ("pulado", "sem caminho"), ("kabum", "headset"): ("falha", "HTTP 403")}
        f = _falso(mapa)
        etl.executar_plano(["kabum"], ["mouse", "teclado", "acessorios", "headset", "webcam"], 0, f)
        self.assertNotIn(("kabum", "webcam"), f.chamadas)
        self.assertEqual(self.sleep.call_count, 3)  # pulado nao dorme

    def test_pausa_repassada(self):
        etl.executar_plano(["kabum"], ["mouse"], 4.5, _falso({}))
        self.sleep.assert_called_once_with(4.5)

    def test_bloqueio_detectado_por_texto(self):
        for t in ("HTTP 403", "http=429", "Cloudflare", "bloqueio detectado", "503 Service"):
            self.assertTrue(etl._bloqueio(t), t)
        for t in ("timeout", "", None, "nenhum produto valido"):
            self.assertFalse(etl._bloqueio(t), t)

    def test_formatar_tabela_com_pulado(self):
        linha = {**etl._linha_base("kabum", "acessorios"), "status": "pulado", "erro": "sem caminho confirmado na loja", "duracao_s": 0.0}
        saida = etl.formatar_tabela([linha])
        self.assertIn("pulado kabum/acessorios", saida)


class MainTests(unittest.TestCase):
    def _rodar(self, argv, **patches):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            codigo = etl.main(argv)
        return codigo, saida.getvalue()

    def test_listar_nao_chama_templates_nem_banco(self):
        with patch.object(SiteFactory, "criar_template_categoria") as fab, \
             patch.object(etl, "executar_plano") as plano, \
             patch.object(etl, "descobrir_categorias") as desc, \
             patch("guarda_ambiente.exigir_banco_dev") as guard:
            codigo, texto = self._rodar(["--listar"])
        self.assertEqual(codigo, 0)
        for m in (fab, plano, desc, guard):
            m.assert_not_called()
        for c in GRUPO_POR_CANONICO:
            self.assertIn(c, texto)
        self.assertIn("/hardware/processadores", texto)

    def test_listar_filtra_lojas_e_categorias(self):
        with patch.object(etl, "executar_plano") as plano:
            codigo, texto = self._rodar(["--listar", "--lojas", "kabum", "--categorias", "gpu"])
        self.assertEqual(codigo, 0)
        self.assertIn("placa-de-video", texto)
        self.assertNotIn("mouse", texto)
        self.assertNotIn("pichau", texto)
        plano.assert_not_called()

    def test_dry_run_nao_coleta_nem_grava(self):
        with patch.object(SiteFactory, "criar_template_categoria") as fab, \
             patch.object(etl, "executar_plano") as plano, \
             patch.object(etl, "descobrir_categorias", return_value=["mouse", "acessorios", "ssd"]), \
             patch.object(etl, "amostras_por_loja") as amostras, \
             patch.object(Path, "write_text") as escrita, \
             patch("guarda_ambiente.exigir_banco_dev", return_value="pcprice_Dev"):
            codigo, texto = self._rodar(["--dry-run"])
        self.assertEqual(codigo, 0)
        for m in (fab, plano, amostras, escrita):
            m.assert_not_called()
        self.assertIn("EXECUTARIA", texto)
        self.assertIn("pulado", texto)
        self.assertRegex(texto, r"pulado\s+terabyte\s+acessorios")

    def test_dry_run_sem_categorias_retorna_1(self):
        with patch.object(etl, "descobrir_categorias", return_value=[]), patch("guarda_ambiente.exigir_banco_dev", return_value="x"):
            codigo, _ = self._rodar(["--dry-run"])
        self.assertEqual(codigo, 1)

    def test_main_exit_0_com_sucesso_e_pulado(self):
        linhas = [{**etl._linha_base("kabum", "mouse"), "status": "sucesso", "duracao_s": 1}, {**etl._linha_base("kabum", "ssd"), "status": "pulado", "duracao_s": 0}]
        with patch.object(etl, "executar_plano", return_value=linhas), \
             patch.object(etl, "amostras_por_loja", return_value={}), \
             patch.object(Path, "write_text"), patch.object(Path, "mkdir"), \
             patch("guarda_ambiente.exigir_banco_dev", return_value="pcprice_Dev"):
            codigo, _ = self._rodar(["--categorias", "mouse", "ssd", "--lojas", "kabum", "--pausa", "0"])
        self.assertEqual(codigo, 0)

    def test_main_exit_1_com_falha(self):
        linhas = [{**etl._linha_base("kabum", "mouse"), "status": "falha", "erro": "x", "duracao_s": 1}]
        with patch.object(etl, "executar_plano", return_value=linhas), \
             patch.object(etl, "amostras_por_loja", return_value={}), \
             patch.object(Path, "write_text"), patch.object(Path, "mkdir"), \
             patch("guarda_ambiente.exigir_banco_dev", return_value="pcprice_Dev"):
            codigo, _ = self._rodar(["--categorias", "mouse", "--lojas", "kabum"])
        self.assertEqual(codigo, 1)

    def test_main_aborta_fora_do_banco_dev(self):
        with patch("guarda_ambiente.exigir_banco_dev", side_effect=SystemExit("ABORTADO")), patch.object(etl, "executar_plano") as plano:
            with self.assertRaises(SystemExit):
                etl.main(["--categorias", "mouse"])
        plano.assert_not_called()

    def test_max_paginas_define_env_das_lojas(self):
        import os

        antes = {v: os.environ.get(v) for v in etl.ENV_MAX_PAGINAS.values()}
        try:
            with patch.object(etl, "executar_plano", return_value=[]), patch.object(etl, "amostras_por_loja", return_value={}), \
                 patch.object(Path, "write_text"), patch.object(Path, "mkdir"), \
                 patch("guarda_ambiente.exigir_banco_dev", return_value="x"):
                self._rodar(["--categorias", "mouse", "--lojas", "kabum", "--max-paginas", "2"])
            self.assertEqual(os.environ["KABUM_MAX_PAGINAS"], "2")
        finally:
            for k, v in antes.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_matriz_consistente_com_suporta(self):
        texto = etl.matriz_suporte()
        for linha in texto.splitlines()[2:]:
            celulas = [c.strip() for c in linha.split("|")]
            for loja, celula in zip(etl.LOJAS, celulas[2:]):
                self.assertEqual(celula != "-", suporta(loja, celulas[1]), (loja, celulas[1]))


if __name__ == "__main__":
    unittest.main()
