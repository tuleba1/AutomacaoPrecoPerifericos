from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from api import schemas
from api.deps import SEM_NUL, get_session
from api.services import consultas

router = APIRouter(prefix="/api", tags=["historico"])


@router.get("/produtos/historico", response_model=schemas.Historico)
def historico(
    id: str | None = Query(None, min_length=6, max_length=40, pattern=SEM_NUL, description="id do produto agrupado"),
    nome: str | None = Query(None, max_length=255, pattern=SEM_NUL, description="nome exato do produto"),
    session: Session = Depends(get_session),
):
    if not id and not nome:
        raise HTTPException(status_code=422, detail="Informe 'id' ou 'nome'")
    resultado = (
        consultas.historico_por_id(session, id) if id else consultas.historico_por_nome(session, nome or "")
    )
    if resultado is None:
        raise HTTPException(status_code=404, detail="Produto nao encontrado")
    return resultado
