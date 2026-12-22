"""Prepara um banco vazio (ou parcial) para o projeto, de forma idempotente e numa unica transacao.

Etapas:
  1. database/schema/baseline.sql      tabelas base, indices e tipo enum (CREATE ... IF NOT EXISTS)
  2. migrar_historico_precos       colunas de historico e views v_preco_atual / v_historico_diario
  3. inserir_sites                 Pichau, Kabum e Terabyte
  4. migrar_tipos_produto_categoria + inserir_tipos_produto   tipos de produto e categorias
  5. verificacao final (views, sites, tipos canonicos ativos)

Uso (da raiz do projeto):
  DEV : .\\.venv\\Scripts\\python.exe tools\\preparar_banco.py --simular
        .\\.venv\\Scripts\\python.exe tools\\preparar_banco.py
  PROD: (dentro do container, APP_ENV=prod) python tools/preparar_banco.py --simular
        python tools/preparar_banco.py --confirmar-banco NOME_EXATO_DO_BANCO
Faca backup (pg_dump) do banco de PROD antes de aplicar.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import text

import inserir_sites
import inserir_tipos_produto
import migrar_historico_precos
import migrar_tipos_produto_categoria
from guarda_ambiente import ROOT_DIR, exigir_alvo_preparacao, parser_preparacao

BASELINE_SQL = ROOT_DIR / "database" / "schema" / "baseline.sql"
VIEWS = ("v_preco_atual", "v_historico_diario")
TABELAS_BASE = (
    "sites", "tipos_produto", "marcas", "produtos_catalogo",
    "pesquisa_preco", "resumo_pesquisa", "execucao_scraper",
)


class VerificacaoFalhou(RuntimeError):
    """O banco nao ficou no estado esperado; a transacao deve ser revertida."""


def _ler_baseline(caminho: Path = BASELINE_SQL) -> str:
    return caminho.read_text(encoding="utf-8")


def _aplicar_baseline(session, caminho: Path = BASELINE_SQL) -> str:
    # exec_driver_sql: o arquivo tem varios comandos (inclusive DO $$) e nao usa parametros
    session.connection().exec_driver_sql(_ler_baseline(caminho))
    return f"baseline aplicado ({len(TABELAS_BASE)} tabelas base, indices e tipo status_execucao)"


def verificar(session) -> list[str]:
    """Confere views, sites e tipos canonicos. Levanta VerificacaoFalhou em problema grave."""
    from app.scrapers.categorias import GRUPO_POR_CANONICO, canonico, normalizar_slug

    mensagens: list[str] = []
    faltando = [
        t for t in (*TABELAS_BASE, *VIEWS)
        if session.execute(text("SELECT to_regclass(:n)"), {"n": f"public.{t}"}).scalar() is None
    ]
    if faltando:
        raise VerificacaoFalhou(f"relacoes ausentes: {', '.join(faltando)}")
    mensagens.append(f"verificado: {len(TABELAS_BASE)} tabelas e {len(VIEWS)} views existem")

    nomes = {r[0].lower() for r in session.execute(text("SELECT nome_site FROM public.sites WHERE ativo"))}
    esperados = {nome.lower() for nome, _ in inserir_sites.SITES}
    if not esperados <= nomes:
        raise VerificacaoFalhou(f"sites ativos ausentes: {sorted(esperados - nomes)}")
    mensagens.append(f"verificado: sites ativos {sorted(esperados)}")

    ativos = {
        canonico(normalizar_slug(r[0]))
        for r in session.execute(text("SELECT tipo_produto FROM public.tipos_produto WHERE ativo"))
    }
    sem_tipo = sorted(set(GRUPO_POR_CANONICO) - ativos)
    if sem_tipo:
        mensagens.append(f"AVISO: categorias canonicas sem tipo ativo (nao serao coletadas): {', '.join(sem_tipo)}")
    mensagens.append(f"verificado: {len(set(GRUPO_POR_CANONICO) & ativos)}/{len(GRUPO_POR_CANONICO)} categorias canonicas ativas")
    return mensagens


def preparar(session, simular: bool) -> list[str]:
    """Aplica (ou descreve, se simular) todas as etapas. Nao faz commit; session e ignorada em simular."""
    if simular:
        linhas = [f"[1] executaria {BASELINE_SQL.relative_to(ROOT_DIR)} ({len(_ler_baseline().splitlines())} linhas)"]
        linhas.append("[2] migracao de historico de precos:")
        linhas += [f"      {' '.join(c.split())};" for c in migrar_historico_precos.COMANDOS]
        linhas.append("[3] sites:")
        linhas += [f"      {l}" for l in inserir_sites.descrever()]
        linhas.append("[4] tipos de produto: ADD COLUMN categoria_template, UPDATE categorias, desativar plurais, e inserir:")
        linhas += [f"      {t} [{c}]" for t, c in inserir_tipos_produto._pares_unicos()]
        linhas.append("[5] verificacao final: tabelas, views, sites e categorias canonicas")
        return linhas

    mensagens = [_aplicar_baseline(session)]
    total, dias = migrar_historico_precos.aplicar(session)
    mensagens.append(f"historico/views: v_preco_atual={total} linhas, v_historico_diario={dias} linhas")
    mensagens += inserir_sites.aplicar(session)
    r = migrar_tipos_produto_categoria.aplicar(session)
    mensagens.append(f"categorias: {r['atualizados']} atualizadas, {r['desativados']} desativadas")
    antes, depois = inserir_tipos_produto.aplicar(session)
    mensagens.append(f"tipos_produto: ativos {antes} -> {depois}")
    mensagens += verificar(session)
    return mensagens


def main(argv=None) -> int:
    args = parser_preparacao(__doc__.splitlines()[0]).parse_args(argv)
    banco, eh_prod = exigir_alvo_preparacao(
        args.confirmar_banco, args.simular, args.permitir_fora_docker
    )
    destino = "PROD" if eh_prod else "DEV"
    if args.simular:
        print(f"SIMULACAO ({destino}, banco={banco}): nenhuma sessao de escrita sera aberta\n")
        print("\n".join(preparar(None, True)))
        return 0

    from database.connection import SessionLocal

    print(f"Preparando banco {banco} ({destino})...")
    with SessionLocal() as session:
        try:
            mensagens = preparar(session, False)
            session.commit()
        except Exception:
            session.rollback()
            raise
    print("\n".join(mensagens))
    print("OK: banco preparado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
