from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api import schemas
from api.deps import get_session
from api.services import consultas

router = APIRouter(prefix="/api", tags=["painel"])


@router.get("/kpis", response_model=schemas.KPIs)
def kpis(session: Session = Depends(get_session)):
    return consultas.kpis(session)


@router.get("/lojas", response_model=list[schemas.Loja])
def lojas(session: Session = Depends(get_session)):
    return consultas.lojas(session)


@router.get("/categorias", response_model=list[schemas.Categoria])
def categorias(session: Session = Depends(get_session)):
    return consultas.categorias(session)


@router.get("/execucoes", response_model=list[schemas.Execucao])
def execucoes(limite: int = Query(20, ge=1, le=100), session: Session = Depends(get_session)):
    return consultas.execucoes(session, limite)
