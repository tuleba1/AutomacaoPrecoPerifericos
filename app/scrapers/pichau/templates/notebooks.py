from .perifericos import PichauPerifericosTemplate


class PichauNotebooksTemplate(PichauPerifericosTemplate):
    """Template de notebooks da Pichau (/notebooks).

    Reaproveita paginação e extração dos cards; o caminho vem de pichau/caminhos.py.
    """
