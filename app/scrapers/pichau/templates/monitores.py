from .perifericos import PichauPerifericosTemplate


class PichauMonitoresTemplate(PichauPerifericosTemplate):
    """Template de monitores da Pichau (/monitores).

    Reaproveita paginação e extração dos cards; o caminho vem de pichau/caminhos.py.
    """
