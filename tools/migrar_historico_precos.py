"""Migracao idempotente (DEV) para o historico de precos.

Uso:
  .\\.venv\\Scripts\\python.exe tools\\migrar_historico_precos.py

- Adiciona colunas url_produto, disponivel, preco_original em pesquisa_preco.
- Cria indice (id_site, nome_produto, data_pesquisa).
- Cria/atualiza as views v_preco_atual e v_historico_diario.
Aborta se o banco nao for o DEV (PROD: --confirmar-banco NOME; --simular so mostra o SQL).
"""

from __future__ import annotations

from sqlalchemy import text

from guarda_ambiente import exigir_alvo_preparacao, parser_preparacao

COMANDOS = [
    "ALTER TABLE public.pesquisa_preco ADD COLUMN IF NOT EXISTS url_produto text",
    "ALTER TABLE public.pesquisa_preco ADD COLUMN IF NOT EXISTS disponivel boolean",
    "ALTER TABLE public.pesquisa_preco ADD COLUMN IF NOT EXISTS preco_original numeric(12,2)",
    """CREATE INDEX IF NOT EXISTS idx_pesquisa_preco_site_nome_data
       ON public.pesquisa_preco (id_site, nome_produto, data_pesquisa)""",
    """CREATE OR REPLACE VIEW public.v_preco_atual AS
       SELECT DISTINCT ON (pp.id_site, pp.nome_produto)
              pp.id_site,
              s.nome_site,
              pp.id_tipo_produto,
              tp.tipo_produto,
              tp.categoria_template,
              pp.nome_produto,
              pp.marca,
              pp.preco,
              pp.preco_original,
              pp.disponivel,
              pp.url_produto,
              pp.data_pesquisa
       FROM public.pesquisa_preco pp
       JOIN public.sites s ON s.id_site = pp.id_site
       JOIN public.tipos_produto tp ON tp.id_tipo_produto = pp.id_tipo_produto
       ORDER BY pp.id_site, pp.nome_produto, pp.data_pesquisa DESC, pp.id DESC""",
    """CREATE OR REPLACE VIEW public.v_historico_diario AS
       SELECT pp.id_site,
              s.nome_site,
              pp.nome_produto,
              (pp.data_pesquisa)::date AS dia,
              MIN(pp.preco) AS menor_preco,
              COUNT(*) AS coletas
       FROM public.pesquisa_preco pp
       JOIN public.sites s ON s.id_site = pp.id_site
       GROUP BY pp.id_site, s.nome_site, pp.nome_produto, (pp.data_pesquisa)::date""",
]


def aplicar(session) -> tuple[int, int]:
    """Executa COMANDOS (nao faz commit). Retorna (linhas em v_preco_atual, linhas em v_historico_diario)."""
    for comando in COMANDOS:
        session.execute(text(comando))
    total = session.execute(text("SELECT count(*) FROM public.v_preco_atual")).scalar()
    dias = session.execute(text("SELECT count(*) FROM public.v_historico_diario")).scalar()
    return total, dias


def main(argv=None) -> int:
    args = parser_preparacao(__doc__.splitlines()[0]).parse_args(argv)
    banco, _ = exigir_alvo_preparacao(
        args.confirmar_banco, args.simular, args.permitir_fora_docker
    )
    if args.simular:
        print(f"SIMULACAO (banco={banco}): nada sera escrito")
        for comando in COMANDOS:
            print(" ".join(comando.split()) + ";")
        return 0
    from database.connection import SessionLocal

    with SessionLocal() as session:
        total, dias = aplicar(session)
        session.commit()
    print(f"OK ({banco}): v_preco_atual={total} linhas | v_historico_diario={dias} linhas")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
