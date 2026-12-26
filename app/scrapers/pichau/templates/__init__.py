try:
    from scrapers.pichau.pichau_scraper import PichauScraper
except ImportError:
    from app.scrapers.pichau.pichau_scraper import PichauScraper

from .hardware import PichauHardwareTemplate
from .monitores import PichauMonitoresTemplate
from .notebooks import PichauNotebooksTemplate
from .perifericos import PichauPerifericosTemplate

__all__ = [
    "PichauScraper",
    "PichauHardwareTemplate",
    "PichauMonitoresTemplate",
    "PichauNotebooksTemplate",
    "PichauPerifericosTemplate",
]
