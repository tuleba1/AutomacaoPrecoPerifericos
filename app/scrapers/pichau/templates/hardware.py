from urllib.parse import urlparse, urlunparse

from .hardware_categorias import MAPEAMENTO_SLUG_PICHAU_HARDWARE
from .perifericos import PichauPerifericosTemplate


class PichauHardwareTemplate(PichauPerifericosTemplate):
    """Template de hardware da Pichau.

    Reaproveita o fluxo robusto de paginação/extração do template de periféricos,
    mudando apenas a forma de montar a URL base (rota de hardware).

    A pesquisa é feita por categoria (ex: "processadores", "placas-mae", etc.).
    """

    def _montar_url_produto(self, produto: str) -> str:
        slug = self._normalizar_slug(produto)
        slug = MAPEAMENTO_SLUG_PICHAU_HARDWARE.get(slug, slug)
        if not slug:
            raise ValueError("Categoria informada é vazia após normalização")

        url_base = urlparse(self.url)
        caminho = url_base.path or "/"

        # Se a URL já estiver numa sub-rota de hardware, preserva o prefixo
        if "/hardware" in caminho:
            prefixo = caminho.split("/hardware", maxsplit=1)[0]
            caminho_base = f"{prefixo}/hardware"
        else:
            caminho_base = "/hardware"

        caminho_categoria = f"{caminho_base.rstrip('/')}/{slug}"
        return urlunparse(
            (
                url_base.scheme,
                url_base.netloc,
                caminho_categoria,
                "",
                "",
                "",
            )
        )
