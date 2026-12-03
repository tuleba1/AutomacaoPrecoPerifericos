from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class ProdutoColetado:
    nome_produto: str
    marca: str | None
    preco: Decimal


def _normalizar_numero_preco(texto: str) -> str:
    valor = re.sub(r"[^\d.,]", "", texto)
    if not valor:
        return ""

    ultimo_ponto = valor.rfind(".")
    ultima_virgula = valor.rfind(",")

    if ultimo_ponto >= 0 and ultima_virgula >= 0:
        if ultimo_ponto > ultima_virgula:
            decimal_sep = "."
            milhar_sep = ","
        else:
            decimal_sep = ","
            milhar_sep = "."
        valor = valor.replace(milhar_sep, "")
        valor = valor.replace(decimal_sep, ".")
        return valor

    if ultima_virgula >= 0:
        casas = len(valor) - ultima_virgula - 1
        if casas == 2:
            return valor.replace(".", "").replace(",", ".")
        return valor.replace(",", "")

    if ultimo_ponto >= 0:
        casas = len(valor) - ultimo_ponto - 1
        if casas == 2:
            return valor.replace(",", "")
        return valor.replace(".", "")

    return valor


def parse_preco_brl(valor: str) -> Decimal | None:
    texto = (valor or "").strip()
    if not texto:
        return None

    correspondencia = re.search(r"R\$\s*([\d][\d.,]*)", texto, re.IGNORECASE)
    if correspondencia:
        texto = correspondencia.group(1)
    else:
        correspondencia = re.search(r"\d[\d.,]*", texto)
        if correspondencia is None:
            return None
        texto = correspondencia.group(0)

    normalizado = _normalizar_numero_preco(texto)
    if not normalizado:
        return None

    try:
        decimal_val = Decimal(normalizado).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    if decimal_val <= 0:
        return None
    return decimal_val


def truncar_texto(valor: str | None, limite: int) -> str:
    if valor is None:
        return ""
    texto = " ".join(valor.split())
    return texto[:limite]


def inferir_marca(nome_produto: str) -> str | None:
    texto = (nome_produto or "").strip()
    if not texto:
        return None

    sem_prefixo = re.sub(
        r"^(mouse|mouses|teclado|teclados|headset|headsets|fone|fones|microfone|microfones)\s+(gamer\s+)?",
        "",
        texto,
        flags=re.IGNORECASE,
    )
    primeiro_token = sem_prefixo.split(" ", maxsplit=1)[0].strip(" ,.-")
    if not primeiro_token:
        return None
    return truncar_texto(primeiro_token, 100) or None
