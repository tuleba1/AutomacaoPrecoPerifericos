from __future__ import annotations

import os

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from database.connection import SessionLocal

# Chave do lock transacional que serializa a gravacao do catalogo entre coletores de lojas diferentes.
CHAVE_CATALOGO = 7_310_042_002


@dataclass(frozen=True)
class SiteInfo:
    id_site: int
    nome_site: str
    ativo: bool


try:
    from app.scrapers.categorias import canonico as canonico_de
except ImportError:  # pragma: no cover
    def canonico_de(_valor):
        return None


class ScraperRepository:
    def __init__(self, session_factory=SessionLocal):
        self._session_factory = session_factory

    def obter_site_por_nome(self, nome_site: str) -> SiteInfo | None:
        query = text(
            """
            SELECT id_site, nome_site, ativo
            FROM public.sites
            WHERE lower(nome_site) = lower(:nome_site)
            LIMIT 1
            """
        )
        with self._session_factory() as session:
            row = session.execute(query, {"nome_site": nome_site}).mappings().first()
        if row is None:
            return None
        return SiteInfo(
            id_site=int(row["id_site"]),
            nome_site=str(row["nome_site"]),
            ativo=bool(row["ativo"]),
        )

    def obter_id_tipo_produto(self, nome_produto: str) -> int | None:
        termos = [termo for termo in nome_produto.casefold().split() if termo]
        if nome_produto.strip():
            termos.insert(0, nome_produto.strip())

        query = text(
            """
            SELECT id_tipo_produto
            FROM public.tipos_produto
            WHERE ativo = TRUE
              AND lower(tipo_produto) = lower(:tipo_produto)
            LIMIT 1
            """
        )

        with self._session_factory() as session:
            for termo in termos:
                row = session.execute(
                    query,
                    {"tipo_produto": termo},
                ).first()
                if row:
                    return int(row[0])
        return None

    def obter_categoria_template_por_produto(self, nome_produto: str) -> str | None:
        produto_env = (os.getenv("TEMPLATE_PRODUTO") or "").strip()
        nome_base = produto_env or nome_produto
        nome_base = canonico_de(nome_base) or nome_base

        termos = [termo for termo in nome_base.casefold().split() if termo]
        if nome_base.strip():
            termos.insert(0, nome_base.strip())

        query = text(
            """
            SELECT categoria_template
            FROM public.tipos_produto
            WHERE ativo = TRUE
              AND categoria_template IS NOT NULL
              AND lower(tipo_produto) = lower(:tipo_produto)
            LIMIT 1
            """
        )

        with self._session_factory() as session:
            for termo in termos:
                row = session.execute(
                    query,
                    {"tipo_produto": termo},
                ).first()
                if row and row[0]:
                    return str(row[0])

        return None



    def valores_status_execucao(self) -> set[str]:
        query = text(
            """
            SELECT enumlabel
            FROM pg_type t
            JOIN pg_enum e ON t.oid = e.enumtypid
            JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE n.nspname = 'public'
              AND t.typname = 'status_execucao'
            """
        )
        with self._session_factory() as session:
            return {str(row[0]) for row in session.execute(query).all()}

    @staticmethod
    def _executar_insert_lote(
        session: Session,
        itens: list[dict],
    ) -> int:
        if not itens:
            return 0

        query = text(
            """
            INSERT INTO public.pesquisa_preco (
                id_site,
                id_tipo_produto,
                nome_produto,
                marca,
                preco,
                data_pesquisa,
                url_produto,
                disponivel,
                preco_original
            )
            VALUES (
                :id_site,
                :id_tipo_produto,
                :nome_produto,
                :marca,
                :preco,
                :data_pesquisa,
                :url_produto,
                :disponivel,
                :preco_original
            )
            """
        )
        # colunas opcionais (historico de precos): garante chaves em todos os itens
        itens = [
            {"url_produto": None, "disponivel": None, "preco_original": None, **item}
            for item in itens
        ]
        session.execute(query, itens)
        return len(itens)

    @staticmethod
    def _upsert_resumo(
        session: Session,
        id_site: int,
        id_tipo_produto: int,
        quantidade: int,
        data_referencia: datetime,
    ) -> None:
        query = text(
            """
            INSERT INTO public.resumo_pesquisa (
                id_site,
                id_tipo_produto,
                quantidade_pesquisada,
                ultima_data_pesquisada
            )
            VALUES (
                :id_site,
                :id_tipo_produto,
                :quantidade_pesquisada,
                :ultima_data_pesquisada
            )
            ON CONFLICT (id_site, id_tipo_produto)
            DO UPDATE SET
                quantidade_pesquisada = EXCLUDED.quantidade_pesquisada,
                ultima_data_pesquisada = EXCLUDED.ultima_data_pesquisada
            """
        )
        session.execute(
            query,
            {
                "id_site": id_site,
                "id_tipo_produto": id_tipo_produto,
                "quantidade_pesquisada": quantidade,
                "ultima_data_pesquisada": data_referencia,
            },
        )

    @staticmethod
    def _upsert_marcas(
        session: Session,
        nomes_marcas: list[str],
    ) -> dict[str, int]:
        marcas_normalizadas = []
        for nome in nomes_marcas:
            nome_limpo = (nome or "").strip()[:100]
            if nome_limpo:
                marcas_normalizadas.append(nome_limpo)

        marcas_unicas = sorted(set(marcas_normalizadas))  # ordem estavel: evita deadlock entre lojas
        if not marcas_unicas:
            return {}

        insert_marca = text(
            """
            INSERT INTO public.marcas (nome_marca)
            VALUES (:nome_marca)
            ON CONFLICT (nome_marca)
            DO NOTHING
            """
        )
        session.execute(insert_marca, [{"nome_marca": nome} for nome in marcas_unicas])

        select_marca = text(
            """
            SELECT id_marca
            FROM public.marcas
            WHERE nome_marca = :nome_marca
            LIMIT 1
            """
        )
        mapa: dict[str, int] = {}
        for nome in marcas_unicas:
            row = session.execute(select_marca, {"nome_marca": nome}).first()
            if row:
                mapa[nome] = int(row[0])
        return mapa

    @classmethod
    def _upsert_produtos_catalogo(
        cls,
        session: Session,
        id_tipo_produto: int,
        produtos_catalogo: list[dict[str, str]],
    ) -> int:
        if not produtos_catalogo:
            return 0

        itens_normalizados: list[tuple[str, str]] = []
        for item in produtos_catalogo:
            nome_padrao = str(item.get("nome_padrao") or "").strip()[:255]
            nome_marca = str(item.get("nome_marca") or "").strip()[:100]
            if not nome_padrao or not nome_marca:
                continue
            itens_normalizados.append((nome_padrao, nome_marca))

        itens_unicos = list(dict.fromkeys(itens_normalizados))
        if not itens_unicos:
            return 0

        marcas_por_nome = cls._upsert_marcas(
            session,
            [nome_marca for _, nome_marca in itens_unicos],
        )

        insert_catalogo = text(
            """
            INSERT INTO public.produtos_catalogo (
                nome_padrao,
                id_tipo_produto,
                id_marca
            )
            SELECT
                :nome_padrao,
                :id_tipo_produto,
                :id_marca
            WHERE NOT EXISTS (
                SELECT 1
                FROM public.produtos_catalogo
                WHERE id_tipo_produto = :id_tipo_produto
                  AND id_marca = :id_marca
                  AND lower(nome_padrao) = lower(:nome_padrao)
            )
            """
        )

        inseridos = 0
        for nome_padrao, nome_marca in itens_unicos:
            id_marca = marcas_por_nome.get(nome_marca)
            if id_marca is None:
                continue
            resultado = session.execute(
                insert_catalogo,
                {
                    "nome_padrao": nome_padrao,
                    "id_tipo_produto": id_tipo_produto,
                    "id_marca": id_marca,
                },
            )
            if resultado.rowcount and resultado.rowcount > 0:
                inseridos += int(resultado.rowcount)

        return inseridos

    def persistir_pesquisa_resumo_e_catalogo(
        self,
        *,
        id_site: int,
        id_tipo_produto: int,
        itens: list[dict[str, str | Decimal | datetime | int | None]],
        data_pesquisa: datetime,
        produtos_catalogo: list[dict[str, str]] | None = None,
    ) -> tuple[int, int]:
        with self._session_factory() as session:
            try:
                quantidade = self._executar_insert_lote(session, itens)
                self._upsert_resumo(
                    session,
                    id_site=id_site,
                    id_tipo_produto=id_tipo_produto,
                    quantidade=quantidade,
                    data_referencia=data_pesquisa,
                )
                if produtos_catalogo:
                    # Serializa o catalogo entre lojas concorrentes (sem UNIQUE, o NOT EXISTS nao e atomico).
                    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": CHAVE_CATALOGO})
                catalogo_inseridos = self._upsert_produtos_catalogo(
                    session,
                    id_tipo_produto=id_tipo_produto,
                    produtos_catalogo=produtos_catalogo or [],
                )
                session.commit()
                return quantidade, catalogo_inseridos
            except Exception:
                session.rollback()
                raise

    def persistir_pesquisa_e_resumo(
        self,
        *,
        id_site: int,
        id_tipo_produto: int,
        itens: list[dict[str, str | Decimal | datetime | int | None]],
        data_pesquisa: datetime,
    ) -> int:
        quantidade, _ = self.persistir_pesquisa_resumo_e_catalogo(
            id_site=id_site,
            id_tipo_produto=id_tipo_produto,
            itens=itens,
            data_pesquisa=data_pesquisa,
            produtos_catalogo=None,
        )
        return quantidade

    def registrar_execucao(
        self,
        *,
        id_site: int,
        id_tipo_produto: int,
        iniciado_em: datetime,
        finalizado_em: datetime,
        status: str,
        itens_coletados: int,
        mensagem_erro: str | None,
    ) -> None:
        query = text(
            """
            INSERT INTO public.execucao_scraper (
                id_site,
                id_tipo_produto,
                iniciado_em,
                finalizado_em,
                status,
                itens_coletados,
                mensagem_erro
            )
            VALUES (
                :id_site,
                :id_tipo_produto,
                :iniciado_em,
                :finalizado_em,
                :status,
                :itens_coletados,
                :mensagem_erro
            )
            """
        )
        with self._session_factory() as session:
            session.execute(
                query,
                {
                    "id_site": id_site,
                    "id_tipo_produto": id_tipo_produto,
                    "iniciado_em": iniciado_em,
                    "finalizado_em": finalizado_em,
                    "status": status,
                    "itens_coletados": itens_coletados,
                    "mensagem_erro": mensagem_erro,
                },
            )
            session.commit()







