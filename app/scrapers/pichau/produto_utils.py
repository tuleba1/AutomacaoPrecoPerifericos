"""Compatibilidade: utilitarios movidos para app/scrapers/base/produto_utils.py."""

from ..base.produto_utils import (  # noqa: F401
    ProdutoColetado,
    RespostaPagina,
    inferir_marca,
    parse_preco_brl,
    truncar_texto,
)

__all__ = [
    "ProdutoColetado",
    "RespostaPagina",
    "inferir_marca",
    "parse_preco_brl",
    "truncar_texto",
]
