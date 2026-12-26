from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class ProdutoColetado:
    nome_produto: str
    marca: str | None
    preco: Decimal
    url: str | None = None
    disponivel: bool | None = None
    preco_original: Decimal | None = None


@dataclass(frozen=True)
class RespostaPagina:
    """Resposta minima (compativel com requests.Response) para scrapers via navegador."""

    status_code: int
    url: str
    text: str = ""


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


# Palavras que abrem o nome do produto e nao sao marca (tipo + qualificadores).
# Comparadas sem acento e em minusculas; frases com varias palavras tambem valem.
_PREFIXOS_TIPO = (
    "mouse", "mouses", "mousepad", "mousepads", "mouse pad", "teclado", "teclados",
    "headset", "headsets", "headphone", "headphones", "fone de ouvido", "fone", "fones",
    "microfone", "microfones", "webcam", "webcams", "caixa de som", "caixas de som",
    "soundbar", "soundbars", "acessorio", "acessorios",
    "processador", "processadores", "cpu", "placa mae", "placas mae", "placa de video",
    "placas de video", "gpu", "memoria", "memorias", "memoria ram", "hd", "hdd", "ssd",
    "fonte", "fontes", "gabinete", "gabinetes", "monitor", "monitores",
    "notebook", "notebooks", "laptop", "laptops", "smart tv",
    "lightbar", "suporte", "kit", "combo", "case", "cases", "filtro de linha",
)
_QUALIFICADORES = (
    "gamer", "gaming", "sem fio", "com fio", "wireless", "bluetooth", "mecanico", "office",
    "ergonomico", "profissional", "ddr3", "ddr4", "ddr5", "externo", "interno", "para", "de", "e",
)


def _sem_acento(texto: str) -> str:
    """Remove acentos preservando o comprimento (1 caractere de saida por caractere de entrada)."""
    saida = []
    for c in texto:
        base = unicodedata.normalize("NFKD", c).encode("ascii", "ignore").decode("ascii")
        saida.append(base[:1] if base else c)
    return "".join(saida)


_RGX_PREFIXO = re.compile(
    r"^(?:" + "|".join(sorted((re.escape(x).replace(r"\ ", r"[\s-]+") for x in _PREFIXOS_TIPO), key=len, reverse=True)) + r")\b[\s,.-]*",
    re.IGNORECASE,
)
_RGX_QUALIFICADOR = re.compile(
    r"^(?:" + "|".join(sorted((re.escape(x).replace(r"\ ", r"[\s-]+") for x in _QUALIFICADORES), key=len, reverse=True)) + r")\b[\s,.-]*",
    re.IGNORECASE,
)


def inferir_marca(nome_produto: str) -> str | None:
    texto = (nome_produto or "").strip()
    if not texto:
        return None

    resto = texto
    removeu_tipo = False
    while resto:
        base = _sem_acento(resto)
        m = _RGX_PREFIXO.match(base)
        if m is None and removeu_tipo:
            m = _RGX_QUALIFICADOR.match(base)
        if m is None or m.end() == 0:
            break
        removeu_tipo = True
        resto = resto[m.end():]
    if not resto:
        return None
    if _sem_acento(resto).casefold().startswith("cooler master"):
        return "Cooler Master"
    primeiro_token = resto.split(" ", maxsplit=1)[0].strip(" ,.-")
    if not primeiro_token:
        return None
    return truncar_texto(primeiro_token, 100) or None
