"""Consultas e agrupamento de precos (somente leitura, SQL parametrizado)."""

from __future__ import annotations

import hashlib
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.scrapers.relevancia import (  # noqa: F401 - reexportados (testes importam daqui)
    CATEGORIAS_COM_FILTRO_LISTAGEM,
    RELEVANCIA_NOME,
    nome_pertence_a_categoria,
    normalizar_nome as normalizar,
)
from app.scrapers.categorias import (
    aliases_de,
    canonico,
    canonicos_do_grupo,
    grupo_de,
)

DIAS_VALIDADE = int(os.getenv("PRECO_VALIDADE_DIAS", "7"))

# Formas legadas gravadas em tipos_produto que a normalizacao por slug nao cobre
# (espaco/acento); servem so para casar dados antigos no filtro SQL.
TIPOS_LEGADOS = {
    "caixa-de-som": ["caixa de som"],
    "acessorios": ["acessórios"],
}

_CACHE: dict[str, tuple[float, list[dict]]] = {}
_CACHE_TTL = 20.0


def categoria_canonica(tipo: str) -> str:
    """Tipo canonico (mouses -> mouse, fone -> headset); desconhecido volta em minusculas."""
    t = (tipo or "").strip().lower()
    return canonico(t) or t


def tipos_da_categoria(categoria: str) -> list[str]:
    """Todos os valores de tipos_produto (minusculos) que representam a categoria."""
    bruto = (categoria or "").strip().lower()
    alvo = canonico(bruto)
    if alvo is None:
        return [bruto]
    tipos = {alvo, bruto, *aliases_de(alvo), *TIPOS_LEGADOS.get(alvo, [])}
    return sorted(tipos)


def tipos_do_grupo(grupo: str) -> list[str]:
    tipos: set[str] = set()
    for c in canonicos_do_grupo(grupo):
        tipos.update(tipos_da_categoria(c))
    return sorted(tipos)


def chave_produto(marca: str | None, nome: str) -> str:
    return f"{normalizar(marca or '')}|{normalizar(nome)}"


def id_produto(chave: str) -> str:
    return hashlib.sha1(chave.encode("utf-8")).hexdigest()[:12]


def _like(termo: str) -> str:
    escapado = termo.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return f"%{escapado}%"


def _limite_validade() -> datetime:
    return datetime.now() - timedelta(days=DIAS_VALIDADE)


def _desatualizado(data: datetime, agora: datetime) -> bool:
    return data < agora - timedelta(days=DIAS_VALIDADE)


def buscar_precos_atuais(
    session: Session,
    *,
    q: str | None = None,
    loja: str | None = None,
    categoria: str | None = None,
    grupo: str | None = None,
    desde: datetime | None = None,
) -> list[dict]:
    where = ["1=1"]
    params: dict[str, object] = {}
    for i, termo in enumerate((q or "").split()[:8]):
        where.append(f"(nome_produto ILIKE :q{i} ESCAPE '\\' OR marca ILIKE :q{i} ESCAPE '\\')")
        params[f"q{i}"] = _like(termo)
    if loja:
        where.append("lower(nome_site) = lower(:loja)")
        params["loja"] = loja
    if categoria:
        where.append("lower(tipo_produto) = ANY(:tipos)")
        params["tipos"] = tipos_da_categoria(categoria)
    if desde is not None:  # so precos dentro da validade (filtro no SQL)
        where.append("data_pesquisa >= :desde")
        params["desde"] = desde
    if grupo:
        where.append("lower(tipo_produto) = ANY(:tipos_grupo)")
        params["tipos_grupo"] = tipos_do_grupo(grupo)

    consulta = text(
        f"""
        SELECT id_site, nome_site, tipo_produto, nome_produto, marca, preco,
               preco_original, disponivel, url_produto, data_pesquisa
        FROM public.v_preco_atual
        WHERE {' AND '.join(where)}
        """  # noqa: S608 - so fragmentos fixos; valores sempre via bind params
    )
    return [dict(r) for r in session.execute(consulta, params).mappings().all()]


