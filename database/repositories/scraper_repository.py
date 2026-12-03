from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from database.connection import SessionLocal


@dataclass(frozen=True)
class SiteInfo:
    id_site: int
    nome_site: str
    ativo: bool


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
                data_pesquisa
            )
            VALUES (
                :id_site,
                :id_tipo_produto,
                :nome_produto,
                :marca,
                :preco,
                :data_pesquisa
            )
            """
        )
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

    def persistir_pesquisa_e_resumo(
        self,
        *,
        id_site: int,
        id_tipo_produto: int,
        itens: list[dict[str, str | Decimal | datetime | int | None]],
        data_pesquisa: datetime,
    ) -> int:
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
                session.commit()
                return quantidade
            except Exception:
                session.rollback()
                raise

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
