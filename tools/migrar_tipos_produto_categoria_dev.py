"""Migração DEV: adiciona categoria_template em tipos_produto e normaliza plurais.

Uso:
  .\\.venv\\Scripts\\python.exe tools\\migrar_tipos_produto_categoria_dev.py

O que faz:
  - Garante a coluna public.tipos_produto.categoria_template.
  - Preenche categoria_template para tipos já existentes.
  - Desativa (ativo=false) os tipos em plural: 'fontes' e 'placas-mae'.

Segurança:
  - ABORTA se o banco configurado NÃO parecer ser o DEV (pcprice_Dev).
  - Não remove tabelas nem altera schema fora de tipos_produto.
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import text

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from database.connection import DATABASE_URL, SessionLocal


def _validar_banco_dev() -> None:
    url = (DATABASE_URL or "").lower()
    if "pcprice_dev" not in url and "pcprice_dev" not in url.replace("_", ""):
        raise SystemExit(
            "ABORTADO: DATABASE_URL não parece apontar para o banco DEV (pcprice_Dev).\n"
            f"DATABASE_URL={DATABASE_URL!r}"
        )


def _garantir_coluna_categoria(session) -> None:
    query = text(
        """
        ALTER TABLE public.tipos_produto
        ADD COLUMN IF NOT EXISTS categoria_template VARCHAR(30)
        """
    )
    session.execute(query)


def _atualizar_categorias(session) -> int:
    perifericos = [
        "mouse",
        "mouses",
        "mousepad",
        "mousepads",
        "teclado",
        "fone",
        "fones",
        "fone-de-ouvido",
        "headset",
        "headsets",
        "microfone",
        "microfones",
        "webcam",
        "webcams",
        "caixa",
        "som",
        "caixa-de-som",
        "caixa de som",
        "acessorio",
        "acessorios",
        "acessórios",
        "periferico",
        "perifericos",
    ]

    hardware = [
        "processador",
        "processadores",
        "cpu",
        "placa-mae",
        "memoria",
        "memorias",
        "ram",
        "placa-de-video",
        "placas-de-video",
        "gpu",
        "hd",
        "hdd",
        "ssd",
        "fonte",
        "psu",
        "gabinete",
        "gabinetes",
        "case",
    ]

    monitores = [
        "monitores-gamer",
    ]

    update = text(
        """
        UPDATE public.tipos_produto
        SET categoria_template = :categoria
        WHERE lower(tipo_produto) = ANY(:tipos)
        """
    )

    atualizados = 0
    for categoria, tipos in (
        ("perifericos", perifericos),
        ("hardware", hardware),
        ("monitores", monitores),
    ):
        res = session.execute(
            update,
            {
                "categoria": categoria,
                "tipos": [t.casefold() for t in tipos],
            },
        )
        if res.rowcount:
            atualizados += int(res.rowcount)

    return atualizados


def _desativar_plurais(session) -> int:
    # Requisito: tirar os plurais de 'fontes' e 'placas-mae'
    query = text(
        """
        UPDATE public.tipos_produto
        SET ativo = FALSE
        WHERE lower(tipo_produto) IN ('fontes', 'placas-mae')
        """
    )
    res = session.execute(query)
    return int(res.rowcount or 0)


def _contar_ativos(session) -> int:
    q = text("SELECT COUNT(*) FROM public.tipos_produto WHERE ativo = TRUE")
    return int(session.execute(q).scalar() or 0)


def main() -> int:
    _validar_banco_dev()

    with SessionLocal() as session:
        ativos_antes = _contar_ativos(session)

        _garantir_coluna_categoria(session)
        atualizados = _atualizar_categorias(session)
        desativados = _desativar_plurais(session)

        session.commit()

        ativos_depois = _contar_ativos(session)

    print("OK: migração aplicada (DEV)")
    print(f"Ativos antes: {ativos_antes}")
    print(f"Ativos depois: {ativos_depois}")
    print(f"Linhas com categoria_template atualizadas: {atualizados}")
    print(f"Tipos desativados (plurais): {desativados}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
