"""Validacao dos produtos coletados antes de persistir no banco."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from .categorias import canonico
from .relevancia import CATEGORIAS_COM_FILTRO_SCRAPER, nome_pertence_a_categoria

PRECO_MAXIMO = Decimal("100000")
UM_CENTAVO = Decimal("0.01")
TAMANHO_MAX_NOME = 255

MOTIVOS = {
    "nome_vazio": "nome vazio",
    "nome_longo": "nome acima de 255 caracteres",
    "preco_invalido": "preco ausente, nao numerico ou nao finito",
    "preco_nao_positivo": "preco menor ou igual a zero",
    "preco_muito_alto": "preco acima de R$ 100.000",
    "preco_casas_decimais": "preco com mais de 2 casas decimais",
    "url_invalida": "URL nao absoluta ou fora do dominio da loja",
    "duplicado": "produto duplicado na mesma coleta",
    "preco_original_menor": "preco_original menor que o preco",
    "fora_da_categoria": "nome nao combina com a categoria (acessorio, TV, combo...)",
}


@dataclass
class RelatorioValidacao:
    validos: list = field(default_factory=list)
    descartados: list[tuple[object, str]] = field(default_factory=list)

    @property
    def motivos(self) -> dict[str, int]:
        return dict(Counter(motivo for _, motivo in self.descartados))

    @property
    def total_descartados(self) -> int:
        return len(self.descartados)


def _como_decimal(valor: object) -> Decimal | None:
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, Decimal):
        return valor
    if isinstance(valor, (int, float, str)):
        try:
            return Decimal(str(valor))
        except InvalidOperation:
            return None
    return None


def _url_valida(url: object, dominio_loja: str | None) -> bool:
    if not isinstance(url, str) or not url:
        return True  # URL e opcional; so validamos quando existir
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    if not dominio_loja:
        return True
    host = (parsed.hostname or "").casefold()
    dominio = dominio_loja.casefold().removeprefix("www.")
    return host == dominio or host.endswith("." + dominio)


def _motivo_invalido(produto, dominio_loja: str | None) -> str | None:
    nome = getattr(produto, "nome_produto", None)
    if not isinstance(nome, str) or not nome.strip():
        return "nome_vazio"
    if len(nome.strip()) > TAMANHO_MAX_NOME:
        return "nome_longo"

    preco = _como_decimal(getattr(produto, "preco", None))
    if preco is None or not preco.is_finite():
        return "preco_invalido"
    if preco <= 0:
        return "preco_nao_positivo"
    if preco >= PRECO_MAXIMO:
        return "preco_muito_alto"
    if preco != preco.quantize(UM_CENTAVO):
        return "preco_casas_decimais"

    if not _url_valida(getattr(produto, "url", None), dominio_loja):
        return "url_invalida"

    original = _como_decimal(getattr(produto, "preco_original", None))
    if original is not None and original.is_finite() and original < preco:
        return "preco_original_menor"
    return None


def validar_produtos(
    produtos, *, dominio_loja: str | None = None, categoria: str | None = None
) -> RelatorioValidacao:
    """Separa produtos validos de descartados (com motivo).

    Ordem dos motivos por produto: nome_vazio, nome_longo, preco_*, url_invalida,
    preco_original_menor, fora_da_categoria (so se `categoria` esta em
    CATEGORIAS_COM_FILTRO_SCRAPER) e por ultimo duplicado. Sem `categoria` nao ha filtro de tipo.

    Duplicatas (mesmo nome, sem diferenciar maiusculas) mantem a de menor preco.
    """
    relatorio = RelatorioValidacao()
    if categoria:
        categoria = canonico(categoria) or categoria
    filtrar_tipo = categoria in CATEGORIAS_COM_FILTRO_SCRAPER
    por_nome: dict[str, int] = {}

    for produto in produtos:
        motivo = _motivo_invalido(produto, dominio_loja)
        if motivo:
            relatorio.descartados.append((produto, motivo))
            continue
        if filtrar_tipo and not nome_pertence_a_categoria(categoria, produto.nome_produto):
            relatorio.descartados.append((produto, "fora_da_categoria"))
            continue

        chave = produto.nome_produto.strip().casefold()
        indice = por_nome.get(chave)
        if indice is None:
            por_nome[chave] = len(relatorio.validos)
            relatorio.validos.append(produto)
            continue

        existente = relatorio.validos[indice]
        if _como_decimal(produto.preco) < _como_decimal(existente.preco):
            relatorio.descartados.append((existente, "duplicado"))
            relatorio.validos[indice] = produto
        else:
            relatorio.descartados.append((produto, "duplicado"))
    return relatorio
