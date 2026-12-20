try:
    from scrapers.base.BaseScraper import BaseScraper
except ImportError:
    from app.scrapers.base.BaseScraper import BaseScraper


class KabumScraper(BaseScraper):
    def __init__(self):
        self.loja = "kabum"
        self.url = "https://www.kabum.com.br"
        self.usar_browser = False  # o catalogo vem em __NEXT_DATA__ via requests (sem anti-bot)
        self.headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Accept-Language": "pt-BR,pt;q=0.9",
            "Cache-Control": "max-age=0",
            "Referer": "https://www.google.com/",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        }
        super().__init__()