def agrupar(linhas: list[dict], agora: datetime | None = None) -> list[dict]:
    """Agrupa ofertas de lojas diferentes pelo nome normalizado + marca (v1)."""
    agora = agora or datetime.now()
    grupos: dict[str, dict] = {}

    for r in linhas:
        chave = chave_produto(r["marca"], r["nome_produto"])
        grupo = grupos.setdefault(
            chave,
            {"chave": chave, "marca": r["marca"], "categoria": categoria_canonica(r["tipo_produto"]), "ofertas": {}},
        )
        preco = float(r["preco"])
        original = float(r["preco_original"]) if r["preco_original"] else None
        oferta = {
            "loja": r["nome_site"],
            "id_site": r["id_site"],
            "nome_produto": r["nome_produto"],
            "preco": preco,
            "preco_original": original,
            "desconto_pct": round((1 - preco / original) * 100, 1) if original and original > preco else None,
            "disponivel": r["disponivel"],
            "url": r["url_produto"],
            "data_pesquisa": r["data_pesquisa"],
            "desatualizado": _desatualizado(r["data_pesquisa"], agora),
            "menor_preco": False,
        }
        existente = grupo["ofertas"].get(r["id_site"])
        if existente is None or preco < existente["preco"]:
            grupo["ofertas"][r["id_site"]] = oferta

    saida = []
    for chave, g in grupos.items():
        ofertas = sorted(g["ofertas"].values(), key=lambda o: o["preco"])
        validas = [o for o in ofertas if not o["desatualizado"] and o["disponivel"] is not False]
        base = validas or ofertas
        menor = min(o["preco"] for o in base)
        if validas:
            for o in validas:
                o["menor_preco"] = o["preco"] == menor
        maior = max(o["preco"] for o in validas) if validas else menor
        melhor = next(o for o in base if o["preco"] == menor)
        saida.append(
            {
                "id": id_produto(chave),
                "nome": melhor["nome_produto"],
                "marca": g["marca"],
                "categoria": g["categoria"],
                "lojas": ofertas,
                "menor_preco": menor,
                "loja_menor_preco": melhor["loja"],
                "comparavel": len(validas) >= 2,
                "economia_pct": round((1 - menor / maior) * 100, 1) if len(validas) >= 2 and maior > menor else None,
                "_chave": chave,
            }
        )
    return saida


ORDENS = {
    "menor_preco": (lambda p: p["menor_preco"], False),
    "maior_preco": (lambda p: p["menor_preco"], True),
    "nome": (lambda p: p["nome"].casefold(), False),
    "economia": (lambda p: p["economia_pct"] or 0, True),
    "lojas": (lambda p: len(p["lojas"]), True),
}


def _manter_na_listagem(linha: dict) -> bool:
    """Na listagem so filtra categorias sem falso negativo (CATEGORIAS_COM_FILTRO_LISTAGEM)."""
    cat = categoria_canonica(linha["tipo_produto"])
    return cat not in CATEGORIAS_COM_FILTRO_LISTAGEM or nome_pertence_a_categoria(cat, linha["nome_produto"])


def listar_produtos(
    session: Session,
    *,
    q: str | None,
    loja: str | None,
    categoria: str | None,
    ordem: str,
    grupo: str | None = None,
    incluir_antigos: bool = False,
    incluir_fora_do_tipo: bool = False,
    pagina: int,
    por_pagina: int,
) -> dict:
    desde = None if incluir_antigos else _limite_validade()  # mesma janela de KPIs/categorias/lojas
    linhas = buscar_precos_atuais(session, q=q, loja=loja, categoria=categoria, grupo=grupo, desde=desde)
    if not incluir_fora_do_tipo:  # por linha, antes de agrupar: total e paginacao ficam coerentes
        linhas = [r for r in linhas if _manter_na_listagem(r)]
    produtos = agrupar(linhas)
    chave, reverso = ORDENS.get(ordem, ORDENS["menor_preco"])
    produtos.sort(key=chave, reverse=reverso)
    inicio = (pagina - 1) * por_pagina
    return {
        "total": len(produtos),
        "pagina": pagina,
        "por_pagina": por_pagina,
        "itens": produtos[inicio : inicio + por_pagina],
    }


