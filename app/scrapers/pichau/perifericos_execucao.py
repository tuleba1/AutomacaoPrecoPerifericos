from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal

from database.repositories.scraper_repository import ScraperRepository

try:
    from scrapers.pichau.templates.perifericos import PichauPerifericosTemplate
except ImportError:
    from app.scrapers.pichau.templates.perifericos import PichauPerifericosTemplate


logger = logging.getLogger(__name__)


class PichauPerifericosExecucao:
    def __init__(self, repository: ScraperRepository | None = None):
        self.repository = repository or ScraperRepository()

    def _status_falha(self, valores_enum: set[str]) -> str:
        if "falha" in valores_enum:
            return "falha"
        candidatos = [valor for valor in valores_enum if valor != "sucesso"]
        if candidatos:
            return candidatos[0]
        return "sucesso"

    @staticmethod
    def _montar_erro(etapa: str, erro: Exception) -> str:
        return f"etapa={etapa} | {type(erro).__name__}: {erro}"

    @staticmethod
    def _preparar_itens_para_insert(
        *,
        id_site: int,
        id_tipo_produto: int,
        data_pesquisa: datetime,
        produtos,
    ) -> list[dict[str, object]]:
        itens = []
        for produto in produtos:
            itens.append(
                {
                    "id_site": id_site,
                    "id_tipo_produto": id_tipo_produto,
                    "nome_produto": produto.nome_produto[:255],
                    "marca": (produto.marca or "")[:100] or None,
                    "preco": Decimal(produto.preco).quantize(Decimal("0.01")),
                    "data_pesquisa": data_pesquisa,
                }
            )
        return itens

    def executar(
        self,
        scraper: PichauPerifericosTemplate,
        produto: str,
    ) -> dict:
        iniciado_em = datetime.now()
        finalizado_em = iniciado_em
        etapa = "validacao_site"
        itens_coletados = 0
        descartados = 0
        catalogo_inseridos = 0
        mensagem_erro = None
        status = "sucesso"

        site = self.repository.obter_site_por_nome("Pichau")
        if site is None:
            logger.warning("Site Pichau nÃo encontrado na tabela sites. Fluxo encerrado.")
            return {
                "status": "ERROR",
                "produto": produto,
                "erro": "site Pichau nÃ£o cadastrado em sites",
                "itens_coletados": 0,
                "descartados": 0,
            }

        id_site = site.id_site
        id_tipo_produto = self.repository.obter_id_tipo_produto(produto)
        if id_tipo_produto is None:
            logger.error("Tipo de produto nÃo encontrado para '%s'.", produto)
            return {
                "status": "ERROR",
                "produto": produto,
                "erro": f"tipo de produto nÃo encontrado para '{produto}'",
                "itens_coletados": 0,
                "descartados": 0,
            }

        enum_status = self.repository.valores_status_execucao()
        status_falha = self._status_falha(enum_status)

        try:
            if not site.ativo:
                raise RuntimeError("site Pichau está inativo em public.sites")

            etapa = "acesso"
            pagina = scraper.acessar_pagina(scraper.url)
            if pagina is None or pagina.status_code != 200:
                raise ValueError("falha ao acessar URL base da Pichau")
            scraper._pagina_inicial = pagina

            etapa = "paginacao"
            resultado_pesquisa = scraper.pesquisar_produto(produto)
            if resultado_pesquisa.status_code != 200:
                raise ValueError(
                    f"pesquisa retornou HTTP {resultado_pesquisa.status_code}"
                )

            etapa = "extracao"
            produtos, descartados = scraper.extrair_produtos()
            logger.info(
                "Coleta finalizada | paginas=%s | validos=%s | descartados=%s",
                len(scraper.obter_html_paginas()),
                len(produtos),
                descartados,
            )

            etapa = "insert"
            data_pesquisa = datetime.now()
            itens = self._preparar_itens_para_insert(
                id_site=id_site,
                id_tipo_produto=id_tipo_produto,
                data_pesquisa=data_pesquisa,
                produtos=produtos,
            )
            produtos_catalogo = [
                {
                    "nome_padrao": (item["nome_produto"] or "")[:255],
                    "nome_marca": (item["marca"] or "")[:100],
                }
                for item in itens
            ]
            itens_coletados, catalogo_inseridos = (
                self.repository.persistir_pesquisa_resumo_e_catalogo(
                    id_site=id_site,
                    id_tipo_produto=id_tipo_produto,
                    itens=itens,
                    data_pesquisa=data_pesquisa,
                    produtos_catalogo=produtos_catalogo,
                )
            )
            logger.info(
                "Persistencia concluida | pesquisa_preco=%s | catalogo_novos=%s",
                itens_coletados,
                catalogo_inseridos,
            )

            status = "sucesso" if "sucesso" in enum_status else next(iter(enum_status))
        except Exception as erro:
            status = status_falha
            mensagem_erro = self._montar_erro(etapa, erro)
            logger.exception("Erro no fluxo Pichau | %s", mensagem_erro)
        finally:
            finalizado_em = datetime.now()
            self.repository.registrar_execucao(
                id_site=id_site,
                id_tipo_produto=id_tipo_produto,
                iniciado_em=iniciado_em,
                finalizado_em=finalizado_em,
                status=status,
                itens_coletados=itens_coletados,
                mensagem_erro=mensagem_erro,
            )
            logger.info(
                "ExecuÃ§Ã£o registrada | status=%s | itens=%s | duracao=%ss",
                status,
                itens_coletados,
                round((finalizado_em - iniciado_em).total_seconds(), 2),
            )

        if mensagem_erro:
            return {
                "status": "ERROR",
                "produto": produto,
                "erro": mensagem_erro,
                "itens_coletados": itens_coletados,
                "descartados": descartados,
            }

        return {
            "status": "OK",
            "produto": produto,
            "itens_coletados": itens_coletados,
            "descartados": descartados,
            "etapas": {
                "acessar_pagina": {"status": "OK"},
                "pesquisar_produto": {"status": "OK"},
                "extrair_produtos": {"status": "OK"},
                "persistencia": {
                    "status": "OK",
                    "inseridos": itens_coletados,
                    "catalogo_inseridos": catalogo_inseridos,
                },
            },
        }
