"""Garante Pichau, Kabum e Terabyte em public.sites (idempotente).

Uso:
  .\\.venv\\Scripts\\python.exe tools\\inserir_sites.py [--simular]
  (PROD: APP_ENV=prod ... --confirmar-banco NOME; veja docs/SCRAPERS_E_DASHBOARD.md)
"""

from __future__ import annotations

from sqlalchemy import text

from guarda_ambiente import exigir_alvo_preparacao, parser_preparacao

SITES = [
    ("Pichau", "https://www.pichau.com.br"),
    ("Kabum", "https://www.kabum.com.br"),
    ("Terabyte", "https://www.terabyteshop.com.br"),
]


def aplicar(session) -> list[str]:
    """Insere os sites ausentes (nao faz commit). Retorna mensagens por site."""
    mensagens = []
    for nome, link in SITES:
        existe = session.execute(
            text("SELECT 1 FROM public.sites WHERE lower(nome_site) = lower(:n)"),
            {"n": nome},
        ).first()
        if existe:
            mensagens.append(f"ja existe: {nome}")
            continue
        session.execute(
            text("INSERT INTO public.sites (nome_site, link, ativo) VALUES (:n, :l, TRUE)"),
            {"n": nome, "l": link},
        )
        mensagens.append(f"inserido: {nome}")
    return mensagens


def descrever() -> list[str]:
    return [f"INSERT em public.sites (se ausente): {nome} -> {link}" for nome, link in SITES]


def main(argv=None) -> int:
    args = parser_preparacao(__doc__.splitlines()[0]).parse_args(argv)
    banco, _ = exigir_alvo_preparacao(
        args.confirmar_banco, args.simular, args.permitir_fora_docker
    )
    if args.simular:
        print(f"SIMULACAO (banco={banco}): nada sera escrito")
        print("\n".join(descrever()))
        return 0
    from database.connection import SessionLocal

    with SessionLocal() as session:
        mensagens = aplicar(session)
        session.commit()
    print("\n".join(mensagens))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
