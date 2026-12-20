"""Executa Pichau, Kabum e Terabyte em todas as categorias de tipos_produto e grava no banco DEV.

Uso (da raiz do projeto):
  .\\.venv\\Scripts\\python.exe tools\\executar_todas_lojas.py --listar
  .\\.venv\\Scripts\\python.exe tools\\executar_todas_lojas.py --dry-run
  .\\.venv\\Scripts\\python.exe tools\\executar_todas_lojas.py --lojas kabum --categorias mouse hardware

- Sem --categorias usa os tipos ativos de public.tipos_produto, normalizados para o canonico
  (aliases como "fone" viram "headset"; "perifericos"/"periferico" nunca sao coletados).
- --categorias aceita canonicos, aliases ou grupos (perifericos | hardware | monitores | todas).
- Categoria sem caminho confirmado na loja fica "pulado" (nao e falha e nao grava em execucao_scraper).
- 3 falhas seguidas de bloqueio (403/429/503/Cloudflare) numa loja pulam o restante dela.
- Aborta se o banco nao for o DEV (pcprice_Dev). Uma loja que falhar nao derruba as outras.
- Salva o relatorio em tests/evidencias/ (JSON + TXT).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path

from _dev_guard import ROOT_DIR

from sqlalchemy import text  # noqa: E402

from app.scrapers.categorias import (  # noqa: E402
    CATEGORIAS_META,
    GRUPO_POR_CANONICO,
    GRUPOS,
    canonico,
    canonicos_do_grupo,
    grupo_de,
    normalizar_slug,
    suporta,
)

LOJAS = ("pichau", "kabum", "terabyte")
PASTA_EVIDENCIAS = ROOT_DIR / "tests" / "evidencias"
PAUSA_ENTRE_EXECUCOES = 3.0
LIMITE_BLOQUEIOS_SEGUIDOS = 3
RGX_BLOQUEIO = re.compile(r"http[= ](403|429|503)\b|\b(403|429|503)\s+(forbidden|service|too many)|cloudflare|bloqueio", re.IGNORECASE)
ENV_MAX_PAGINAS = {
    "pichau": "PICHAU_MAX_PAGINAS",
    "kabum": "KABUM_MAX_PAGINAS",
    "terabyte": "TERABYTE_MAX_PAGINAS",
}

logger = logging.getLogger("executar_todas_lojas")


def _linha_base(loja: str, categoria: str) -> dict:
    return {
        "loja": loja,
        "categoria": categoria,
        "coletados": 0,
        "validos": 0,
        "descartados": 0,
        "motivos_descarte": {},
        "gravados": 0,
        "status": "falha",
        "erro": None,
    }


def _bloqueio(erro: str | None) -> bool:
    return bool(RGX_BLOQUEIO.search(erro or ""))


def ordenar_canonicos(categorias) -> list[str]:
    """Deduplica preservando a ordem de entrada."""
    return list(dict.fromkeys(categorias))


def categorias_de_todos_os_grupos() -> list[str]:
    return [c for g in GRUPOS for c in canonicos_do_grupo(g)]


def resolver_categorias(termos: list[str]) -> list[str]:
    """Expande canonicos, aliases e grupos (ou 'todas') em canonicos. ValueError se invalido."""
    saida: list[str] = []
    for termo in termos:
        slug = normalizar_slug(termo)
        if slug in ("todas", "todos"):
            saida += categorias_de_todos_os_grupos()
        elif slug in GRUPOS:
            saida += canonicos_do_grupo(slug)
        elif slug in CATEGORIAS_META:
            raise ValueError(f"'{termo}' e um tipo generico (use um grupo ou um tipo especifico)")
        elif canonico(slug):
            saida.append(canonico(slug))
        else:
            raise ValueError(f"categoria desconhecida: '{termo}'")
    return ordenar_canonicos(saida)


def descobrir_categorias() -> list[str]:
    """Canonicos dos tipos ativos em public.tipos_produto (ordem por id, sem duplicar)."""
    from database.connection import SessionLocal

    consulta = text(
        "SELECT tipo_produto, categoria_template FROM public.tipos_produto WHERE ativo ORDER BY id_tipo_produto"
    )
    with SessionLocal() as session:
        linhas = session.execute(consulta).all()

    ativos = {normalizar_slug(r[0]) for r in linhas}
    encontrados: list[str] = []
    for tipo, categoria_template in linhas:
        slug = normalizar_slug(tipo)
        if slug in CATEGORIAS_META:
            continue
        alvo = canonico(slug)
        if alvo is None:
            logger.warning("tipo_produto '%s' sem categoria canonica; ignorado", tipo)
            continue
        grupo_banco = normalizar_slug(categoria_template)
        if grupo_banco and grupo_banco != GRUPO_POR_CANONICO[alvo]:
            logger.warning(
                "categoria_template do banco ('%s') diverge do codigo ('%s') para '%s'; usando o do codigo",
                categoria_template, GRUPO_POR_CANONICO[alvo], tipo,
            )
        encontrados.append(alvo)

    resultado = []
    for alvo in ordenar_canonicos(encontrados):
        if alvo not in ativos:
            logger.error("tipo canonico '%s' ausente/inativo em tipos_produto; ignorado", alvo)
            continue
        resultado.append(alvo)
    return resultado


def executar_uma(loja: str, categoria: str) -> dict:
    """Coleta uma categoria canonica numa loja. status: sucesso | falha | pulado."""
    from app.scrapers.base.execucao import ExecucaoPesquisa
    from app.scrapers.site_factory import SiteFactory

    linha = _linha_base(loja, categoria)
    inicio = time.time()
    try:
        canonico_ = canonico(categoria)
        grupo = grupo_de(categoria)
        if canonico_ is None or grupo is None:
            linha.update(status="pulado", erro=f"categoria '{categoria}' desconhecida")
        elif not suporta(loja, canonico_):
            linha.update(status="pulado", erro="sem caminho confirmado na loja")
        else:
            template = SiteFactory.criar_template_categoria(loja, grupo)
            if template is None:
                linha.update(status="pulado", erro=f"sem template '{grupo}' registrado para {loja}")
            else:
                resultado = ExecucaoPesquisa(loja).executar(template, canonico_)
                linha.update(
                    coletados=resultado.get("coletados", 0),
                    validos=resultado.get("validos", 0),
                    descartados=resultado.get("descartados", 0),
                    motivos_descarte=resultado.get("motivos_descarte", {}),
                    gravados=resultado.get("itens_coletados", 0),
                    status="sucesso" if resultado.get("status") == "OK" else "falha",
                    erro=resultado.get("erro"),
                )
    except Exception as erro:  # noqa: BLE001 - isolamento por loja
        linha["erro"] = f"{type(erro).__name__}: {erro}"
    linha["duracao_s"] = round(time.time() - inicio, 1)
    return linha


def executar_plano(
    lojas: list[str],
    categorias: list[str],
    pausa: float = PAUSA_ENTRE_EXECUCOES,
    executar=executar_uma,
) -> list[dict]:
    """Roda loja a loja; aplica o circuit breaker de bloqueios seguidos."""
    linhas: list[dict] = []
    for loja in lojas:
        bloqueios_seguidos = 0
        loja_bloqueada = False
        for categoria in categorias:
            if loja_bloqueada:
                linha = _linha_base(loja, categoria)
                linha.update(status="pulado", erro="pulado (loja bloqueada)", duracao_s=0.0)
                linhas.append(linha)
                continue
            logger.info("=== %s / %s ===", loja, categoria)
            linha = executar(loja, categoria)
            linhas.append(linha)
            if linha["status"] == "pulado":
                continue  # nada foi acessado: sem pausa
            if linha["status"] == "falha" and _bloqueio(linha.get("erro")):
                bloqueios_seguidos += 1
                if bloqueios_seguidos >= LIMITE_BLOQUEIOS_SEGUIDOS:
                    loja_bloqueada = True
                    logger.error("%s: %s bloqueios seguidos; pulando o restante da loja", loja, bloqueios_seguidos)
            else:
                bloqueios_seguidos = 0
            time.sleep(pausa)
    return linhas


def matriz_suporte(lojas=LOJAS, categorias: list[str] | None = None) -> str:
    """Tabela canonico x loja: caminho confirmado ou '-' (sem acessar nada)."""
    from importlib import import_module

    categorias = categorias or categorias_de_todos_os_grupos()
    cab = ("grupo", "canonico", *lojas)
    corpo = []
    for cat in categorias:
        celulas = []
        for loja in lojas:
            caminho = import_module(f"app.scrapers.{loja}.caminhos").caminho_categoria(cat)
            celulas.append(caminho or "-")
        corpo.append((GRUPO_POR_CANONICO[cat], cat, *celulas))
    larguras = [max(len(str(x)) for x in col) for col in zip(cab, *corpo)]
    def fmt(r):
        return " | ".join(str(c).ljust(w) for c, w in zip(r, larguras))
    return "\n".join([fmt(cab), "-+-".join("-" * w for w in larguras), *[fmt(r) for r in corpo]])


def plano_dry_run(lojas: list[str], categorias: list[str]) -> str:
    """Descreve o que seria executado (sem acessar sites nem gravar)."""
    linhas = []
    for loja in lojas:
        for cat in categorias:
            if suporta(loja, cat):
                linhas.append(f"  EXECUTARIA {loja:<9} {cat:<16} (grupo {GRUPO_POR_CANONICO[cat]})")
            else:
                linhas.append(f"  pulado     {loja:<9} {cat:<16} (sem caminho confirmado)")
    return "\n".join(linhas)


def amostras_por_loja(desde: datetime, limite: int = 5) -> dict[str, list[dict]]:
    consulta = text(
        """
        SELECT s.nome_site, pp.nome_produto, pp.preco, pp.preco_original, pp.disponivel,
               tp.tipo_produto, pp.url_produto
        FROM public.pesquisa_preco pp
        JOIN public.sites s ON s.id_site = pp.id_site
        JOIN public.tipos_produto tp ON tp.id_tipo_produto = pp.id_tipo_produto
        WHERE pp.data_pesquisa >= :desde AND s.nome_site = :loja
        ORDER BY pp.preco DESC
        LIMIT :limite
        """
    )
    from database.connection import SessionLocal

    saida: dict[str, list[dict]] = {}
    with SessionLocal() as session:
        for loja in LOJAS:
            linhas = session.execute(
                consulta, {"desde": desde, "loja": loja.capitalize(), "limite": limite}
            ).mappings().all()
            saida[loja] = [
                {
                    "categoria": r["tipo_produto"],
                    "nome": r["nome_produto"],
                    "preco": str(r["preco"]),
                    "preco_original": str(r["preco_original"]) if r["preco_original"] else None,
                    "disponivel": r["disponivel"],
                    "url": r["url_produto"],
                }
                for r in linhas
            ]
    return saida


def formatar_tabela(linhas: list[dict]) -> str:
    cab = ("loja", "categoria", "coletados", "validos", "descartados", "gravados", "status", "s")
    corpo = [
        (
            l["loja"], l["categoria"], str(l["coletados"]), str(l["validos"]),
            str(l["descartados"]), str(l["gravados"]), l["status"], str(l.get("duracao_s", "")),
        )
        for l in linhas
    ]
    larguras = [max(len(str(x)) for x in col) for col in zip(cab, *corpo)]
    def fmt(r):
        return " | ".join(str(c).ljust(w) for c, w in zip(r, larguras))
    partes = [fmt(cab), "-+-".join("-" * w for w in larguras), *[fmt(r) for r in corpo]]
    detalhes = []
    for l in linhas:
        if l["motivos_descarte"]:
            detalhes.append(f"  descartes {l['loja']}/{l['categoria']}: {l['motivos_descarte']}")
        if l["erro"]:
            detalhes.append(f"  {'pulado' if l['status'] == 'pulado' else 'erro'} {l['loja']}/{l['categoria']}: {l['erro']}")
    return "\n".join(partes + detalhes)


def _argumentos(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lojas", nargs="+", default=list(LOJAS), choices=LOJAS)
    parser.add_argument(
        "--categorias", nargs="+", default=None,
        help="canonicos, aliases ou grupos (perifericos|hardware|monitores|todas); padrao: tipos ativos do banco",
    )
    parser.add_argument("--listar", action="store_true", help="mostra a matriz canonico x loja e sai")
    parser.add_argument("--dry-run", action="store_true", help="mostra o plano sem acessar sites nem gravar")
    parser.add_argument("--max-paginas", type=int, default=None, help="limite de paginas por categoria")
    parser.add_argument("--pausa", type=float, default=PAUSA_ENTRE_EXECUCOES, help="segundos entre execucoes")
    args = parser.parse_args(argv)
    if args.max_paginas is not None and args.max_paginas < 1:
        parser.error("--max-paginas deve ser >= 1")
    if args.pausa < 0:
        parser.error("--pausa deve ser >= 0")
    if args.categorias is not None:
        try:
            args.categorias = resolver_categorias(args.categorias)
        except ValueError as erro:
            parser.error(str(erro))
    return args


def main(argv=None) -> int:
    args = _argumentos(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    if args.listar:
        print(matriz_suporte(tuple(args.lojas), args.categorias))
        return 0

    from _dev_guard import exigir_banco_dev

    banco = exigir_banco_dev()
    categorias = args.categorias if args.categorias is not None else descobrir_categorias()
    if not categorias:
        print("Nenhuma categoria para executar.")
        return 1

    if args.dry_run:
        print(f"DRY-RUN (banco={banco}): nada sera acessado nem gravado\n")
        print(plano_dry_run(args.lojas, categorias))
        return 0

    if args.max_paginas is not None:
        for loja in args.lojas:
            os.environ[ENV_MAX_PAGINAS[loja]] = str(args.max_paginas)

    inicio = datetime.now()
    linhas = executar_plano(args.lojas, categorias, args.pausa)

    tabela = formatar_tabela(linhas)
    amostras = amostras_por_loja(inicio)
    print("\n" + tabela)

    carimbo = inicio.strftime("%Y%m%d_%H%M%S")
    PASTA_EVIDENCIAS.mkdir(parents=True, exist_ok=True)
    relatorio = {"banco": banco, "inicio": inicio.isoformat(), "execucoes": linhas, "amostras": amostras}
    (PASTA_EVIDENCIAS / f"execucao_lojas_{carimbo}.json").write_text(
        json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    txt = [f"Execucao {inicio:%Y-%m-%d %H:%M:%S} | banco={banco}", "", tabela, "", "Amostras (5 mais caros por loja):"]
    for loja, itens in amostras.items():
        txt.append(f"\n[{loja}]")
        txt += [f"  {i['categoria']:<16} R$ {i['preco']:>9}  {i['nome'][:80]}" for i in itens]
    (PASTA_EVIDENCIAS / f"execucao_lojas_{carimbo}.txt").write_text("\n".join(txt), encoding="utf-8")
    print(f"\nRelatorio salvo em tests/evidencias/execucao_lojas_{carimbo}.(json|txt)")
    return 0 if all(l["status"] in ("sucesso", "pulado") for l in linhas) else 1


if __name__ == "__main__":
    raise SystemExit(main())
