"""Valida na pratica o caminho de uma categoria em cada loja (somente leitura; sem banco e sem .env).

Uso (da raiz do projeto):
  .\\.venv\\Scripts\\python.exe tools\\validar_caminho_categoria.py --lojas kabum pichau terabyte
  .\\.venv\\Scripts\\python.exe tools\\validar_caminho_categoria.py --lojas terabyte --max-paginas 2 --json

Para cada loja e categoria testa o caminho principal e as ALTERNATIVAS (busca): acessa a 1a pagina,
extrai os produtos e aprova o candidato se (a) o path final for igual ao pedido, (b) houver ao
menos 5 produtos e (c) pelo menos 70% dos nomes passarem em nome_pertence_a_categoria.
Em alternativas (busca) os produtos ja saem filtrados, como na coleta real.

Codigo de saida: 0 se toda loja tiver ao menos um candidato aprovado; 1 caso contrario; 2 em erro de uso.
Esta ferramenta nao importa guarda_ambiente, database, SiteFactory nem ExecucaoPesquisa.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = ROOT / "app"
# mesma ordem de app/scrapers/site_factory.py: APP_ROOT na frente, para "scrapers.*" ser app/scrapers
# (existe um pacote legado ROOT/scrapers sem os headers de Chrome da Pichau)
for _caminho in (str(ROOT), str(APP_ROOT)):
    if _caminho not in sys.path:
        sys.path.insert(0, _caminho)

from scrapers.base.fallback_caminhos import (  # noqa: E402
    eh_busca,
    path_normalizado,
    url_final_de_busca_valida,
)
from scrapers.categorias import canonico  # noqa: E402
from scrapers.relevancia import nome_pertence_a_categoria  # noqa: E402

LOJAS = ("kabum", "pichau", "terabyte")
MINIMO_PRODUTOS = 5
LIMIAR_PADRAO = 0.7
AMOSTRAS = 4


def _nome(produto) -> str:
    return produto if isinstance(produto, str) else getattr(produto, "nome_produto", "") or ""


def avaliar(loja: str, url_pedida: str, url_final: str, produtos, limiar: float = LIMIAR_PADRAO,
            categoria: str = "notebook", ignorar_path: bool = False) -> dict:
    """Funcao pura: decide se o caminho serve a categoria (sem rede)."""
    nomes = [_nome(p) for p in produtos]
    aprovados = [n for n in nomes if nome_pertence_a_categoria(categoria, n)]
    reprovados = [n for n in nomes if n not in aprovados]
    total = len(nomes)
    percentual = (len(aprovados) / total) if total else 0.0
    path_ok = ignorar_path or path_normalizado(url_pedida) == path_normalizado(url_final)

    motivos = []
    if not path_ok:
        motivos.append(f"URL final diferente da pedida ({urlparse(url_final).path or '/'})")
    if total < MINIMO_PRODUTOS:
        motivos.append(f"apenas {total} produtos (minimo {MINIMO_PRODUTOS})")
    if total and percentual < limiar:
        motivos.append(f"{percentual:.0%} de nomes aprovados (limiar {limiar:.0%})")
    return {
        "loja": loja,
        "url_pedida": url_pedida,
        "url_final": url_final,
        "path_ok": path_ok,
        "total": total,
        "percentual": round(percentual, 4),
        "aprovado": not motivos,
        "motivos": motivos,
        "amostra_aprovados": aprovados[:AMOSTRAS],
        "amostra_reprovados": reprovados[:AMOSTRAS],
    }


# --- coleta por loja (usa direto os templates; nada de banco) ------------------------------
def _criar_template(loja: str, categoria: str):
    if categoria != "notebook":
        raise ValueError("Por enquanto o validador so conhece templates da categoria notebook")
    if loja == "kabum":
        from scrapers.kabum.templates.notebooks import KabumNotebooksTemplate as T
    elif loja == "pichau":
        from scrapers.pichau.templates.notebooks import PichauNotebooksTemplate as T
    elif loja == "terabyte":
        from scrapers.terabyte.templates.notebooks import TerabyteNotebooksTemplate as T
    else:
        raise ValueError(f"Loja desconhecida: {loja}")
    return T()


def _coletar_candidato(loja: str, template, categoria: str, caminho: str, principal: str | None):
    """Acessa a 1a pagina do candidato e devolve (url_pedida, url_final, produtos)."""
    template._tipo_pesquisado = categoria
    template.caminho_usado = caminho
    template.usou_alternativa = caminho != principal
    if loja == "kabum":
        url_pedida = f"{template.url.rstrip('/')}{caminho}"
        resposta = template._pesquisar_caminho(categoria, caminho)
        url_final = resposta.url
    elif loja == "pichau":
        url_pedida = template._url_do_caminho(caminho)
        paginas = template._coletar_paginas_resultado(categoria, url_pedida)
        resposta = template._finalizar_pesquisa(paginas)
        url_final = resposta.url
    else:
        url_pedida = f"{template.url.rstrip('/')}{caminho}"
        resposta = template._navegar(url_pedida)
        url_final = resposta.url
        template._html_categoria = resposta.text
    produtos, _ = template.extrair_produtos()
    return url_pedida, url_final, produtos


def validar_loja(loja: str, categoria: str, max_paginas: int, limiar: float) -> dict:
    from importlib import import_module

    caminhos = import_module(f"scrapers.{loja}.caminhos")
    principal = caminhos.caminho_categoria(categoria)
    candidatos = caminhos.caminhos_candidatos(categoria)
    resultado = {"loja": loja, "categoria": categoria, "principal": principal, "candidatos": [],
                 "aprovado": None}
    if not candidatos:
        return resultado

    for caminho in candidatos:
        # um template (e navegador) por candidato: a Cloudflare desafia a 2a navegacao da sessao
        template = _criar_template(loja, categoria)
        template.max_paginas = max_paginas
        try:
            if loja != "terabyte":
                pagina = template.acessar_pagina(template.url)
                if pagina is None:
                    raise ValueError(f"falha ao acessar a URL base de {loja}")
                template._pagina_inicial = pagina
            pedida, final, produtos = _coletar_candidato(loja, template, categoria, caminho, principal)
            item = avaliar(loja, pedida, final, produtos, limiar, categoria,
                           ignorar_path=loja == "kabum" and eh_busca(caminho)
                           and url_final_de_busca_valida(final, principal))
        except Exception as exc:  # noqa: BLE001 - registra e segue para o proximo candidato
            item = {"loja": loja, "url_pedida": caminho, "url_final": None, "path_ok": False,
                    "total": 0, "percentual": 0.0, "aprovado": False,
                    "motivos": [f"{type(exc).__name__}: {exc}"],
                    "amostra_aprovados": [], "amostra_reprovados": []}
        finally:
            fechar = getattr(template, "fechar", None)
            if callable(fechar):
                fechar()
        item["caminho"] = caminho
        item["tipo"] = "principal" if caminho == principal else "alternativa"
        resultado["candidatos"].append(item)

    aprovados = [c for c in resultado["candidatos"] if c["aprovado"]]
    resultado["aprovado"] = aprovados[0]["caminho"] if aprovados else None
    return resultado


def _imprimir(resultados: list[dict]) -> None:
    cab = f"{'loja':<9} {'tipo':<11} {'caminho':<24} {'qtd':>4} {'aprov':>6}  {'status':<10} url final"
    print(cab)
    print("-" * len(cab))
    for r in resultados:
        if not r["candidatos"]:
            print(f"{r['loja']:<9} (sem caminho para '{r['categoria']}')")
        for c in r["candidatos"]:
            status = "APROVADO" if c["aprovado"] else "REPROVADO"
            print(f"{r['loja']:<9} {c['tipo']:<11} {c['caminho']:<24} {c['total']:>4} "
                  f"{c['percentual']:>6.0%}  {status:<10} {c['url_final']}")
            for motivo in c["motivos"]:
                print(f"{'':<9} ! {motivo}")
            for n in c["amostra_aprovados"]:
                print(f"{'':<9}   + {n[:90]}")
            for n in c["amostra_reprovados"]:
                print(f"{'':<9}   - {n[:90]}")
    print()
    for r in resultados:
        print(f"{r['loja']}: " + (f"caminho aprovado = {r['aprovado']}" if r["aprovado"]
                                  else "NENHUM candidato aprovado"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lojas", nargs="+", choices=LOJAS, default=list(LOJAS))
    ap.add_argument("--categorias", nargs="+", default=["notebook"])
    ap.add_argument("--max-paginas", type=int, default=1)
    ap.add_argument("--limiar", type=float, default=LIMIAR_PADRAO)
    ap.add_argument("--json", action="store_true", help="imprime o resultado em JSON")
    args = ap.parse_args(argv)

    categorias = []
    for c in args.categorias:
        tipo = canonico(c)
        if tipo is None:
            print(f"Categoria desconhecida: {c}", file=sys.stderr)
            return 2
        categorias.append(tipo)

    resultados = [
        validar_loja(loja, categoria, max(1, args.max_paginas), args.limiar)
        for categoria in categorias for loja in args.lojas
    ]
    if args.json:
        print(json.dumps(resultados, ensure_ascii=False, indent=2))
    else:
        _imprimir(resultados)
    return 0 if all(r["aprovado"] for r in resultados) else 1


if __name__ == "__main__":
    sys.exit(main())