def ranking_precos(
    session: Session,
    *,
    categoria: str | None,
    limite: int,
    grupo: str | None = None,
    mais_caros: bool = False,
) -> list[dict]:
    """Ranking por categoria. O preco do produto e o MENOR entre as lojas com oferta valida
    (disponivel e dentro da validade); mais_caros ordena do maior para o menor desse preco."""
    produtos = agrupar(buscar_precos_atuais(session, categoria=categoria, grupo=grupo, desde=_limite_validade()))
    por_categoria: dict[str, list[dict]] = defaultdict(list)
    for p in produtos:
        melhor = next((o for o in p["lojas"] if o["menor_preco"]), None)
        if melhor is None:  # sem oferta recente/disponivel
            continue
        if not nome_pertence_a_categoria(p["categoria"], p["nome"]):
            continue
        por_categoria[p["categoria"]].append(
            {
                "id": p["id"],
                "nome": p["nome"],
                "loja": melhor["loja"],
                "preco": melhor["preco"],
                "preco_original": melhor["preco_original"],
                "url": melhor["url"],
            }
        )
    resposta = []
    for cat in sorted(por_categoria, key=lambda c: (grupo_de(c) is None, grupo_de(c) or "", c)):
        itens = sorted(por_categoria[cat], key=lambda i: i["preco"], reverse=mais_caros)[:limite]
        resposta.append({"categoria": cat, "grupo": grupo_de(cat), "itens": itens})
    return resposta


def menores_precos(
    session: Session, *, categoria: str | None, limite: int, grupo: str | None = None
) -> list[dict]:
    return ranking_precos(session, categoria=categoria, limite=limite, grupo=grupo)


def maiores_precos(
    session: Session, *, categoria: str | None, limite: int, grupo: str | None = None
) -> list[dict]:
    return ranking_precos(session, categoria=categoria, limite=limite, grupo=grupo, mais_caros=True)


def historico_por_pares(session: Session, pares: list[tuple[int, str]]) -> list[dict]:
    consulta = text(
        """
        SELECT nome_site, nome_produto, dia, menor_preco
        FROM public.v_historico_diario
        WHERE id_site = :id_site AND nome_produto = :nome
        ORDER BY dia
        """
    )
    series = []
    for id_site, nome in pares:
        linhas = session.execute(consulta, {"id_site": id_site, "nome": nome}).mappings().all()
        if linhas:
            series.append(
                {
                    "loja": linhas[0]["nome_site"],
                    "nome_produto": nome,
                    "pontos": [{"dia": r["dia"], "preco": float(r["menor_preco"])} for r in linhas],
                }
            )
    return series


def _termos_candidatos(nome: str, maximo: int = 3) -> str:
    """Termos para o ILIKE que localiza o produto em qualquer loja.

    O ILIKE roda no nome cru (com acento), entao so servem tokens que casam o texto
    original: preferimos os ASCII alfanumericos (nao mudam na normalizacao, ex.: "kingston",
    "ddr4"); sem nenhum, usamos os tokens do nome cru em minusculas.
    """
    tokens = [t.casefold() for t in re.findall(r"[^\W_]+", nome or "") if len(t) >= 2]
    ascii_ = [t for t in tokens if t.isascii()]
    base = ascii_ or tokens
    escolhidos = sorted(set(base), key=lambda t: (-len(t), t))[:maximo]
    return " ".join(escolhidos)


def _produto_com_todas_as_lojas(session: Session, produto: dict) -> dict:
    """Reagrupa sem janela de validade: lojas com preco antigo tambem entram nas series."""
    termos = _termos_candidatos(produto["nome"])
    if not termos:
        return produto
    linhas = buscar_precos_atuais(session, q=termos)
    for g in agrupar(linhas):
        if g["id"] == produto["id"]:
            return g
    return produto


def historico_por_id(session: Session, pid: str) -> dict | None:
    # a janela recente so localiza o produto rapido; as series usam TODAS as lojas
    # (inclusive com preco atual desatualizado). Sem achar na janela, varre tudo.
    for desde in (_limite_validade(), None):
        for p in agrupar(buscar_precos_atuais(session, desde=desde)):
            if p["id"] == pid:
                if desde is not None:
                    p = _produto_com_todas_as_lojas(session, p)
                pares = [(o["id_site"], o["nome_produto"]) for o in p["lojas"]]
                return {"nome": p["nome"], "series": historico_por_pares(session, pares)}
    return None


def historico_por_nome(session: Session, nome: str) -> dict | None:
    linhas = session.execute(
        text(
            """
            SELECT DISTINCT id_site, nome_produto
            FROM public.v_preco_atual
            WHERE lower(nome_produto) = lower(:nome)
            """
        ),
        {"nome": nome},
    ).all()
    if not linhas:
        return None
    return {"nome": linhas[0][1], "series": historico_por_pares(session, [(r[0], r[1]) for r in linhas])}


