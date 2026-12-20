from __future__ import annotations

from database.repositories.scraper_repository import ScraperRepository

from ..base.execucao import ExecucaoPesquisa


class PichauPerifericosExecucao(ExecucaoPesquisa):
    """Execucao da Pichau: especializacao da execucao generica (nome do site fixo)."""

    def __init__(self, repository: ScraperRepository | None = None):
        super().__init__("Pichau", repository)
