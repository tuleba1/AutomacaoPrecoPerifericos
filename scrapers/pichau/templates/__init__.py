"""Wrappers para os templates da Pichau.

O projeto tem parte do código importando via `scrapers.pichau.templates.*`.
Os templates reais estão em `app.scrapers.pichau.templates.*`.

Esses wrappers evitam duplicação e mantêm os imports funcionando.
"""

from .hardware import PichauHardwareTemplate
from .perifericos import PichauPerifericosTemplate

__all__ = [
    "PichauHardwareTemplate",
    "PichauPerifericosTemplate",
]
