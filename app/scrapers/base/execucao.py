"""Execucao generica de pesquisa: acesso -> paginacao -> extracao -> validacao -> persistencia."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlparse

from database.repositories.scraper_repository import ScraperRepository

from ..categorias import canonico
from ..validacao import validar_produtos

logger = logging.getLogger(__name__)

_RGX_HTTP = re.compile(r"HTTP\s*(\d{3})", re.IGNORECASE)


def _texto(valor) -> str | None:
    return valor if isinstance(valor, str) and valor.strip() else None


def _decimal(valor) -> Decimal | None:
    return valor if isinstance(valor, Decimal) else None


def _booleano(valor) -> bool | None:
    return valor if isinstance(valor, bool) else None


class ExecucaoPesquisa:
    """Executa um template de loja (precisa de `extrair_produtos()`) e persiste no banco."""

    def __init__(self, nome_site: str, repository: ScraperRepository | None = None):
        self.nome_site = nome_site
        self.repository = repository or ScraperRepository()

    @staticmethod
    def _status_falha(valores_enum: set[str]) -> str:
        if "falha" in valores_enum:
            return "falha"
        candidatos = [valor for valor in valores_enum if valor != "sucesso"]
        return candidatos[0] if candidatos else "sucesso"

    @staticmethod
    def _montar_erro(etapa: str, erro: Exception) -> str:
        http = getattr(erro, "http_status", None)
        if http is None:
            achado = _RGX_HTTP.search(str(erro))
            http = int(achado.group(1)) if achado else None
        sufixo = f" | http={http}" if http else ""
        return f"etapa={etapa}{sufixo} | {type(erro).__name__}: {erro}"[:2000]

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
            original = _decimal(getattr(produto, "preco_original", None))
            itens.append(
                {
                    "id_site": id_site,
                    "id_tipo_produto": id_tipo_produto,
                    "nome_produto": produto.nome_produto[:255],
                    "marca": (produto.marca or "")[:100] or None,
                    "preco": Decimal(produto.preco).quantize(Decimal("0.01")),
                    "data_pesquisa": data_pesquisa,
                    "url_produto": _texto(getattr(produto, "url", None)),
                    "disponivel": _booleano(getattr(produto, "disponivel", None)),
                    "preco_original": original.quantize(Decimal("0.01")) if original else None,
                }
            )
        return itens

    def _erro(self, produto: str, mensagem: str) -> dict:
        return {
            "status": "ERROR",
            "produto": produto,
            "erro": mensagem,
            "itens_coletados": 0,
            "coletados": 0,
            "validos": 0,
            "descartados": 0,
            "motivos_descarte": {},
        }

    def executar(self, scraper, produto: str) -> dict:
        # aliases (fone, mouses, gpu...) viram o tipo canonico: nunca grava no id da linha-alias
        produto = canonico(produto) or produto
        nome = self.nome_site
        iniciado_em = datetime.now()
        etapa = "validacao_site"
        itens_coletados = 0
        coletados = 0
        descartados_extracao = 0
        motivos: dict[str, int] = {}
        catalogo_inseridos = 0
        mensagem_erro = None
        status = "sucesso"
        validos = 0
        descartados_validacao = 0

        site = self.repository.obter_site_por_nome(nome)
        if site is None:
            logger.warning("Site %s nao encontrado na tabela sites. Fluxo encerrado.", nome)
            return self._erro(produto, f"site {nome} nao cadastrado em sites")

        id_site = site.id_site
        id_tipo_produto = self.repository.obter_id_tipo_produto(produto)
        if id_tipo_produto is None:
            logger.error("Tipo de produto nao encontrado para '%s'.", produto)
            return self._erro(produto, f"tipo de produto nao encontrado para '{produto}'")

        enum_status = self.repository.valores_status_execucao()
        status_falha = self._status_falha(enum_status)

        try:
            if not site.ativo:
                raise RuntimeError(f"site {nome} está inativo em public.sites")

            etapa = "acesso"
            pagina = scraper.acessar_pagina(scraper.url)
            if pagina is None or pagina.status_code != 200:
                codigo = getattr(pagina, "status_code", None)
                raise ValueError(
                    f"falha ao acessar URL base de {nome}"
                    + (f" (HTTP {codigo})" if codigo else "")
                )
            scraper._pagina_inicial = pagina

            etapa = "paginacao"
            resultado_pesquisa = scraper.pesquisar_produto(produto)
            if resultado_pesquisa.status_code != 200:
                raise ValueError(f"pesquisa retornou HTTP {resultado_pesquisa.status_code}")

            etapa = "extracao"
            produtos, descartados_extracao = scraper.extrair_produtos()
            coletados = len(produtos) + descartados_extracao
            extras = getattr(scraper, "motivos_extracao", None)
            motivos_extracao = dict(extras) if isinstance(extras, dict) else {}

            etapa = "validacao"
            dominio = urlparse(getattr(scraper, "url", "") or "").hostname
            relatorio = validar_produtos(
                produtos,
                dominio_loja=dominio if isinstance(dominio, str) else None,
                categoria=produto,
            )
            motivos = {**motivos_extracao}
            for chave, qtd in relatorio.motivos.items():
                motivos[chave] = motivos.get(chave, 0) + qtd
            fora_tipo = relatorio.motivos.get("fora_da_categoria", 0)
            if produtos and fora_tipo / len(produtos) > 0.8:
                logger.warning(
                    "%s/%s: %s de %s itens descartados por fora_da_categoria (caminho da loja errado?)",
                    nome, produto, fora_tipo, len(produtos),
                )
            validos = len(relatorio.validos)
            descartados_validacao = relatorio.total_descartados
            logger.info(
                "Coleta %s/%s | extraidos=%s | validos=%s | descartados_extracao=%s | descartados_validacao=%s",
                nome,
                produto,
                len(produtos),
                validos,
                descartados_extracao,
                relatorio.total_descartados,
            )
            if validos == 0:
                raise ValueError(
                    f"nenhum produto valido (extraidos={len(produtos)}, motivos={motivos})"
                )

            etapa = "insert"
            data_pesquisa = datetime.now()
            itens = self._preparar_itens_para_insert(
                id_site=id_site,
                id_tipo_produto=id_tipo_produto,
                data_pesquisa=data_pesquisa,
                produtos=relatorio.validos,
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
            status = "sucesso" if "sucesso" in enum_status else next(iter(enum_status))
        except Exception as erro:
            status = status_falha
            mensagem_erro = self._montar_erro(etapa, erro)
            logger.error("Erro no fluxo %s | %s", nome, mensagem_erro)
            logger.debug("Detalhe do erro", exc_info=True)
        finally:
            finalizar = getattr(type(scraper), "fechar", None)
            if callable(finalizar):
                try:
                    scraper.fechar()
                except Exception:  # noqa: BLE001 - limpeza nunca derruba a execucao
                    logger.debug("Falha ao fechar scraper", exc_info=True)
            finalizado_em = datetime.now()
            try:
                self.repository.registrar_execucao(
                    id_site=id_site,
                    id_tipo_produto=id_tipo_produto,
                    iniciado_em=iniciado_em,
                    finalizado_em=finalizado_em,
                    status=status,
                    itens_coletados=itens_coletados,
                    mensagem_erro=mensagem_erro,
                )
            except Exception:  # noqa: BLE001
                logger.exception("Nao foi possivel registrar execucao_scraper")

        descartados = descartados_extracao + descartados_validacao
        base = {
            "produto": produto,
            "itens_coletados": itens_coletados,
            "coletados": coletados,
            "validos": validos,
            "descartados": descartados,
            "motivos_descarte": motivos,
        }
        if mensagem_erro:
            return {"status": "ERROR", "erro": mensagem_erro, **base}

        return {
            "status": "OK",
            **base,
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
