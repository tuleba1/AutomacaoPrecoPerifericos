"""Relevancia do nome do produto para a categoria (fonte unica; somente stdlib).

Paginas de categoria das lojas trazem itens que nao sao do tipo (acessorios, TVs, combos).
O nome normalizado precisa comecar pelo proprio tipo da categoria. Usado pela API (ranking e
listagem) e, para as categorias de CATEGORIAS_COM_FILTRO_SCRAPER, tambem pela validacao do scraper.
"""

from __future__ import annotations

import re
import unicodedata

from .categorias import canonico

# copia exata de api.services.consultas.normalizar (a API reexporta daqui)
_ACENTOS = str.maketrans("áàâãäéèêëíìîïóòôõöúùûüç", "aaaaaeeeeiiiiooooouuuuc")


def normalizar_nome(texto: str) -> str:
    t = (texto or "").lower().translate(_ACENTOS)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


# Kits/combos nunca sao o produto unitario (ex.: "Kit Teclado e Mouse"); as regras abaixo ja os
# rejeitam por comecarem por "kit"/"combo". Mantido como referencia testada.
RGX_KIT = re.compile(r"^(kit|combo|conjunto)\b")

RELEVANCIA_NOME: dict[str, re.Pattern[str]] = {
    "mouse": re.compile(r"^(mini )?mouses?\b(?! ?pads?\b)"),
    "teclado": re.compile(r"^(teclados?|keyboards?)\b"),
    "headset": re.compile(r"^(headsets?|headfones?|fones?|headphones?)\b"),
    "mousepad": re.compile(r"^mouse ?pads?\b"),
    "microfone": re.compile(r"^microfones?\b"),
    "webcam": re.compile(r"^webcams?\b"),
    "caixa-de-som": re.compile(r"^(caixas?( de)? som|soundbars?)\b"),
    "processador": re.compile(r"^processador(es)?\b"),
    "placa-mae": re.compile(r"^placas? mae\b"),
    "memoria": re.compile(r"^(kit( \d+)? )?memorias?\b"),
    "placa-de-video": re.compile(r"^(placas? de video|gpu)\b"),
    "hd": re.compile(r"^(hd|hdd|disco rigido)\b"),
    "ssd": re.compile(r"^(ssd|unidade ssd|drive ssd|hd ssd)\b"),
    "fonte": re.compile(r"^fontes?\b"),
    "gabinete": re.compile(r"^gabinetes?\b"),
    "monitores-gamer": re.compile(r"^monitor(es)?\b"),
    "notebook": re.compile(r"^(notebooks?|laptops?|macbooks?|chromebooks?|ultrabooks?)\b"),
}  # categorias sem regra (ex.: acessorios) nao sao filtradas

# Categorias em que o scraper descarta "fora_da_categoria" (so as comprovadas por amostra real).
# Criterio: amostra real (banco DEV + fixtures) sem nenhum falso negativo. Categorias de
# perifericos e armazenamento ficam so no filtro da API: ha nomes que comecam pela marca
# ("Samsung SSD ...", "Alienware ... Headset", "Seagate Exos ... Hd") e seriam descartados por engano.
CATEGORIAS_COM_FILTRO_SCRAPER: frozenset[str] = frozenset(
    {
        "processador",
        "placa-mae",
        "memoria",
        "placa-de-video",
        "fonte",
        "gabinete",
        "monitores-gamer",
        # amostra real de 22/12/2026 (Kabum, Pichau e Terabyte, 307 nomes): os 120 rejeitados eram todos
        # acessorios, memorias, tablets ou monitores; nenhum notebook verdadeiro foi descartado
        "notebook",
    }
)

# Listagem da API (/api/produtos): so categorias sem falso negativo na amostra; as demais nao
# sao filtradas por padrao (o ranking continua usando todas as regras de RELEVANCIA_NOME).
CATEGORIAS_COM_FILTRO_LISTAGEM: frozenset[str] = CATEGORIAS_COM_FILTRO_SCRAPER | {
    "mouse",
    "mousepad",
    "webcam",
    "caixa-de-som",
    "microfone",
}


# Regra secundaria: quando o nome nao comeca pelo tipo (ex.: "Samsung SSD Sata 870 Evo",
# "Smart Monitor Samsung M7"), aceita se a palavra do tipo aparece dentro da janela de palavras
# e o nome nao tem nenhuma palavra de acessorio. None = em qualquer posicao.
TIPO_PALAVRA: dict[str, re.Pattern[str]] = {
    "mouse": re.compile(r"\bmouses?\b"),
    "teclado": re.compile(r"\b(teclados?|keyboards?)\b"),
    "headset": re.compile(r"\b(headsets?|headfones?|fones?|headphones?)\b"),
    "mousepad": re.compile(r"\bmouse ?pads?\b"),
    "microfone": re.compile(r"\bmicrofones?\b"),
    "webcam": re.compile(r"\bwebcams?\b"),
    "caixa-de-som": re.compile(r"\b(caixas?( de)? som|soundbars?)\b"),
    "processador": re.compile(r"\bprocessador(es)?\b"),
    "placa-mae": re.compile(r"\bplacas? mae\b"),
    "memoria": re.compile(r"\bmemorias?\b"),
    "placa-de-video": re.compile(r"\b(placas? de video|gpu)\b"),
    "hd": re.compile(r"\b(hd|hdd|disco rigido)\b"),
    "ssd": re.compile(r"\bssd\b"),
    "fonte": re.compile(r"\bfontes?\b"),
    "gabinete": re.compile(r"\bgabinetes?\b"),
    "monitores-gamer": re.compile(r"\bmonitor(es)?\b"),
    "notebook": re.compile(
        r"\b(notebooks?|laptops?|macbooks?|chromebooks?|ultrabooks?|galaxy books?\d*)\b"
    ),
}
JANELA_PALAVRAS = 3
JANELA_ILIMITADA = frozenset({"monitores-gamer", "processador", "teclado", "notebook"})  # marca/modelo antes do tipo

