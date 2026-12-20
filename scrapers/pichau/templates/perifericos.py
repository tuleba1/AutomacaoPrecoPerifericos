try:
    from app.scrapers.pichau.templates.perifericos import PichauPerifericosTemplate
except ImportError:
    # fallback (caso o projeto seja reorganizado no futuro)
    from app.scrapers.pichau.templates.perifericos import PichauPerifericosTemplate

__all__ = ["PichauPerifericosTemplate"]
