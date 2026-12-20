try:
    from app.scrapers.pichau.templates.hardware import PichauHardwareTemplate
except ImportError:
    from app.scrapers.pichau.templates.hardware import PichauHardwareTemplate

__all__ = ["PichauHardwareTemplate"]
