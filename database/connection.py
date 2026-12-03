import configparser
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

load_dotenv()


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


DATABASE_URL = _obter_database_url()
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()