def kpis(session: Session) -> dict:
    geral = session.execute(
        text(
            """
            SELECT count(*) AS produtos, count(DISTINCT id_site) AS lojas,
                   max(data_pesquisa) AS ultima
            FROM public.v_preco_atual
            WHERE data_pesquisa >= now() - make_interval(days => :dias)
            """
        ),
        {"dias": DIAS_VALIDADE},
    ).mappings().one()
    coletas = session.execute(text("SELECT count(*) FROM public.pesquisa_preco")).scalar_one()
    ultima = session.execute(text("SELECT max(data_pesquisa) FROM public.pesquisa_preco")).scalar_one()

    queda = session.execute(
        text(
            """
            SELECT nome_site, nome_produto,
                   (array_agg(menor_preco ORDER BY dia))[1]      AS inicial,
                   (array_agg(menor_preco ORDER BY dia DESC))[1] AS final,
                   (max(dia) - min(dia))                         AS dias
            FROM public.v_historico_diario
            WHERE dia >= current_date - 7
            GROUP BY id_site, nome_site, nome_produto
            HAVING count(*) >= 2
            ORDER BY (1 - (array_agg(menor_preco ORDER BY dia DESC))[1] / NULLIF((array_agg(menor_preco ORDER BY dia))[1], 0)) DESC
            LIMIT 1
            """
        )
    ).mappings().first()

    maior_queda = None
    if queda and queda["final"] < queda["inicial"]:
        maior_queda = {
            "nome": queda["nome_produto"],
            "loja": queda["nome_site"],
            "preco_inicial": float(queda["inicial"]),
            "preco_final": float(queda["final"]),
            "queda_pct": round((1 - float(queda["final"]) / float(queda["inicial"])) * 100, 1),
            "dias": int(queda["dias"]),
        }
    return {
        "total_produtos": geral["produtos"],
        "total_lojas": geral["lojas"],
        "total_coletas": coletas,
        "ultima_coleta": ultima,
        "maior_queda_7d": maior_queda,
    }


def lojas(session: Session) -> list[dict]:
    linhas = session.execute(
        text(
            """
            SELECT s.id_site, s.nome_site AS nome, s.link, s.ativo,
                   count(v.*) FILTER (WHERE v.data_pesquisa >= now() - make_interval(days => :dias)) AS produtos,
                   max(v.data_pesquisa) AS ultima_coleta
            FROM public.sites s
            LEFT JOIN public.v_preco_atual v ON v.id_site = s.id_site
            GROUP BY s.id_site, s.nome_site, s.link, s.ativo
            ORDER BY s.nome_site
            """
        ),
        {"dias": DIAS_VALIDADE},
    ).mappings().all()
    return [dict(r) for r in linhas]


def categorias(session: Session) -> list[dict]:
    linhas = session.execute(
        text(
            """
            SELECT tipo_produto, count(*) AS n
            FROM public.v_preco_atual
            WHERE data_pesquisa >= now() - make_interval(days => :dias)
            GROUP BY tipo_produto
            """
        ),
        {"dias": DIAS_VALIDADE},
    ).all()
    soma: dict[str, int] = defaultdict(int)
    for tipo, n in linhas:
        soma[categoria_canonica(tipo)] += n
    saida = [{"categoria": c, "grupo": grupo_de(c), "produtos": n} for c, n in soma.items()]
    # ordena por grupo (desconhecidos por ultimo) e nome
    return sorted(saida, key=lambda d: (d["grupo"] is None, d["grupo"] or "", d["categoria"]))


def execucoes(session: Session, limite: int) -> list[dict]:
    linhas = session.execute(
        text(
            """
            SELECT e.id, s.nome_site AS loja, tp.tipo_produto AS categoria, e.iniciado_em,
                   e.finalizado_em, e.status::text AS status, e.itens_coletados,
                   left(e.mensagem_erro, 400) AS mensagem_erro,
                   EXTRACT(EPOCH FROM (e.finalizado_em - e.iniciado_em)) AS duracao_s
            FROM public.execucao_scraper e
            JOIN public.sites s ON s.id_site = e.id_site
            JOIN public.tipos_produto tp ON tp.id_tipo_produto = e.id_tipo_produto
            ORDER BY e.iniciado_em DESC
            LIMIT :limite
            """
        ),
        {"limite": limite},
    ).mappings().all()
    saida = []
    for r in linhas:
        d = dict(r)
        d["duracao_s"] = round(float(d["duracao_s"]), 1) if d["duracao_s"] is not None else None
        saida.append(d)
    return saida
