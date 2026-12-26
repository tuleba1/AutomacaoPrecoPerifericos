"""Migração DEV: adiciona categoria_template em tipos_produto e normaliza plurais.

Uso:
  .\\.venv\\Scripts\\python.exe tools\\migrar_tipos_produto_categoria.py [--simular]
  (PROD: APP_ENV=prod ... --confirmar-banco NOME)

O que faz:
  - Garante a coluna public.tipos_produto.categoria_template.
  - Preenche categoria_template para tipos já existentes.
  - Desativa (ativo=false) os tipos em plural: 'fontes' e 'placas-mae'.

Segurança:
  - ABORTA se o banco configurado não for o DEV (pcprice_Dev), salvo PROD confirmado.
  - Não remove tabelas nem altera schema fora de tipos_produto.
"""

from __future__ import annotations

from sqlalchemy import text

from guarda_ambiente import exigir_alvo_preparacao, parser_preparacao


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

    notebooks = [
        "notebook",
        "notebooks",
        "laptop",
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
        ("notebooks", notebooks),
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


def aplicar(session) -> dict[str, int]:
    """Aplica a migracao (nao faz commit). Retorna contagens."""
    ativos_antes = _contar_ativos(session)
    _garantir_coluna_categoria(session)
    atualizados = _atualizar_categorias(session)
    desativados = _desativar_plurais(session)
    return {
        "ativos_antes": ativos_antes,
        "ativos_depois": _contar_ativos(session),
        "atualizados": atualizados,
        "desativados": desativados,
    }


def main(argv=None) -> int:
    args = parser_preparacao(__doc__.splitlines()[0]).parse_args(argv)
    banco, _ = exigir_alvo_preparacao(
        args.confirmar_banco, args.simular, args.permitir_fora_docker
    )
    if args.simular:
        print(f"SIMULACAO (banco={banco}): nada sera escrito")
        print("ALTER TABLE public.tipos_produto ADD COLUMN IF NOT EXISTS categoria_template VARCHAR(30);")
        print("UPDATE tipos_produto SET categoria_template (perifericos | hardware | monitores | notebooks) por tipo;")
        print("UPDATE tipos_produto SET ativo = FALSE para 'fontes' e 'placas-mae';")
        return 0
    from database.connection import SessionLocal

    with SessionLocal() as session:
        r = aplicar(session)
        session.commit()
    print(f"OK: migração aplicada ({banco})")
    print(f"Ativos antes: {r['ativos_antes']}")
    print(f"Ativos depois: {r['ativos_depois']}")
    print(f"Linhas com categoria_template atualizadas: {r['atualizados']}")
    print(f"Tipos desativados (plurais): {r['desativados']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
