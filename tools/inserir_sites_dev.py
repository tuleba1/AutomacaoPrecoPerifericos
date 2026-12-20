"""Garante Pichau, Kabum e Terabyte em public.sites (DEV, idempotente)."""

from __future__ import annotations

from sqlalchemy import text

from _dev_guard import exigir_banco_dev

SITES = [
    ("Pichau", "https://www.pichau.com.br"),
    ("Kabum", "https://www.kabum.com.br"),
    ("Terabyte", "https://www.terabyteshop.com.br"),
]


def main() -> None:
    exigir_banco_dev()
    from database.connection import SessionLocal

    with SessionLocal() as session:
        for nome, link in SITES:
            existe = session.execute(
                text("SELECT 1 FROM public.sites WHERE lower(nome_site) = lower(:n)"),
                {"n": nome},
            ).first()
            if existe:
                print(f"ja existe: {nome}")
                continue
            session.execute(
                text("INSERT INTO public.sites (nome_site, link, ativo) VALUES (:n, :l, TRUE)"),
                {"n": nome, "l": link},
            )
            print(f"inserido: {nome}")
        session.commit()


if __name__ == "__main__":
    main()
