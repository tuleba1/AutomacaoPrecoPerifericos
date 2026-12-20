"""Insere tipos_produto faltantes no banco DEV (idempotente).

Uso:
  .\\.venv\\Scripts\\python.exe tools\\inserir_tipos_produto_dev.py

Segurança:
  - O script aborta se o banco configurado NÃO parecer ser o DEV (pcprice_Dev).
  - Não remove nem altera registros existentes; apenas insere os ausentes.

Observação:
  - Mantém apenas formas no singular para: 'fonte' e 'placa-mae'.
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


def _tipos_para_inserir() -> list[tuple[str, str]]:
    return [
        # Periféricos
        ("mouse", "perifericos"),
        ("mouses", "perifericos"),
        ("mousepad", "perifericos"),
        ("mousepads", "perifericos"),
        ("teclado", "perifericos"),
        ("fone", "perifericos"),
        ("fones", "perifericos"),
        ("fone-de-ouvido", "perifericos"),
        ("headset", "perifericos"),
        ("headsets", "perifericos"),
        ("microfone", "perifericos"),
        ("microfones", "perifericos"),
        ("webcam", "perifericos"),
        ("webcams", "perifericos"),
        ("caixa", "perifericos"),
        ("som", "perifericos"),
        ("caixa-de-som", "perifericos"),
        ("caixa de som", "perifericos"),
        ("acessorio", "perifericos"),
        ("acessorios", "perifericos"),
        ("acessórios", "perifericos"),
        ("periferico", "perifericos"),
        ("perifericos", "perifericos"),
        # Monitores (template ainda não existe no projeto hoje)
        ("monitores-gamer", "monitores"),
        # Hardware
        ("processador", "hardware"),
        ("processadores", "hardware"),
        ("cpu", "hardware"),
        ("placa-mae", "hardware"),
        ("memoria", "hardware"),
        ("memorias", "hardware"),
        ("ram", "hardware"),
        ("placa-de-video", "hardware"),
        ("placas-de-video", "hardware"),
        ("gpu", "hardware"),
        ("hd", "hardware"),
        ("hdd", "hardware"),
        ("ssd", "hardware"),
        ("fonte", "hardware"),
        ("psu", "hardware"),
        ("gabinete", "hardware"),
        ("gabinetes", "hardware"),
        ("case", "hardware"),
    ]


def inserir_tipos_produto_dev() -> tuple[int, int]:
    _validar_banco_dev()

    pares = [(t.strip(), c.strip().lower()) for t, c in _tipos_para_inserir() if (t or "").strip()]

    # de-dup preservando ordem (case-insensitive por tipo)
    vistos: set[str] = set()
    pares_unicos: list[tuple[str, str]] = []
    for tipo, categoria in pares:
        key = tipo.casefold()
        if key in vistos:
            continue
        vistos.add(key)
        pares_unicos.append((tipo, categoria))

    insert = text(
        """
        INSERT INTO public.tipos_produto (tipo_produto, ativo, categoria_template)
        SELECT :tipo_produto, TRUE, :categoria_template
        WHERE NOT EXISTS (
            SELECT 1
            FROM public.tipos_produto
            WHERE lower(tipo_produto) = lower(:tipo_produto)
        )
        """
    )

    count_active = text(
        """
        SELECT COUNT(*)
        FROM public.tipos_produto
        WHERE ativo = TRUE
        """
    )

    with SessionLocal() as session:
        total_antes = int(session.execute(count_active).scalar() or 0)

        for tipo, categoria in pares_unicos:
            session.execute(
                insert,
                {
                    "tipo_produto": tipo,
                    "categoria_template": categoria,
                },
            )

        session.commit()
        total_depois = int(session.execute(count_active).scalar() or 0)

    return total_antes, total_depois


def main() -> int:
    total_antes, total_depois = inserir_tipos_produto_dev()
    print("OK: tipos_produto atualizados (DEV)")
    print(f"Ativos antes: {total_antes}")
    print(f"Ativos depois: {total_depois}")
    print(f"Inseridos nesta execução: {total_depois - total_antes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
