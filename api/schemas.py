"""Modelos de resposta da API."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class MaiorQueda(BaseModel):
    nome: str
    loja: str
    preco_inicial: float
    preco_final: float
    queda_pct: float
    dias: int


class KPIs(BaseModel):
    total_produtos: int
    total_lojas: int
    total_coletas: int
    ultima_coleta: datetime | None
    maior_queda_7d: MaiorQueda | None = Field(
        None, description="None quando ainda nao ha historico de pelo menos 2 dias na janela"
    )


class OfertaLoja(BaseModel):
    loja: str
    id_site: int
    nome_produto: str
    preco: float
    preco_original: float | None = None
    desconto_pct: float | None = None
    disponivel: bool | None = None
    url: str | None = None
    data_pesquisa: datetime
    desatualizado: bool = False
    menor_preco: bool = False


class ProdutoAgrupado(BaseModel):
    id: str
    nome: str
    marca: str | None
    categoria: str
    lojas: list[OfertaLoja]
    menor_preco: float
    loja_menor_preco: str
    comparavel: bool = Field(description="True quando ha preco recente em 2 ou mais lojas")
    economia_pct: float | None = None


class PaginaProdutos(BaseModel):
    total: int
    pagina: int
    por_pagina: int
    itens: list[ProdutoAgrupado]


class PontoHistorico(BaseModel):
    dia: date
    preco: float


class SerieLoja(BaseModel):
    loja: str
    nome_produto: str
    pontos: list[PontoHistorico]


class Historico(BaseModel):
    nome: str
    series: list[SerieLoja]


class ItemRanking(BaseModel):
    id: str
    nome: str
    loja: str
    preco: float
    preco_original: float | None = None
    url: str | None = None


class RankingCategoria(BaseModel):
    categoria: str
    grupo: str | None = None
    itens: list[ItemRanking]


class Loja(BaseModel):
    id_site: int
    nome: str
    link: str
    ativo: bool
    produtos: int
    ultima_coleta: datetime | None


class Categoria(BaseModel):
    categoria: str
    grupo: str | None = None
    produtos: int


class Execucao(BaseModel):
    id: int
    loja: str
    categoria: str
    iniciado_em: datetime
    finalizado_em: datetime | None
    duracao_s: float | None
    status: str
    itens_coletados: int | None
    mensagem_erro: str | None
