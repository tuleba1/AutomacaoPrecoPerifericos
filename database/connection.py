import configparser
import os

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import declarative_base, sessionmaker

from config.ambiente import ambiente_atual, validar_alvo
from config.arquivo_env import carregar_ambiente

carregar_ambiente()


def _ler_config_arquivo() -> dict[str, str]:
    config = configparser.ConfigParser()
    config.read("app.conf")
    if "DATABASE" not in config:
        return {}

    db = config["DATABASE"]
    return {
        "host": db.get("HOST", ""),
        "port": db.get("PORT", ""),
        "name": db.get("NAME", ""),
        "user": db.get("USER", ""),
        "password": db.get("PASSWORD", ""),
    }


def _obter_database_url() -> str:
    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return env_url

    arquivo = _ler_config_arquivo()
    host = os.getenv("DB_HOST") or arquivo.get("host", "localhost")
    port = os.getenv("DB_PORT") or arquivo.get("port", "5432")
    name = os.getenv("DB_NAME") or arquivo.get("name", "postgres")
    user = os.getenv("DB_USER") or arquivo.get("user", "postgres")
    password = os.getenv("DB_PASSWORD") or arquivo.get("password", "")

    return f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{name}"


def validar_alvo_prod(database_url: str, env=os.environ) -> None:
    """Em APP_ENV=prod, exige que banco/host da URL batam com PROD_DB_NAME/PROD_DB_HOST.

    Fecha o caminho de quem importa database.connection sem passar pelas guardas (visualizadores, main.py).
    Nao exige Docker e so expoe nome/host do banco nas mensagens (nunca a senha). Em DEV nao faz nada.
    Levanta AmbienteInvalido.
    """
    if ambiente_atual(env) != "prod":
        return
    alvo = make_url(database_url)
    validar_alvo("prod", alvo.database, alvo.host, env)


DATABASE_URL = _obter_database_url()
validar_alvo_prod(DATABASE_URL)
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()
