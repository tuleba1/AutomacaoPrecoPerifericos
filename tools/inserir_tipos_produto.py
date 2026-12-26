"""Insere tipos_produto faltantes no banco DEV (idempotente).

Uso:
  .\\.venv\\Scripts\\python.exe tools\\inserir_tipos_produto.py [--simular]
  (PROD: APP_ENV=prod ... --confirmar-banco NOME)

Segurança:
  - O script aborta se o banco configurado não for o DEV (pcprice_Dev), salvo PROD confirmado.
  - Não remove nem altera registros existentes; apenas insere os ausentes.

Observação:
  - Mantém apenas formas no singular para: 'fonte' e 'placa-mae'.
"""

from __future__ import annotations

from sqlalchemy import text

from guarda_ambiente import exigir_alvo_preparacao, parser_preparacao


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
        # Monitores
        ("monitores-gamer", "monitores"),
        # Notebooks
        ("notebook", "notebooks"),
        ("notebooks", "notebooks"),
        ("laptop", "notebooks"),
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


def _pares_unicos() -> list[tuple[str, str]]:
    pares = [(t.strip(), c.strip().lower()) for t, c in _tipos_para_inserir() if (t or "").strip()]
    # de-dup preservando ordem (case-insensitive por tipo)
    vistos: set[str] = set()
    saida: list[tuple[str, str]] = []
    for tipo, categoria in pares:
        key = tipo.casefold()
        if key in vistos:
            continue
        vistos.add(key)
        saida.append((tipo, categoria))
    return saida


def aplicar(session) -> tuple[int, int]:
    """Insere os tipos ausentes (nao faz commit). Retorna (ativos antes, ativos depois)."""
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
    count_active = text("SELECT COUNT(*) FROM public.tipos_produto WHERE ativo = TRUE")

    total_antes = int(session.execute(count_active).scalar() or 0)
    for tipo, categoria in _pares_unicos():
        session.execute(insert, {"tipo_produto": tipo, "categoria_template": categoria})
    total_depois = int(session.execute(count_active).scalar() or 0)
    return total_antes, total_depois


def main(argv=None) -> int:
    args = parser_preparacao(__doc__.splitlines()[0]).parse_args(argv)
    banco, _ = exigir_alvo_preparacao(
        args.confirmar_banco, args.simular, args.permitir_fora_docker
    )
    if args.simular:
        print(f"SIMULACAO (banco={banco}): nada sera escrito")
        for tipo, categoria in _pares_unicos():
            print(f"INSERT tipos_produto (se ausente): {tipo} [{categoria}]")
        return 0
    from database.connection import SessionLocal

    with SessionLocal() as session:
        total_antes, total_depois = aplicar(session)
        session.commit()
    print(f"OK: tipos_produto atualizados ({banco})")
    print(f"Ativos antes: {total_antes}")
    print(f"Ativos depois: {total_depois}")
    print(f"Inseridos nesta execução: {total_depois - total_antes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
