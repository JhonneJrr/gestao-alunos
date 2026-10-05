import os

import pytest
from dotenv import load_dotenv

load_dotenv()

URL_TESTE = os.getenv("TEST_DATABASE_URL")
if not URL_TESTE:
    pytest.exit("Defina TEST_DATABASE_URL no .env (banco de TESTE: as tabelas sao apagadas a cada teste)", returncode=2)
if URL_TESTE == os.getenv("DATABASE_URL"):
    pytest.exit("TEST_DATABASE_URL nao pode ser igual a DATABASE_URL", returncode=2)

# precisa vir ANTES de importar db/main: eles leem estas variaveis
os.environ["DATABASE_URL"] = URL_TESTE
os.environ["SECRET_KEY"] = "chave-de-teste"
os.environ["CORS_ORIGINS"] = "http://localhost:5173"

import db  # noqa: E402


@pytest.fixture(autouse=True)
def banco_limpo():
    db.criar_tabelas()
    nomes = [linha["tablename"] for linha in db.consultar("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
    db.executar("TRUNCATE " + ", ".join(nomes) + " RESTART IDENTITY CASCADE")
    yield
