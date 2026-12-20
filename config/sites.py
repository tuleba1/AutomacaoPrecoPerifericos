import os
from dataclasses import dataclass

from sqlalchemy import text

from config.settings import SITES_ENABLED, csv_env
from database.connection import SessionLocal


@dataclass(frozen=True)
class SiteConfig:
    nome_site: str
    exec_path: str
    url: str
    paths: tuple[str, ...]
    user_agent: str | None = None


def _pascal_case(valor: str) -> str:
    partes = [parte for parte in valor.replace("-", "_").split("_") if parte]
    return "".join(parte[:1].upper() + parte[1:] for parte in partes)


def _exec_path_para_site(nome_site: str) -> str:
    nome_limpo = nome_site.strip().lower()
    return f"scrapers.{nome_limpo}.{nome_limpo}_scraper.{_pascal_case(nome_limpo)}Scraper"


def _obter_site_banco(nome_site: str) -> dict | None:
    query = text(
        """
        SELECT nome_site, link, ativo
        FROM public.sites
        WHERE lower(nome_site) = lower(:nome_site)
        LIMIT 1
        """
    )
    try:
        with SessionLocal() as session:
            return session.execute(query, {"nome_site": nome_site}).mappings().first()
    except Exception:
        return None


def sites_disponiveis(*, apenas_ativos: bool = False) -> list[str]:
    query = text(
        """
        SELECT nome_site
        FROM public.sites
        WHERE (:apenas_ativos IS FALSE) OR (ativo IS TRUE)
        ORDER BY nome_site
        """
    )
    try:
        with SessionLocal() as session:
            rows = session.execute(
                query,
                {"apenas_ativos": apenas_ativos},
            ).mappings().all()
    except Exception:
        return []

    return [str(row["nome_site"]).strip().lower() for row in rows if row.get("nome_site")]


def _site(
    nome_site: str,
    default_url: str,
    default_paths: str = "/",
) -> SiteConfig:
    nome_limpo = nome_site.strip().lower()
    prefixo = nome_limpo.upper()
    url = os.getenv(f"{prefixo}_URL", default_url)
    paths = tuple(csv_env(f"{prefixo}_PATHS", default_paths))
    user_agent = os.getenv(f"{prefixo}_USER_AGENT") or None
    return SiteConfig(
        nome_site=nome_limpo,
        exec_path=_exec_path_para_site(nome_limpo),
        url=url,
        paths=paths,
        user_agent=user_agent,
    )


def pegar_site(nome_site: str) -> SiteConfig:
    chave = nome_site.strip().lower()
    prefixo = chave.upper()

    row = _obter_site_banco(chave)
    url_banco = str((row or {}).get("link") or "").strip()
    url_env = str(os.getenv(f"{prefixo}_URL") or "").strip()

    if url_banco:
        return _site(chave, url_banco)

    if url_env:
        return _site(chave, url_env)

    disponiveis = ", ".join(sites_disponiveis())
    detalhe = f" DisponÃ­veis: {disponiveis}" if disponiveis else ""
    raise KeyError(
        f"Site '{nome_site}' nÃ£o estÃ¡ cadastrado em public.sites e nenhuma variÃ¡vel {prefixo}_URL foi definida.{detalhe}"
    )


def sites_habilitados() -> list[SiteConfig]:
    sites: list[SiteConfig] = []
    desconhecidos: list[str] = []

    for nome in SITES_ENABLED:
        try:
            sites.append(pegar_site(nome))
        except KeyError:
            desconhecidos.append(nome)

    if desconhecidos:
        disponiveis = ", ".join(sites_disponiveis())
        detalhe = f" DisponÃ­veis: {disponiveis}" if disponiveis else ""
        raise ValueError(
            f"SITES_ENABLED contÃ©m sites invÃ¡lidos: {desconhecidos}.{detalhe}"
        )

    return sites
