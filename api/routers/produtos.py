from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api import schemas
from api.deps import SEM_NUL, get_session
from api.services import consultas

GRUPO_PATTERN = r"^(perifericos|hardware|monitores|notebooks)$"

router = APIRouter(prefix="/api", tags=["produtos"])


@router.get("/produtos", response_model=schemas.PaginaProdutos)
def listar_produtos(
    q: str | None = Query(None, max_length=100, pattern=SEM_NUL, description="Busca por nome/marca (todos os termos)"),
    loja: str | None = Query(None, max_length=50, pattern=SEM_NUL),
    categoria: str | None = Query(None, max_length=50, pattern=SEM_NUL),
    grupo: str | None = Query(None, max_length=20, pattern=GRUPO_PATTERN, description="perifericos | hardware | monitores | notebooks"),
    ordem: Literal["menor_preco", "maior_preco", "nome", "economia", "lojas"] = "menor_preco",
    incluir_antigos: bool = Query(False, description="Inclui precos fora da validade (PRECO_VALIDADE_DIAS)"),
    incluir_fora_do_tipo: bool = Query(False, description="Inclui itens cujo nome nao combina com a categoria (acessorios, TVs, combos)"),
    page: int = Query(1, ge=1),
    por_pagina: int = Query(25, ge=1, le=100),
    session: Session = Depends(get_session),
):
    return consultas.listar_produtos(
        session, q=q, loja=loja, categoria=categoria, grupo=grupo, ordem=ordem, incluir_antigos=incluir_antigos, incluir_fora_do_tipo=incluir_fora_do_tipo, pagina=page, por_pagina=por_pagina
    )


@router.get("/menores-precos", response_model=list[schemas.RankingCategoria])
def menores_precos(
    categoria: str | None = Query(None, max_length=50, pattern=SEM_NUL),
    grupo: str | None = Query(None, max_length=20, pattern=GRUPO_PATTERN, description="perifericos | hardware | monitores | notebooks"),
    limite: int = Query(5, ge=1, le=50),
    session: Session = Depends(get_session),
):
    return consultas.menores_precos(session, categoria=categoria, grupo=grupo, limite=limite)


@router.get("/maiores-precos", response_model=list[schemas.RankingCategoria])
def maiores_precos(
    categoria: str | None = Query(None, max_length=50, pattern=SEM_NUL),
    grupo: str | None = Query(None, max_length=20, pattern=GRUPO_PATTERN, description="perifericos | hardware | monitores | notebooks"),
    limite: int = Query(5, ge=1, le=50),
    session: Session = Depends(get_session),
):
    return consultas.maiores_precos(session, categoria=categoria, grupo=grupo, limite=limite)