PALAVRAS_ACESSORIO = frozenset(
    {
        "case", "cases", "gaveta", "adaptador", "adaptadores", "dissipador", "heatsink", "cabo", "cabos",
        "suporte", "para", "capa", "cooler", "extensor", "riser", "dock", "docking", "bandeja", "storage",
        "nas", "switch", "switches", "keycap", "keycaps", "limpa", "apoio", "adesivo", "adesivos",
        "combo", "conjunto", "upgrade", "tv", "lightbar", "cartao", "notebook", "computador", "pc",
        "desktop", "carregador", "pad", "pads", "mousepad", "kit", "placa", "braco", "pelicula",
        "filtro", "mesa", "cadeira", "pasta", "termica", "soquete", "contact", "frame", "almofada",
        "lacre", "stand", "pelucia",
    }
)
# palavras que deixam de ser acessorio quando sao o proprio tipo/forma aceita da categoria
# palavras que so sao acessorio em certas categorias (ex.: "Fonte Monitor LG 12V")
_ACESSORIOS_NOTEBOOK = frozenset(
    {
        "suporte", "base", "cooler", "carregador", "fonte", "fontes", "bateria", "mochila", "capa",
        "bolsa", "maleta", "sleeve", "pelicula", "adaptador", "cabo", "dock", "docking",
    }
)
_ACESSORIO_POR_CATEGORIA = {
    "monitores-gamer": {"fonte", "fontes"},
    "processador": {"fonte", "fontes"},
    # acessorios de notebook; outro tipo de produto no nome ("Mouse Sem Fio Notebook") nao e notebook.
    # "teclado" e "tela" ficam de fora: aparecem em specs de notebooks reais
    "notebook": _ACESSORIOS_NOTEBOOK | {"mouse", "mouses", "headset", "headsets", "fone", "fones", "webcam", "monitor", "monitores"},
    # kit de memoria nao pode vir junto de outro tipo de hardware
    "memoria": {"processador", "processadores", "gabinete", "gabinetes"},
}
# "base"/"fonte" podem ser especificacao de notebook real ("Notebook ... Base 16GB"); so conflitam
# na regra secundaria (nome nao comeca por notebook), onde continuam proibidas.
_AMBIGUAS_NOTEBOOK = frozenset({"base", "fonte", "fontes"})
_CONFLITO_DE_TIPO = {
    "memoria": _ACESSORIO_POR_CATEGORIA["memoria"],
    "notebook": _ACESSORIOS_NOTEBOOK - _AMBIGUAS_NOTEBOOK,
}
# Outro tipo de produto no INICIO do nome ("Memoria Notebook Hiksemi 4GB"): na regra secundaria nao e
# notebook. So no inicio, pois "SSD"/"Memoria" aparecem como especificacao em notebooks reais.
_OUTRO_TIPO_NO_INICIO = {
    "notebook": re.compile(r"^(memorias?|tablets?|estacao|ssd|hd|hdd|monitor(es)?|caneta)\b"),
}
_LIBERADAS_POR_CATEGORIA = {
    "memoria": {"kit"},
    "placa-mae": {"placa"},
    "placa-de-video": {"placa"},
    "notebook": {"notebook"},
}


def _aceita_pela_regra_secundaria(categoria: str, nome_normalizado: str) -> bool:
    tipo = TIPO_PALAVRA.get(categoria)
    if tipo is None:
        return False
    outro_tipo = _OUTRO_TIPO_NO_INICIO.get(categoria)
    if outro_tipo is not None and outro_tipo.search(nome_normalizado):
        return False
    palavras = nome_normalizado.split()
    proibidas = (PALAVRAS_ACESSORIO | _ACESSORIO_POR_CATEGORIA.get(categoria, set())) - _LIBERADAS_POR_CATEGORIA.get(categoria, set())
    if proibidas.intersection(palavras):
        return False
    trecho = palavras if categoria in JANELA_ILIMITADA else palavras[:JANELA_PALAVRAS]
    return bool(tipo.search(" ".join(trecho)))


def nome_pertence_a_categoria(categoria: str | None, nome: str) -> bool:
    """True se o nome combina com a categoria (sem regra para a categoria => True)."""
    alvo = canonico(categoria) if categoria else None
    chave = alvo or (categoria or "")
    regra = RELEVANCIA_NOME.get(chave)
    if regra is None:
        return True
    normalizado = normalizar_nome(nome)
    if regra.search(normalizado):
        # kit de memoria junto de outro hardware ("Kit Memória + Processador") nao e memoria
        return not (_CONFLITO_DE_TIPO.get(chave, set()) & set(normalizado.split()))
    return _aceita_pela_regra_secundaria(chave, normalizado)
