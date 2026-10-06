import os
from datetime import date, timedelta
from urllib.parse import urlparse

import pytest
from dotenv import load_dotenv

load_dotenv()

URL_TESTE = os.getenv("TEST_DATABASE_URL")
if not URL_TESTE:
    pytest.exit("Defina TEST_DATABASE_URL no .env (banco de TESTE: as tabelas sao apagadas a cada teste)", returncode=2)
url_teste = urlparse(URL_TESTE)
url_principal = urlparse(os.getenv("DATABASE_URL", ""))
if (url_teste.hostname, url_teste.port or 5432, url_teste.path.lstrip("/")) == (
    url_principal.hostname, url_principal.port or 5432, url_principal.path.lstrip("/"),
):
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
    hoje = date.today()
    yield db.inserir_semestre("Teste", hoje - timedelta(days=30), hoje + timedelta(days=365))


@pytest.fixture
def semestre(banco_limpo):
    return banco_limpo


from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
from main import app  # noqa: E402


@pytest.fixture(scope="session")
def cliente():
    with TestClient(app) as c:
        yield c


def fazer_login(cliente, email, senha="senha123"):
    resposta = cliente.post("/auth/login", json={"email": email, "senha": senha})
    return {"Authorization": f"Bearer {resposta.json()['access_token']}"}


@pytest.fixture
def prof(cliente):
    db.inserir_usuario("prof@escola.com", auth.gerar_hash("senha123"), "escola", None, nome="Secretaria")
    return fazer_login(cliente, "prof@escola.com")


@pytest.fixture
def escola(prof):
    return prof


@pytest.fixture
def professor_a(cliente):
    usuario = db.inserir_usuario("a@escola.com", auth.gerar_hash("senha123"), "professor", None, nome="Professor A")
    disciplina = db.inserir_disciplina("Disciplina A", 40, usuario["id"])
    return {"usuario": usuario, "disciplina": disciplina, "headers": fazer_login(cliente, "a@escola.com")}


@pytest.fixture
def professor_b(cliente):
    usuario = db.inserir_usuario("b@escola.com", auth.gerar_hash("senha123"), "professor", None, nome="Professor B")
    disciplina = db.inserir_disciplina("Disciplina B", 40, usuario["id"])
    return {"usuario": usuario, "disciplina": disciplina, "headers": fazer_login(cliente, "b@escola.com")}


@pytest.fixture
def criar_aluno_logado(cliente):
    def _criar(nome="Ana", matricula="2026001", email="ana@escola.com"):
        aluno = db.inserir_aluno(nome, 20, matricula, 0)
        db.inserir_usuario(email, auth.gerar_hash("senha123"), "aluno", aluno["id"])
        return aluno, fazer_login(cliente, email)
    return _criar
