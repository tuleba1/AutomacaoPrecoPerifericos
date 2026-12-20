try:
    from scrapers.base.BaseScraper import BaseScraper
except ImportError:
    from app.scrapers.base.BaseScraper import BaseScraper


class TerabyteScraper(BaseScraper):
    def __init__(self):
        self.loja = "terabyte"
        self.url = "https://www.terabyteshop.com.br"
        self.usar_browser = True  # Cloudflare ("Just a moment"): requests recebe HTTP 403
        self.headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "pt-BR,pt;q=0.9",
            "Referer": "https://www.google.com/",
            "Upgrade-Insecure-Requests": "1",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
        }
        super().__init__()
