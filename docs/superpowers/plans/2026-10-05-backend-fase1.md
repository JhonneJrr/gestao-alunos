# Backend completo (Fase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** API FastAPI com auth Bearer (JWT, perfis professor/aluno), CORS, notas, frequência, avisos, paginação/busca e dashboard, rodando local e coberta por pytest.

**Architecture:** `main.py` mantém alunos/disciplinas/matrículas (agora protegidos) e inclui `routers/` novos (auth, avaliacoes, frequencia, avisos, dashboard). Todo SQL fica em `db.py` (helpers `consultar`/`executar`); contas puras (médias, percentual, situação) ficam em `regras.py`, testáveis sem banco. Auth em `auth.py` (bcrypt + PyJWT + dependências do FastAPI).

**Tech Stack:** Python 3.13, FastAPI, psycopg2 (SQL puro), bcrypt, PyJWT, pytest, httpx, PostgreSQL (Neon ou local).

**Spec:** `docs/superpowers/specs/2026-10-05-integracao-auth-deploy-design.md`

Desvios do spec (decididos aqui): (a) os 3 grupos de rotas que já existem em `main.py` (alunos, disciplinas, matrículas) ficam onde estão, só ganham dependências de auth — só as rotas novas vão para `routers/`; (b) a busca continua se chamando `q` (já existe); passa a casar nome OU matrícula; (c) JWT com PyJWT (python-jose está abandonado).

## Global Constraints

- Código simples, nível de curso: funções curtas, sem ORM, sem abstração desnecessária. Comentários só onde o "porquê" não é óbvio.
- Valores do cliente SEMPRE como `%s` + tupla (nunca concatenar no SQL). Nomes de tabela/ordem em f-string só vêm de constantes internas.
- JSON em `snake_case`; `matricula` é string; datas como `YYYY-MM-DD`.
- Toda rota exige `Authorization: Bearer <token>`, exceto `GET /` e `POST /auth/login`.
- Perfis: `professor` faz tudo; `aluno` só lê o próprio boletim/frequência/situação (`/alunos/{id}/...`), `GET /avisos` e `GET /disciplinas`.
- Aprovado = média geral >= 6 **e** frequência geral >= 75 (mesma regra do front).
- Commits: 1 linha, sem acento, **sem Co-Authored-By nem menção a IA**.
- Testes usam SÓ `TEST_DATABASE_URL`; o conftest apaga as tabelas a cada teste e recusa rodar sem ela ou se for igual a `DATABASE_URL`.
- `.gitignore` ignora `*.md`: ao commitar este plano/spec use `git add -f`.

## Review Focus

- Aluno sem matrícula / sem avaliações / sem aulas: boletim `[]`, médias `null`, `aprovado: null` (nunca divisão por zero nem 500). Banco vazio: `/dashboard` responde 200 com zeros e `null`.
- Paginação além do fim: `pagina=4` com 12 itens e `tamanho=5` → `itens: []`, `total: 12`; `tamanho=0` ou `pagina=0` → 422.
- Token lixo, malformado ou expirado → 401 (nunca 500); sem header → 401.
- Aluno lendo dado de OUTRO aluno → 403; professor pedindo aluno inexistente → 404.
- Soma de pesos: exatamente 100 passa, 101 → 409. Nota 10 passa, 10.01 → 422. Reenviar nota atualiza (não duplica).
- Chamada repetida na mesma data atualiza sem duplicar a aula; aluno inexistente na chamada → 404 e NENHUMA aula fica gravada.
- Email duplicado em `POST /usuarios` → 409; email com caixa diferente loga igual; resposta nunca traz `senha_hash`.
- CORS: preflight de origem permitida devolve `access-control-allow-origin`; origem não listada não devolve.

---

### Task 0: Pré-requisito do dono (banco) — NÃO é código

Precisa de um PostgreSQL para dev e outro para teste. Opção recomendada: Neon (o mesmo provedor do deploy).

- [ ] **Step 1:** Em neon.tech criar projeto `gestao-alunos` (região São Paulo se houver). Criar dois databases: `gestao_dev` e `gestao_teste`.
- [ ] **Step 2:** Criar `C:\Users\Administrator\Documents\gestao-alunos\.env` (já ignorado pelo git) com:

```
DATABASE_URL=postgresql://USUARIO:SENHA@HOST/gestao_dev?sslmode=require
TEST_DATABASE_URL=postgresql://USUARIO:SENHA@HOST/gestao_teste?sslmode=require
SECRET_KEY=troque-por-uma-chave-longa-e-aleatoria
CORS_ORIGINS=http://localhost:5173
```

(Alternativa sem Neon: PostgreSQL local, mesmas variáveis apontando para `localhost`.) Gerar a `SECRET_KEY` com `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

---

### Task 1: Dependências, conexão por URL e infraestrutura de teste

**Files:**
- Modify: `requirements.txt`, `db.py:29-40`
- Create: `requirements-dev.txt`, `pytest.ini`, `tests/conftest.py`, `tests/test_db.py`

**Interfaces:**
- Produces (db.py): `conectar()` (usa `DATABASE_URL` se existir, senão o `CONFIG` antigo), `consultar(sql, valores=(), um=False)` → lista de dict, ou um dict/None se `um=True`; `executar(sql, valores=())` → `rowcount` (int); `executar_retornando(sql, valores=())` → dict da linha do `RETURNING`.
- Produces (conftest): fixture autouse `banco_limpo` (cria tabelas e trunca todas as tabelas do schema `public`).

- [ ] **Step 1: Criar venv e dependências**

`requirements.txt` (acrescentar no fim):
```
bcrypt
PyJWT
```
`requirements-dev.txt`:
```
-r requirements.txt
pytest
httpx
```
`pytest.ini`:
```
[pytest]
testpaths = tests
pythonpath = .
```
Run: `python -m venv venv && venv\Scripts\python -m pip install -r requirements-dev.txt`
Expected: instala sem erro (psycopg2-binary tem wheel para 3.13).

- [ ] **Step 2: Escrever conftest (falha enquanto db.py não tem os helpers)**

`tests/conftest.py`:
```python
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
```

`tests/test_db.py`:
```python
import db


def test_helpers_inserem_e_consultam():
    linha = db.executar_retornando(
        "INSERT INTO disciplinas (nome, carga_horaria) VALUES (%s, %s) RETURNING *", ("Python", 40)
    )
    assert linha["nome"] == "Python"
    assert db.consultar("SELECT * FROM disciplinas")[0]["id"] == linha["id"]
    assert db.consultar("SELECT COUNT(*) AS n FROM disciplinas", um=True)["n"] == 1
    assert db.consultar("SELECT * FROM disciplinas WHERE id = %s", (999,), um=True) is None
    assert db.executar("DELETE FROM disciplinas WHERE id = %s", (linha["id"],)) == 1
    assert db.executar("DELETE FROM disciplinas WHERE id = %s", (linha["id"],)) == 0
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `venv\Scripts\python -m pytest tests/test_db.py -v`
Expected: FAIL/ERROR (`AttributeError: module 'db' has no attribute 'consultar'`).

- [ ] **Step 4: Implementar em db.py**

Substituir `conectar()` (db.py:39-40) por:
```python
def conectar():
    # Nuvem (Neon/Render) entrega uma URL pronta; local usa o CONFIG de cima
    url = os.getenv("DATABASE_URL")
    if url:
        return psycopg2.connect(url, cursor_factory=RealDictCursor)
    return psycopg2.connect(cursor_factory=RealDictCursor, **CONFIG)


# --------------------------------------------------------------------------
# HELPERS — abrem, executam e fecham a conexao (usados pelas funcoes novas)
# --------------------------------------------------------------------------

def consultar(sql, valores=(), um=False):
    conexao = conectar()
    try:
        cursor = conexao.cursor()
        cursor.execute(sql, valores)
        return cursor.fetchone() if um else cursor.fetchall()
    finally:
        conexao.close()


def executar(sql, valores=()):
    conexao = conectar()
    try:
        cursor = conexao.cursor()
        cursor.execute(sql, valores)
        conexao.commit()
        return cursor.rowcount
    finally:
        conexao.close()


def executar_retornando(sql, valores=()):
    conexao = conectar()
    try:
        cursor = conexao.cursor()
        cursor.execute(sql, valores)
        linha = cursor.fetchone()
        conexao.commit()
        return linha
    finally:
        conexao.close()
```
(`conexao.close()` sem commit descarta a transação, então erro = rollback automático.)

- [ ] **Step 5: Rodar e ver passar**

Run: `venv\Scripts\python -m pytest tests/test_db.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**
```bash
git add requirements.txt requirements-dev.txt pytest.ini tests db.py
git commit -m "Adiciona DATABASE_URL, helpers de consulta e infra de teste"
```

---

### Task 2: Tabelas novas e funções de usuário

**Files:**
- Modify: `db.py` (`criar_tabelas`, fim do arquivo), `esquema.sql` (acrescentar as tabelas no fim, como documentação)
- Modify: `tests/test_db.py`

**Interfaces:**
- Produces (db.py): `inserir_usuario(email, senha_hash, perfil, aluno_id)` → dict (`id, email, senha_hash, perfil, aluno_id`); `buscar_usuario_por_email(email)` → dict|None (email normalizado para minúsculas); `buscar_usuario(usuario_id)` → dict|None. Email duplicado ou `aluno_id` já com login → `psycopg2.errors.UniqueViolation`; `aluno_id` inexistente → `ForeignKeyViolation`.
- Tabelas: `usuarios`, `avaliacoes`, `notas`, `aulas`, `presencas`, `avisos`.

- [ ] **Step 1: Testes que falham**

Acrescentar em `tests/test_db.py`:
```python
import pytest
from psycopg2.errors import ForeignKeyViolation, UniqueViolation


def test_tabelas_novas_existem():
    nomes = {l["tablename"] for l in db.consultar("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert {"usuarios", "avaliacoes", "notas", "aulas", "presencas", "avisos"} <= nomes


def test_usuario_inserir_buscar_e_normalizar_email():
    u = db.inserir_usuario("Prof@Escola.com", "hash", "professor", None)
    assert u["email"] == "prof@escola.com"
    assert db.buscar_usuario_por_email("PROF@escola.COM")["id"] == u["id"]
    assert db.buscar_usuario(u["id"])["perfil"] == "professor"
    assert db.buscar_usuario(999) is None


def test_usuario_email_duplicado_e_aluno_inexistente():
    db.inserir_usuario("a@a.com", "h", "professor", None)
    with pytest.raises(UniqueViolation):
        db.inserir_usuario("A@a.com", "h", "professor", None)
    with pytest.raises(ForeignKeyViolation):
        db.inserir_usuario("b@b.com", "h", "aluno", 999)


def test_excluir_aluno_apaga_o_login_dele():
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.inserir_usuario("ana@a.com", "h", "aluno", aluno["id"])
    db.excluir_aluno(aluno["id"])
    assert db.buscar_usuario_por_email("ana@a.com") is None
```

- [ ] **Step 2:** Run `venv\Scripts\python -m pytest tests/test_db.py -v` — Expected: FAIL (tabelas/funções inexistentes).

- [ ] **Step 3: Implementar**

Em `criar_tabelas()`, antes do `conexao.commit()`, acrescentar:
```python
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id         SERIAL PRIMARY KEY,
            email      VARCHAR(120) UNIQUE NOT NULL,
            senha_hash TEXT NOT NULL,
            perfil     VARCHAR(10) NOT NULL CHECK (perfil IN ('professor', 'aluno')),
            aluno_id   INTEGER UNIQUE REFERENCES alunos(id) ON DELETE CASCADE
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS avaliacoes (
            id            SERIAL PRIMARY KEY,
            disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
            nome          VARCHAR(100) NOT NULL,
            peso          INTEGER NOT NULL CHECK (peso > 0 AND peso <= 100)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notas (
            avaliacao_id INTEGER REFERENCES avaliacoes(id) ON DELETE CASCADE,
            aluno_id     INTEGER REFERENCES alunos(id) ON DELETE CASCADE,
            valor        NUMERIC(4,2) NOT NULL CHECK (valor >= 0 AND valor <= 10),
            PRIMARY KEY (avaliacao_id, aluno_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS aulas (
            id            SERIAL PRIMARY KEY,
            disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
            data          DATE NOT NULL,
            UNIQUE (disciplina_id, data)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS presencas (
            aula_id  INTEGER REFERENCES aulas(id) ON DELETE CASCADE,
            aluno_id INTEGER REFERENCES alunos(id) ON DELETE CASCADE,
            presente BOOLEAN NOT NULL,
            PRIMARY KEY (aula_id, aluno_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS avisos (
            id       SERIAL PRIMARY KEY,
            titulo   VARCHAR(100) NOT NULL,
            mensagem TEXT NOT NULL,
            data     DATE NOT NULL
        )
    """)
```
Fim do `db.py`:
```python
# --------------------------------------------------------------------------
# USUARIOS (login)
# --------------------------------------------------------------------------

def inserir_usuario(email, senha_hash, perfil, aluno_id):
    return executar_retornando(
        "INSERT INTO usuarios (email, senha_hash, perfil, aluno_id) VALUES (%s, %s, %s, %s) RETURNING *",
        (email.lower(), senha_hash, perfil, aluno_id),
    )


def buscar_usuario_por_email(email):
    return consultar("SELECT * FROM usuarios WHERE email = %s", (email.lower(),), um=True)


def buscar_usuario(usuario_id):
    return consultar("SELECT * FROM usuarios WHERE id = %s", (usuario_id,), um=True)
```
Acrescentar ao final de `esquema.sql` os mesmos `CREATE TABLE` (em SQL puro, sem Python) como documentação.

- [ ] **Step 4:** Run `venv\Scripts\python -m pytest tests/test_db.py -v` — Expected: PASS.

- [ ] **Step 5: Commit**
```bash
git add db.py esquema.sql tests/test_db.py
git commit -m "Cria tabelas de usuarios, avaliacoes, notas, aulas, presencas e avisos"
```

---

### Task 3: Autenticação (JWT), proteção das rotas atuais e CORS

**Files:**
- Create: `auth.py`, `routers/__init__.py` (vazio), `routers/auth.py`, `tests/test_auth.py`
- Modify: `schemas.py` (acrescentar), `main.py` (reescrever como abaixo), `tests/conftest.py` (acrescentar fixtures)

**Interfaces:**
- Produces (auth.py): `gerar_hash(senha)->str`, `senha_confere(senha, hash)->bool`, `criar_token(usuario)->str`, dependências `usuario_atual` (→ dict do usuário; 401 se token ausente/ruim/expirado/usuário apagado), `exige_professor` (403 se não for professor), `pode_ver_aluno` (professor passa; aluno só se `usuario["aluno_id"] == aluno_id` do path; senão 403).
- Produces (schemas.py): `LoginEntrada{email,senha}`, `TokenSaida{access_token,token_type,perfil,aluno_id}`, `UsuarioEntrada{email,senha(min 6),perfil Literal['professor','aluno'],aluno_id?}`, `UsuarioSaida{id,email,perfil,aluno_id}`.
- Produces (rotas): `POST /auth/login`, `GET /auth/me`, `POST /usuarios` (professor).
- Produces (conftest): fixtures `cliente` (TestClient da `app`), `prof` (headers do professor logado), `criar_aluno_logado()` → `(aluno_dict, headers)`. Senha de todos os usuários de teste: `senha123`.

- [ ] **Step 1: Fixtures e testes que falham**

Acrescentar em `tests/conftest.py` (depois do `banco_limpo`):
```python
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
    db.inserir_usuario("prof@escola.com", auth.gerar_hash("senha123"), "professor", None)
    return fazer_login(cliente, "prof@escola.com")


@pytest.fixture
def criar_aluno_logado(cliente):
    def _criar(nome="Ana", matricula="2026001", email="ana@escola.com"):
        aluno = db.inserir_aluno(nome, 20, matricula, 0)
        db.inserir_usuario(email, auth.gerar_hash("senha123"), "aluno", aluno["id"])
        return aluno, fazer_login(cliente, email)
    return _criar
```

`tests/test_auth.py`:
```python
import datetime

import jwt

import auth
import db


def test_raiz_e_publica(cliente):
    assert cliente.get("/").status_code == 200


def test_login_ok_devolve_token_e_perfil(cliente):
    db.inserir_usuario("prof@escola.com", auth.gerar_hash("senha123"), "professor", None)
    r = cliente.post("/auth/login", json={"email": "prof@escola.com", "senha": "senha123"})
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["token_type"] == "bearer" and corpo["perfil"] == "professor" and corpo["access_token"]


def test_login_aceita_email_com_outra_caixa(cliente):
    db.inserir_usuario("prof@escola.com", auth.gerar_hash("senha123"), "professor", None)
    r = cliente.post("/auth/login", json={"email": "PROF@Escola.com", "senha": "senha123"})
    assert r.status_code == 200


def test_login_senha_errada_e_email_inexistente_401(cliente):
    db.inserir_usuario("prof@escola.com", auth.gerar_hash("senha123"), "professor", None)
    assert cliente.post("/auth/login", json={"email": "prof@escola.com", "senha": "errada"}).status_code == 401
    assert cliente.post("/auth/login", json={"email": "x@x.com", "senha": "senha123"}).status_code == 401
    assert cliente.post("/auth/login", json={"email": "prof@escola.com", "senha": "senha123"}).status_code == 200


def test_sem_token_401_e_com_token_200(cliente, prof):
    for rota in ["/alunos", "/disciplinas", "/auth/me"]:
        assert cliente.get(rota).status_code == 401
        assert cliente.get(rota, headers=prof).status_code == 200


def test_token_lixo_e_expirado_401(cliente, prof):
    assert cliente.get("/auth/me", headers={"Authorization": "Bearer abc"}).status_code == 401
    expirado = jwt.encode(
        {"sub": "1", "exp": datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=1)},
        "chave-de-teste", algorithm="HS256",
    )
    assert cliente.get("/auth/me", headers={"Authorization": f"Bearer {expirado}"}).status_code == 401
    assert cliente.get("/auth/me", headers=prof).status_code == 200


def test_me_nunca_traz_senha_hash(cliente, prof):
    corpo = cliente.get("/auth/me", headers=prof).json()
    assert corpo["email"] == "prof@escola.com" and "senha_hash" not in corpo


def test_aluno_nao_acessa_rota_de_professor(cliente, prof, criar_aluno_logado):
    _, headers_aluno = criar_aluno_logado()
    assert cliente.get("/alunos", headers=headers_aluno).status_code == 403
    assert cliente.get("/alunos", headers=prof).status_code == 200
    assert cliente.post("/disciplinas", json={"nome": "X", "carga_horaria": 10}, headers=headers_aluno).status_code == 403


def test_aluno_ve_o_proprio_e_nao_o_de_outro(cliente, prof, criar_aluno_logado):
    ana, headers_ana = criar_aluno_logado()
    bia = db.inserir_aluno("Bia", 21, "2026002", 0)
    assert cliente.get(f"/alunos/{ana['id']}", headers=headers_ana).status_code == 200
    assert cliente.get(f"/alunos/{bia['id']}", headers=headers_ana).status_code == 403
    assert cliente.get(f"/alunos/{bia['id']}", headers=prof).status_code == 200
    assert cliente.get("/alunos/999", headers=prof).status_code == 404


def test_criar_usuario_duplicado_409_e_aluno_sem_aluno_id_422(cliente, prof):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    corpo = {"email": "ana@escola.com", "senha": "senha123", "perfil": "aluno", "aluno_id": aluno["id"]}
    r = cliente.post("/usuarios", json=corpo, headers=prof)
    assert r.status_code == 201 and "senha_hash" not in r.json()
    assert cliente.post("/usuarios", json=corpo, headers=prof).status_code == 409
    sem_aluno = {"email": "z@escola.com", "senha": "senha123", "perfil": "aluno"}
    assert cliente.post("/usuarios", json=sem_aluno, headers=prof).status_code == 422
    inexistente = {**corpo, "email": "w@escola.com", "aluno_id": 999}
    assert cliente.post("/usuarios", json=inexistente, headers=prof).status_code == 404


def test_cors_origem_permitida_e_negada(cliente):
    cabecalhos = {"Access-Control-Request-Method": "GET"}
    ok = cliente.options("/alunos", headers={**cabecalhos, "Origin": "http://localhost:5173"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    negada = cliente.options("/alunos", headers={**cabecalhos, "Origin": "http://malvado.com"})
    assert "access-control-allow-origin" not in negada.headers
```

- [ ] **Step 2:** Run `venv\Scripts\python -m pytest tests/test_auth.py -v` — Expected: ERROR (`ModuleNotFoundError: auth`).

- [ ] **Step 3: schemas.py — acrescentar no fim**
```python
# --------------------------------------------------------------------------
# AUTH
# --------------------------------------------------------------------------

class LoginEntrada(BaseModel):
    email: str = Field(min_length=3, max_length=120)
    senha: str = Field(min_length=1)


class TokenSaida(BaseModel):
    access_token: str
    token_type: str
    perfil: str
    aluno_id: Optional[int]


class UsuarioEntrada(BaseModel):
    email: str = Field(min_length=3, max_length=120)
    senha: str = Field(min_length=6)
    perfil: Literal["professor", "aluno"]
    aluno_id: Optional[int] = None


class UsuarioSaida(BaseModel):
    id: int
    email: str
    perfil: str
    aluno_id: Optional[int]
```
e no topo: `from typing import Literal, Optional`.

- [ ] **Step 4: auth.py**
```python
"""AUTENTICACAO: senha com bcrypt, token JWT e as 'portas' (dependencias) das rotas."""

import datetime
import os

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import db

esquema = HTTPBearer(auto_error=False)  # auto_error=False: quem responde 401 somos nos


def gerar_hash(senha):
    return bcrypt.hashpw(senha.encode(), bcrypt.gensalt()).decode()


def senha_confere(senha, senha_hash):
    return bcrypt.checkpw(senha.encode(), senha_hash.encode())


def criar_token(usuario):
    validade = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)
    return jwt.encode({"sub": str(usuario["id"]), "exp": validade}, os.environ["SECRET_KEY"], algorithm="HS256")


def _nao_autenticado():
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Não autenticado",
        headers={"WWW-Authenticate": "Bearer"},
    )


def usuario_atual(credenciais: HTTPAuthorizationCredentials = Depends(esquema)):
    if credenciais is None:
        raise _nao_autenticado()
    try:
        dados = jwt.decode(credenciais.credentials, os.environ["SECRET_KEY"], algorithms=["HS256"])
        usuario = db.buscar_usuario(int(dados["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise _nao_autenticado()
    if usuario is None:
        raise _nao_autenticado()
    return usuario


def exige_professor(usuario=Depends(usuario_atual)):
    if usuario["perfil"] != "professor":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso restrito ao professor")
    return usuario


def pode_ver_aluno(aluno_id: int, usuario=Depends(usuario_atual)):
    # professor vê qualquer aluno; aluno só a si mesmo
    if usuario["perfil"] == "professor" or usuario["aluno_id"] == aluno_id:
        return usuario
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Você só pode ver os seus próprios dados")
```

- [ ] **Step 5: routers/auth.py** (e criar `routers/__init__.py` vazio)
```python
from fastapi import APIRouter, Depends, HTTPException, status
from psycopg2.errors import ForeignKeyViolation, UniqueViolation

import auth
import db
from schemas import LoginEntrada, TokenSaida, UsuarioEntrada, UsuarioSaida

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=TokenSaida)
def login(dados: LoginEntrada):
    usuario = db.buscar_usuario_por_email(dados.email)
    if usuario is None or not auth.senha_confere(dados.senha, usuario["senha_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="E-mail ou senha incorretos")
    return {
        "access_token": auth.criar_token(usuario),
        "token_type": "bearer",
        "perfil": usuario["perfil"],
        "aluno_id": usuario["aluno_id"],
    }


@router.get("/auth/me", response_model=UsuarioSaida)
def quem_sou_eu(usuario=Depends(auth.usuario_atual)):
    return usuario


@router.post(
    "/usuarios", response_model=UsuarioSaida, status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth.exige_professor)],
)
def criar_usuario(dados: UsuarioEntrada):
    if dados.perfil == "aluno" and dados.aluno_id is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Usuário aluno precisa de aluno_id")
    try:
        return db.inserir_usuario(dados.email, auth.gerar_hash(dados.senha), dados.perfil, dados.aluno_id)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail ou aluno já possuem login")
    except ForeignKeyViolation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
```

- [ ] **Step 6: main.py — proteger as rotas e ligar CORS/routers**

Substituir os imports e o início, e ajustar cada decorator (corpo das funções NÃO muda):
```python
import os
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from psycopg2.errors import UniqueViolation

import auth
import db
from routers import auth as rota_auth
from schemas import AlunoEntrada, AlunoAtualizacao, AlunoSaida, DisciplinaEntrada, DisciplinaSaida

app = FastAPI(title="Gestão de Alunos")

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(rota_auth.router)

professor = [Depends(auth.exige_professor)]
```
Decorators (trocar o que existe):
- `@app.post("/alunos", ..., dependencies=professor)`
- `@app.get("/alunos", ..., dependencies=professor)`
- `@app.get("/alunos/{aluno_id}", ..., dependencies=[Depends(auth.pode_ver_aluno)])`
- `@app.patch("/alunos/{aluno_id}", ..., dependencies=professor)` e `@app.delete("/alunos/{aluno_id}", ..., dependencies=professor)`
- `@app.post("/disciplinas", ..., dependencies=professor)` e `@app.delete("/disciplinas/{disciplina_id}", ..., dependencies=professor)`
- `@app.get("/disciplinas", ..., dependencies=[Depends(auth.usuario_atual)])`
- `@app.post("/alunos/{aluno_id}/matricular/{disciplina_id}", ..., dependencies=professor)`
- `@app.get("/alunos/{aluno_id}/disciplinas", ..., dependencies=[Depends(auth.pode_ver_aluno)])`
`GET /` continua sem dependência.

- [ ] **Step 7:** Run `venv\Scripts\python -m pytest -v` — Expected: tudo PASS.

- [ ] **Step 8: Commit**
```bash
git add auth.py routers schemas.py main.py tests
git commit -m "Adiciona login JWT, rotas protegidas por Bearer e CORS"
```

---

### Task 4: Paginação e busca (alunos, disciplinas) + alunos da disciplina

**Files:**
- Modify: `db.py` (`listar_alunos`, `listar_disciplinas`, novas), `schemas.py`, `main.py` (rotas GET /alunos e GET /disciplinas)
- Create: `tests/test_paginacao.py`

**Interfaces:**
- Consumes: `consultar` (Task 1), `auth.exige_professor`, `auth.usuario_atual`.
- Produces: `db.listar_paginado(tabela, condicoes, valores, ordem, pagina, tamanho)` → `{"itens","total","pagina","tamanho"}`; `db.listar_alunos(idade_minima=None, media_minima=None, q=None, pagina=1, tamanho=10)` e `db.listar_disciplinas(q=None, pagina=1, tamanho=10)` devolvem esse formato; `db.alunos_da_disciplina(disciplina_id)`; schema `Pagina[T]`. `GET /alunos` e `GET /disciplinas` aceitam `pagina>=1`, `tamanho` 1..100 (padrão 10) e `q`. Nova rota `GET /disciplinas/{id}/alunos` (professor) → `List[AlunoSaida]` (404 se disciplina não existe).

- [ ] **Step 1: Testes que falham** — `tests/test_paginacao.py`:
```python
import db


def _criar_alunos(n):
    for i in range(1, n + 1):
        db.inserir_aluno(f"Aluno {i:02d}", 18 + i, f"M{i:03d}", i % 11)


def test_paginas_e_alem_do_fim(cliente, prof):
    _criar_alunos(12)
    p2 = cliente.get("/alunos?pagina=2&tamanho=5", headers=prof).json()
    assert [a["nome"] for a in p2["itens"]] == ["Aluno 06", "Aluno 07", "Aluno 08", "Aluno 09", "Aluno 10"]
    assert p2["total"] == 12 and p2["pagina"] == 2 and p2["tamanho"] == 5
    assert len(cliente.get("/alunos?pagina=3&tamanho=5", headers=prof).json()["itens"]) == 2
    alem = cliente.get("/alunos?pagina=4&tamanho=5", headers=prof).json()
    assert alem["itens"] == [] and alem["total"] == 12


def test_parametros_invalidos_422(cliente, prof):
    assert cliente.get("/alunos?tamanho=0", headers=prof).status_code == 422
    assert cliente.get("/alunos?pagina=0", headers=prof).status_code == 422
    assert cliente.get("/alunos?tamanho=101", headers=prof).status_code == 422
    assert cliente.get("/alunos?tamanho=100", headers=prof).status_code == 200


def test_busca_por_nome_ou_matricula_e_filtros(cliente, prof):
    _criar_alunos(12)
    por_nome = cliente.get("/alunos?q=aluno 03", headers=prof).json()
    assert por_nome["total"] == 1 and por_nome["itens"][0]["matricula"] == "M003"
    por_matricula = cliente.get("/alunos?q=m010", headers=prof).json()
    assert por_matricula["total"] == 1 and por_matricula["itens"][0]["nome"] == "Aluno 10"
    combinado = cliente.get("/alunos?idade_minima=28&q=aluno", headers=prof).json()
    assert combinado["total"] == 3  # idades 28, 29, 30
    assert cliente.get("/alunos?q=zzz", headers=prof).json() == {"itens": [], "total": 0, "pagina": 1, "tamanho": 10}


def test_disciplinas_paginadas_com_busca(cliente, prof):
    for nome in ["Python", "Java", "Banco de Dados", "Pyramid"]:
        db.inserir_disciplina(nome, 40)
    todas = cliente.get("/disciplinas", headers=prof).json()
    assert todas["total"] == 4 and len(todas["itens"]) == 4
    assert cliente.get("/disciplinas?q=py&tamanho=1", headers=prof).json()["total"] == 2
    assert len(cliente.get("/disciplinas?q=py&tamanho=1", headers=prof).json()["itens"]) == 1


def test_alunos_da_disciplina(cliente, prof, criar_aluno_logado):
    d = db.inserir_disciplina("Python", 40)
    ana, headers_ana = criar_aluno_logado()
    db.inserir_aluno("Bia", 21, "2", 0)
    db.matricular(ana["id"], d["id"])
    r = cliente.get(f"/disciplinas/{d['id']}/alunos", headers=prof)
    assert [a["nome"] for a in r.json()] == ["Ana"]
    assert cliente.get("/disciplinas/999/alunos", headers=prof).status_code == 404
    assert cliente.get(f"/disciplinas/{d['id']}/alunos", headers=headers_ana).status_code == 403
```

- [ ] **Step 2:** Run `venv\Scripts\python -m pytest tests/test_paginacao.py -v` — Expected: FAIL.

- [ ] **Step 3: schemas.py** — acrescentar:
```python
from typing import Generic, List, TypeVar  # (juntar ao import de typing do topo)

T = TypeVar("T")


class Pagina(BaseModel, Generic[T]):
    itens: List[T]
    total: int
    pagina: int
    tamanho: int
```

- [ ] **Step 4: db.py** — substituir `listar_alunos` e `listar_disciplinas`, acrescentar helper e `alunos_da_disciplina`:
```python
def listar_paginado(tabela, condicoes, valores, ordem, pagina, tamanho):
    # tabela e ordem sao constantes internas (nunca vem do cliente)
    onde = (" WHERE " + " AND ".join(condicoes)) if condicoes else ""
    total = consultar(f"SELECT COUNT(*) AS n FROM {tabela}{onde}", valores, um=True)["n"]
    itens = consultar(
        f"SELECT * FROM {tabela}{onde} ORDER BY {ordem} LIMIT %s OFFSET %s",
        list(valores) + [tamanho, (pagina - 1) * tamanho],
    )
    return {"itens": itens, "total": total, "pagina": pagina, "tamanho": tamanho}


def listar_alunos(idade_minima=None, media_minima=None, q=None, pagina=1, tamanho=10):
    condicoes = []
    valores = []
    if idade_minima is not None:
        condicoes.append("idade >= %s")
        valores.append(idade_minima)
    if media_minima is not None:
        condicoes.append("media >= %s")
        valores.append(media_minima)
    if q is not None:
        condicoes.append("(nome ILIKE %s OR matricula ILIKE %s)")
        valores += [f"%{q}%", f"%{q}%"]
    return listar_paginado("alunos", condicoes, valores, "id", pagina, tamanho)


def listar_disciplinas(q=None, pagina=1, tamanho=10):
    condicoes = []
    valores = []
    if q is not None:
        condicoes.append("nome ILIKE %s")
        valores.append(f"%{q}%")
    return listar_paginado("disciplinas", condicoes, valores, "id", pagina, tamanho)


def alunos_da_disciplina(disciplina_id):
    return consultar(
        """
        SELECT alunos.* FROM alunos
        JOIN matriculas ON matriculas.aluno_id = alunos.id
        WHERE matriculas.disciplina_id = %s
        ORDER BY alunos.id
        """,
        (disciplina_id,),
    )
```
(Remover as versões antigas de `listar_alunos` e `listar_disciplinas`.)

- [ ] **Step 5: main.py** — trocar as três rotas:
```python
from fastapi import Query  # juntar ao import do fastapi
from schemas import Pagina  # juntar ao import de schemas


@app.get("/alunos", response_model=Pagina[AlunoSaida], dependencies=professor)
def listar_alunos(
    idade_minima: Optional[int] = None,
    media_minima: Optional[float] = None,
    q: Optional[str] = None,
    pagina: int = Query(1, ge=1),
    tamanho: int = Query(10, ge=1, le=100),
):
    return db.listar_alunos(idade_minima, media_minima, q, pagina, tamanho)


@app.get("/disciplinas", response_model=Pagina[DisciplinaSaida], dependencies=[Depends(auth.usuario_atual)])
def listar_disciplinas(q: Optional[str] = None, pagina: int = Query(1, ge=1), tamanho: int = Query(10, ge=1, le=100)):
    return db.listar_disciplinas(q, pagina, tamanho)


@app.get("/disciplinas/{disciplina_id}/alunos", response_model=List[AlunoSaida], dependencies=professor)
def alunos_da_disciplina(disciplina_id: int):
    if db.buscar_disciplina(disciplina_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")
    return db.alunos_da_disciplina(disciplina_id)
```

- [ ] **Step 6:** Run `venv\Scripts\python -m pytest -v` — Expected: tudo PASS (os testes da Task 3 que fazem `GET /alunos` e `/disciplinas` continuam 200).

- [ ] **Step 7: Commit**
```bash
git add db.py schemas.py main.py tests
git commit -m "Adiciona paginacao e busca em alunos e disciplinas"
```

---

### Task 5: Avaliações, notas e boletim

**Files:**
- Create: `regras.py`, `routers/avaliacoes.py`, `tests/test_regras.py`, `tests/test_notas.py`
- Modify: `db.py` (fim), `schemas.py`, `main.py` (incluir router)

**Interfaces:**
- Produces (regras.py): `media_ponderada(pares)` (`[(valor, peso)]` → float|None); `media_simples(valores)` (ignora `None`; vazio → None); `percentual(presentes, aulas)` (aulas==0 → None); `montar_boletim(linhas)` (linhas = resultado de `db.linhas_boletim`) → lista de `{"disciplina":{id,nome,carga_horaria},"notas":[{"avaliacao":{id,disciplina_id,nome,peso},"valor"}],"media","parcial"}`.
- Produces (db.py): `inserir_avaliacao(disciplina_id, nome, peso)`, `listar_avaliacoes(disciplina_id)`, `buscar_avaliacao(avaliacao_id)`, `soma_pesos(disciplina_id)->int`, `aluno_matriculado(aluno_id, disciplina_id)->bool`, `lancar_nota(avaliacao_id, aluno_id, valor)` (upsert), `avaliacao_tem_notas(avaliacao_id)->bool`, `excluir_avaliacao(avaliacao_id)->bool`, `linhas_boletim(aluno_id)`, `avaliacoes_pendentes()`.
- Produces (rotas): `POST /disciplinas/{id}/avaliacoes` (prof, 201; 404; 409 se soma > 100), `GET /disciplinas/{id}/avaliacoes` (usuário logado; 404 se disciplina inexistente), `DELETE /avaliacoes/{id}` (prof; 204/404/409 se tem nota), `PUT /avaliacoes/{avaliacao_id}/notas/{aluno_id}` body `{"valor"}` (prof; 204; 404 avaliação/aluno; 409 não matriculado; 422 fora de 0..10), `GET /alunos/{id}/boletim` (`pode_ver_aluno`; 404 se aluno não existe) → `List[BoletimDaMateria]`, `GET /avaliacoes/pendentes` (prof) → `List[AvaliacaoPendente]`.

- [ ] **Step 1: Testes que falham**

`tests/test_regras.py`:
```python
import regras


def test_media_ponderada():
    assert regras.media_ponderada([]) is None
    assert regras.media_ponderada([(10, 40)]) == 10
    assert regras.media_ponderada([(10, 40), (5, 60)]) == 7.0


def test_media_simples_ignora_none():
    assert regras.media_simples([]) is None
    assert regras.media_simples([None, None]) is None
    assert regras.media_simples([8, None, 6]) == 7


def test_percentual():
    assert regras.percentual(0, 0) is None
    assert regras.percentual(1, 2) == 50
    assert regras.percentual(0, 4) == 0


def test_aprovado():
    assert regras.aprovado(6, 75) is True
    assert regras.aprovado(5.9, 100) is False
    assert regras.aprovado(10, 74.9) is False
    assert regras.aprovado(None, 100) is None
    assert regras.aprovado(7, None) is None


def test_montar_boletim_parcial_e_disciplina_sem_avaliacao():
    linhas = [
        {"d_id": 1, "d_nome": "Py", "carga_horaria": 40, "a_id": 1, "a_nome": "P1", "peso": 40, "valor": 10.0},
        {"d_id": 1, "d_nome": "Py", "carga_horaria": 40, "a_id": 2, "a_nome": "P2", "peso": 60, "valor": None},
        {"d_id": 2, "d_nome": "Java", "carga_horaria": 30, "a_id": None, "a_nome": None, "peso": None, "valor": None},
    ]
    py, java = regras.montar_boletim(linhas)
    assert py["media"] == 10 and py["parcial"] is True and len(py["notas"]) == 2
    assert java["media"] is None and java["parcial"] is False and java["notas"] == []
```

`tests/test_notas.py`:
```python
import db


def _cenario():
    d = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], d["id"])
    return aluno, d


def _avaliacao(cliente, prof, d, nome="P1", peso=40):
    return cliente.post(f"/disciplinas/{d['id']}/avaliacoes", json={"nome": nome, "peso": peso}, headers=prof)


def test_criar_e_listar_avaliacoes(cliente, prof):
    _, d = _cenario()
    r = _avaliacao(cliente, prof, d)
    assert r.status_code == 201
    assert r.json()["nome"] == "P1" and r.json()["peso"] == 40 and r.json()["disciplina_id"] == d["id"]
    assert len(cliente.get(f"/disciplinas/{d['id']}/avaliacoes", headers=prof).json()) == 1
    assert cliente.get("/disciplinas/999/avaliacoes", headers=prof).status_code == 404
    assert cliente.post("/disciplinas/999/avaliacoes", json={"nome": "P", "peso": 10}, headers=prof).status_code == 404


def test_soma_de_pesos_aceita_100_e_recusa_101(cliente, prof):
    _, d = _cenario()
    assert _avaliacao(cliente, prof, d, "P1", 60).status_code == 201
    assert _avaliacao(cliente, prof, d, "P2", 40).status_code == 201  # soma exata = 100
    r = _avaliacao(cliente, prof, d, "P3", 1)
    assert r.status_code == 409 and "100" in r.json()["detail"]


def test_lancar_nota_atualiza_sem_duplicar(cliente, prof):
    aluno, d = _cenario()
    av = _avaliacao(cliente, prof, d).json()
    url = f"/avaliacoes/{av['id']}/notas/{aluno['id']}"
    assert cliente.put(url, json={"valor": 7}, headers=prof).status_code == 204
    assert cliente.put(url, json={"valor": 9.5}, headers=prof).status_code == 204
    notas = cliente.get(f"/alunos/{aluno['id']}/boletim", headers=prof).json()[0]["notas"]
    assert len(notas) == 1 and notas[0]["valor"] == 9.5


def test_nota_fora_da_faixa_422_e_limites_ok(cliente, prof):
    aluno, d = _cenario()
    av = _avaliacao(cliente, prof, d).json()
    url = f"/avaliacoes/{av['id']}/notas/{aluno['id']}"
    assert cliente.put(url, json={"valor": 10.01}, headers=prof).status_code == 422
    assert cliente.put(url, json={"valor": -0.1}, headers=prof).status_code == 422
    assert cliente.put(url, json={"valor": 10}, headers=prof).status_code == 204
    assert cliente.put(url, json={"valor": 0}, headers=prof).status_code == 204


def test_nota_nao_matriculado_409_e_ids_inexistentes_404(cliente, prof):
    aluno, d = _cenario()
    fora = db.inserir_aluno("Bia", 21, "2", 0)
    av = _avaliacao(cliente, prof, d).json()
    assert cliente.put(f"/avaliacoes/{av['id']}/notas/{fora['id']}", json={"valor": 5}, headers=prof).status_code == 409
    assert cliente.put(f"/avaliacoes/999/notas/{aluno['id']}", json={"valor": 5}, headers=prof).status_code == 404
    assert cliente.put(f"/avaliacoes/{av['id']}/notas/999", json={"valor": 5}, headers=prof).status_code == 404
    assert cliente.put(f"/avaliacoes/{av['id']}/notas/{aluno['id']}", json={"valor": 5}, headers=prof).status_code == 204


def test_excluir_avaliacao_com_nota_409_sem_nota_204(cliente, prof):
    aluno, d = _cenario()
    com_nota = _avaliacao(cliente, prof, d, "P1", 40).json()
    sem_nota = _avaliacao(cliente, prof, d, "P2", 40).json()
    cliente.put(f"/avaliacoes/{com_nota['id']}/notas/{aluno['id']}", json={"valor": 5}, headers=prof)
    assert cliente.delete(f"/avaliacoes/{com_nota['id']}", headers=prof).status_code == 409
    assert cliente.delete(f"/avaliacoes/{sem_nota['id']}", headers=prof).status_code == 204
    assert cliente.delete(f"/avaliacoes/{sem_nota['id']}", headers=prof).status_code == 404


def test_boletim_media_ponderada_e_parcial(cliente, prof):
    aluno, d = _cenario()
    p1 = _avaliacao(cliente, prof, d, "P1", 40).json()
    p2 = _avaliacao(cliente, prof, d, "P2", 60).json()
    cliente.put(f"/avaliacoes/{p1['id']}/notas/{aluno['id']}", json={"valor": 10}, headers=prof)
    materia = cliente.get(f"/alunos/{aluno['id']}/boletim", headers=prof).json()[0]
    assert materia["disciplina"]["nome"] == "Python"
    assert materia["media"] == 10 and materia["parcial"] is True
    assert [n["valor"] for n in materia["notas"]] == [10, None]
    cliente.put(f"/avaliacoes/{p2['id']}/notas/{aluno['id']}", json={"valor": 5}, headers=prof)
    materia = cliente.get(f"/alunos/{aluno['id']}/boletim", headers=prof).json()[0]
    assert materia["media"] == 7.0 and materia["parcial"] is False


def test_boletim_vazio_e_404(cliente, prof):
    sem_matricula = db.inserir_aluno("Zed", 20, "9", 0)
    assert cliente.get(f"/alunos/{sem_matricula['id']}/boletim", headers=prof).json() == []
    assert cliente.get("/alunos/999/boletim", headers=prof).status_code == 404


def test_permissoes_do_boletim_e_das_notas(cliente, prof, criar_aluno_logado):
    ana, headers_ana = criar_aluno_logado()
    bia = db.inserir_aluno("Bia", 21, "2", 0)
    d = db.inserir_disciplina("Python", 40)
    db.matricular(ana["id"], d["id"])
    av = _avaliacao(cliente, prof, d).json()
    assert cliente.get(f"/alunos/{ana['id']}/boletim", headers=headers_ana).status_code == 200
    assert cliente.get(f"/alunos/{bia['id']}/boletim", headers=headers_ana).status_code == 403
    assert cliente.put(f"/avaliacoes/{av['id']}/notas/{ana['id']}", json={"valor": 5}, headers=headers_ana).status_code == 403
    assert cliente.post(f"/disciplinas/{d['id']}/avaliacoes", json={"nome": "X", "peso": 10}, headers=headers_ana).status_code == 403
    assert cliente.get(f"/disciplinas/{d['id']}/avaliacoes", headers=headers_ana).status_code == 200


def test_avaliacoes_pendentes(cliente, prof):
    aluno, d = _cenario()
    p1 = _avaliacao(cliente, prof, d, "P1", 40).json()
    _avaliacao(cliente, prof, d, "P2", 40)
    cliente.put(f"/avaliacoes/{p1['id']}/notas/{aluno['id']}", json={"valor": 5}, headers=prof)
    pendentes = cliente.get("/avaliacoes/pendentes", headers=prof).json()
    assert [p["avaliacao"]["nome"] for p in pendentes] == ["P2"]
    assert pendentes[0]["disciplina"]["nome"] == "Python"
```

- [ ] **Step 2:** Run `venv\Scripts\python -m pytest tests/test_regras.py tests/test_notas.py -v` — Expected: FAIL.

- [ ] **Step 3: regras.py**
```python
"""REGRAS PURAS (sem banco, sem HTTP): contas de media, frequencia e situacao."""


def media_ponderada(pares):
    # pares = [(valor, peso), ...] so das notas ja lancadas
    if not pares:
        return None
    return sum(valor * peso for valor, peso in pares) / sum(peso for _, peso in pares)


def media_simples(valores):
    validos = [v for v in valores if v is not None]
    if not validos:
        return None
    return sum(validos) / len(validos)


def percentual(presentes, aulas):
    if aulas == 0:
        return None
    return presentes / aulas * 100


def aprovado(media_geral, frequencia_geral):
    if media_geral is None or frequencia_geral is None:
        return None
    return media_geral >= 6 and frequencia_geral >= 75


def montar_boletim(linhas):
    # linhas vem do JOIN matriculas x avaliacoes x notas, ordenado por disciplina
    materias = {}
    for linha in linhas:
        materia = materias.setdefault(linha["d_id"], {
            "disciplina": {"id": linha["d_id"], "nome": linha["d_nome"], "carga_horaria": linha["carga_horaria"]},
            "notas": [],
        })
        if linha["a_id"] is not None:
            materia["notas"].append({
                "avaliacao": {"id": linha["a_id"], "disciplina_id": linha["d_id"], "nome": linha["a_nome"], "peso": linha["peso"]},
                "valor": linha["valor"],
            })

    for materia in materias.values():
        lancadas = [(n["valor"], n["avaliacao"]["peso"]) for n in materia["notas"] if n["valor"] is not None]
        materia["media"] = media_ponderada(lancadas)
        materia["parcial"] = 0 < len(lancadas) < len(materia["notas"])
    return list(materias.values())
```

- [ ] **Step 4: db.py — fim do arquivo**
```python
# --------------------------------------------------------------------------
# AVALIACOES E NOTAS
# --------------------------------------------------------------------------

def inserir_avaliacao(disciplina_id, nome, peso):
    return executar_retornando(
        "INSERT INTO avaliacoes (disciplina_id, nome, peso) VALUES (%s, %s, %s) RETURNING *",
        (disciplina_id, nome, peso),
    )


def listar_avaliacoes(disciplina_id):
    return consultar("SELECT * FROM avaliacoes WHERE disciplina_id = %s ORDER BY id", (disciplina_id,))


def buscar_avaliacao(avaliacao_id):
    return consultar("SELECT * FROM avaliacoes WHERE id = %s", (avaliacao_id,), um=True)


def soma_pesos(disciplina_id):
    linha = consultar("SELECT COALESCE(SUM(peso), 0) AS soma FROM avaliacoes WHERE disciplina_id = %s", (disciplina_id,), um=True)
    return int(linha["soma"])


def aluno_matriculado(aluno_id, disciplina_id):
    linha = consultar(
        "SELECT 1 AS ok FROM matriculas WHERE aluno_id = %s AND disciplina_id = %s", (aluno_id, disciplina_id), um=True
    )
    return linha is not None


def lancar_nota(avaliacao_id, aluno_id, valor):
    executar(
        """
        INSERT INTO notas (avaliacao_id, aluno_id, valor) VALUES (%s, %s, %s)
        ON CONFLICT (avaliacao_id, aluno_id) DO UPDATE SET valor = EXCLUDED.valor
        """,
        (avaliacao_id, aluno_id, valor),
    )


def avaliacao_tem_notas(avaliacao_id):
    return consultar("SELECT 1 AS ok FROM notas WHERE avaliacao_id = %s LIMIT 1", (avaliacao_id,), um=True) is not None


def excluir_avaliacao(avaliacao_id):
    return executar("DELETE FROM avaliacoes WHERE id = %s", (avaliacao_id,)) > 0


def linhas_boletim(aluno_id):
    return consultar(
        """
        SELECT d.id AS d_id, d.nome AS d_nome, d.carga_horaria,
               a.id AS a_id, a.nome AS a_nome, a.peso, n.valor::float AS valor
        FROM matriculas m
        JOIN disciplinas d ON d.id = m.disciplina_id
        LEFT JOIN avaliacoes a ON a.disciplina_id = d.id
        LEFT JOIN notas n ON n.avaliacao_id = a.id AND n.aluno_id = m.aluno_id
        WHERE m.aluno_id = %s
        ORDER BY d.id, a.id
        """,
        (aluno_id,),
    )


def avaliacoes_pendentes():
    return consultar(
        """
        SELECT d.id AS d_id, d.nome AS d_nome, d.carga_horaria, a.id AS a_id, a.nome AS a_nome, a.peso
        FROM avaliacoes a
        JOIN disciplinas d ON d.id = a.disciplina_id
        WHERE NOT EXISTS (SELECT 1 FROM notas n WHERE n.avaliacao_id = a.id)
        ORDER BY d.id, a.id
        """
    )
```

- [ ] **Step 5: schemas.py — acrescentar**
```python
# --------------------------------------------------------------------------
# AVALIACOES, NOTAS E BOLETIM
# --------------------------------------------------------------------------

class AvaliacaoEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=100)
    peso: int = Field(gt=0, le=100)


class AvaliacaoSaida(BaseModel):
    id: int
    disciplina_id: int
    nome: str
    peso: int


class NotaEntrada(BaseModel):
    valor: float = Field(ge=0, le=10)


class NotaDaMateria(BaseModel):
    avaliacao: AvaliacaoSaida
    valor: Optional[float]


class BoletimDaMateria(BaseModel):
    disciplina: DisciplinaSaida
    notas: List[NotaDaMateria]
    media: Optional[float]
    parcial: bool


class AvaliacaoPendente(BaseModel):
    disciplina: DisciplinaSaida
    avaliacao: AvaliacaoSaida
```

- [ ] **Step 6: routers/avaliacoes.py**
```python
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status

import auth
import db
import regras
from schemas import (
    AvaliacaoEntrada, AvaliacaoPendente, AvaliacaoSaida, BoletimDaMateria, NotaEntrada,
)

router = APIRouter(tags=["notas"])
professor = [Depends(auth.exige_professor)]


def _nao_encontrado(texto):
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=texto)


@router.post(
    "/disciplinas/{disciplina_id}/avaliacoes", response_model=AvaliacaoSaida,
    status_code=status.HTTP_201_CREATED, dependencies=professor,
)
def criar_avaliacao(disciplina_id: int, dados: AvaliacaoEntrada):
    if db.buscar_disciplina(disciplina_id) is None:
        raise _nao_encontrado("Disciplina não encontrada")
    soma = db.soma_pesos(disciplina_id)
    if soma + dados.peso > 100:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A soma dos pesos não pode passar de 100 (já soma {soma})",
        )
    return db.inserir_avaliacao(disciplina_id, dados.nome, dados.peso)


@router.get(
    "/disciplinas/{disciplina_id}/avaliacoes", response_model=List[AvaliacaoSaida],
    dependencies=[Depends(auth.usuario_atual)],
)
def listar_avaliacoes(disciplina_id: int):
    if db.buscar_disciplina(disciplina_id) is None:
        raise _nao_encontrado("Disciplina não encontrada")
    return db.listar_avaliacoes(disciplina_id)


@router.delete("/avaliacoes/{avaliacao_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def excluir_avaliacao(avaliacao_id: int):
    if db.buscar_avaliacao(avaliacao_id) is None:
        raise _nao_encontrado("Avaliação não encontrada")
    if db.avaliacao_tem_notas(avaliacao_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Não é possível excluir: já existem notas lançadas nessa avaliação",
        )
    db.excluir_avaliacao(avaliacao_id)


@router.put("/avaliacoes/{avaliacao_id}/notas/{aluno_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def lancar_nota(avaliacao_id: int, aluno_id: int, dados: NotaEntrada):
    avaliacao = db.buscar_avaliacao(avaliacao_id)
    if avaliacao is None:
        raise _nao_encontrado("Avaliação não encontrada")
    if db.buscar_aluno(aluno_id) is None:
        raise _nao_encontrado("Aluno não encontrado")
    if not db.aluno_matriculado(aluno_id, avaliacao["disciplina_id"]):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="O aluno não está matriculado nessa disciplina")
    db.lancar_nota(avaliacao_id, aluno_id, dados.valor)


@router.get("/alunos/{aluno_id}/boletim", response_model=List[BoletimDaMateria], dependencies=[Depends(auth.pode_ver_aluno)])
def boletim(aluno_id: int):
    if db.buscar_aluno(aluno_id) is None:
        raise _nao_encontrado("Aluno não encontrado")
    return regras.montar_boletim(db.linhas_boletim(aluno_id))


@router.get("/avaliacoes/pendentes", response_model=List[AvaliacaoPendente], dependencies=professor)
def avaliacoes_pendentes():
    return [
        {
            "disciplina": {"id": l["d_id"], "nome": l["d_nome"], "carga_horaria": l["carga_horaria"]},
            "avaliacao": {"id": l["a_id"], "disciplina_id": l["d_id"], "nome": l["a_nome"], "peso": l["peso"]},
        }
        for l in db.avaliacoes_pendentes()
    ]
```
(`Response` não é usado: remover do import se o linter reclamar.) Em `main.py`: `from routers import auth as rota_auth, avaliacoes as rota_avaliacoes` e `app.include_router(rota_avaliacoes.router)`.

- [ ] **Step 7:** Run `venv\Scripts\python -m pytest -v` — Expected: tudo PASS.

- [ ] **Step 8: Commit**
```bash
git add regras.py routers db.py schemas.py main.py tests
git commit -m "Adiciona avaliacoes, notas e boletim"
```

---

### Task 6: Frequência (chamada, aulas, percentuais)

**Files:**
- Create: `routers/frequencia.py`, `tests/test_frequencia.py`
- Modify: `db.py` (fim), `schemas.py`, `main.py` (incluir router)

**Interfaces:**
- Consumes: `regras.percentual`, `db.buscar_disciplina`, `db.buscar_aluno`, `auth.*`.
- Produces (db.py): `registrar_chamada(disciplina_id, data, presencas)` (transação única; presencas = lista de `{"aluno_id","presente"}`; `ForeignKeyViolation` se aluno não existe, sem gravar nada); `listar_aulas(disciplina_id)`; `presencas_do_dia(disciplina_id, data)` → linhas `{aluno_id, presente}`; `frequencia_da_turma(disciplina_id)` → linhas com colunas de aluno + `aulas`, `presentes`; `linhas_frequencia_aluno(aluno_id)` → linhas `{d_id, d_nome, carga_horaria, aulas, presentes}`.
- Produces (rotas): `PUT /disciplinas/{id}/chamada` body `{"data":"YYYY-MM-DD","presencas":[{"aluno_id","presente"}]}` (prof; 204; 404 disciplina/aluno), `GET /disciplinas/{id}/chamada?data=YYYY-MM-DD` (prof) → `[{"aluno_id","presente"}]`, `GET /disciplinas/{id}/aulas` (prof) → `[{"id","disciplina_id","data"}]`, `GET /disciplinas/{id}/frequencia` (prof) → `List[AlunoComFrequencia]`, `GET /alunos/{id}/frequencia` (`pode_ver_aluno`; 404) → `List[FrequenciaDaMateria]`.

- [ ] **Step 1: Testes que falham** — `tests/test_frequencia.py`:
```python
import db


def _cenario():
    d = db.inserir_disciplina("Python", 40)
    ana = db.inserir_aluno("Ana", 20, "1", 0)
    bia = db.inserir_aluno("Bia", 21, "2", 0)
    db.matricular(ana["id"], d["id"])
    db.matricular(bia["id"], d["id"])
    return d, ana, bia


def _chamada(cliente, prof, d, data, presencas):
    return cliente.put(f"/disciplinas/{d['id']}/chamada", json={"data": data, "presencas": presencas}, headers=prof)


def test_chamada_cria_aula_e_repetir_atualiza_sem_duplicar(cliente, prof):
    d, ana, bia = _cenario()
    assert _chamada(cliente, prof, d, "2026-10-01", [
        {"aluno_id": ana["id"], "presente": True}, {"aluno_id": bia["id"], "presente": False}]).status_code == 204
    assert _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": bia["id"], "presente": True}]).status_code == 204
    aulas = cliente.get(f"/disciplinas/{d['id']}/aulas", headers=prof).json()
    assert len(aulas) == 1 and aulas[0]["data"] == "2026-10-01"
    dia = cliente.get(f"/disciplinas/{d['id']}/chamada?data=2026-10-01", headers=prof).json()
    assert {p["aluno_id"]: p["presente"] for p in dia} == {ana["id"]: True, bia["id"]: True}
    assert cliente.get(f"/disciplinas/{d['id']}/chamada?data=2026-10-02", headers=prof).json() == []


def test_aluno_inexistente_na_chamada_404_e_nada_gravado(cliente, prof):
    d, ana, _ = _cenario()
    r = _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": ana["id"], "presente": True}, {"aluno_id": 999, "presente": True}])
    assert r.status_code == 404
    assert cliente.get(f"/disciplinas/{d['id']}/aulas", headers=prof).json() == []
    assert _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": ana["id"], "presente": True}]).status_code == 204


def test_disciplina_inexistente_404(cliente, prof):
    assert cliente.put("/disciplinas/999/chamada", json={"data": "2026-10-01", "presencas": []}, headers=prof).status_code == 404
    assert cliente.get("/disciplinas/999/aulas", headers=prof).status_code == 404
    assert cliente.get("/disciplinas/999/frequencia", headers=prof).status_code == 404


def test_frequencia_da_turma_e_do_aluno(cliente, prof):
    d, ana, bia = _cenario()
    turma = cliente.get(f"/disciplinas/{d['id']}/frequencia", headers=prof).json()
    assert [a["percentual"] for a in turma] == [None, None]  # sem aulas
    _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": ana["id"], "presente": True}, {"aluno_id": bia["id"], "presente": True}])
    _chamada(cliente, prof, d, "2026-10-02", [{"aluno_id": ana["id"], "presente": True}, {"aluno_id": bia["id"], "presente": False}])
    turma = {a["nome"]: a["percentual"] for a in cliente.get(f"/disciplinas/{d['id']}/frequencia", headers=prof).json()}
    assert turma == {"Ana": 100, "Bia": 50}
    freq = cliente.get(f"/alunos/{bia['id']}/frequencia", headers=prof).json()
    assert freq[0]["disciplina"]["nome"] == "Python" and freq[0]["percentual"] == 50
    assert cliente.get("/alunos/999/frequencia", headers=prof).status_code == 404


def test_ausencia_sem_registro_conta_como_falta(cliente, prof):
    d, ana, bia = _cenario()
    _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": ana["id"], "presente": True}])  # Bia nao entrou na chamada
    turma = {a["nome"]: a["percentual"] for a in cliente.get(f"/disciplinas/{d['id']}/frequencia", headers=prof).json()}
    assert turma == {"Ana": 100, "Bia": 0}


def test_permissoes_da_frequencia(cliente, prof, criar_aluno_logado):
    ana, headers_ana = criar_aluno_logado()
    bia = db.inserir_aluno("Bia", 21, "2", 0)
    d = db.inserir_disciplina("Python", 40)
    assert cliente.get(f"/alunos/{ana['id']}/frequencia", headers=headers_ana).status_code == 200
    assert cliente.get(f"/alunos/{bia['id']}/frequencia", headers=headers_ana).status_code == 403
    assert _chamada(cliente, headers_ana, d, "2026-10-01", []).status_code == 403
    assert _chamada(cliente, prof, d, "2026-10-01", []).status_code == 204
```
(Nota: em `test_permissoes_da_frequencia` o `_chamada` recebe os headers do aluno no lugar de `prof`; é proposital.)

- [ ] **Step 2:** Run `venv\Scripts\python -m pytest tests/test_frequencia.py -v` — Expected: FAIL.

- [ ] **Step 3: db.py — fim**
```python
# --------------------------------------------------------------------------
# FREQUENCIA (aulas e presencas)
# --------------------------------------------------------------------------

def registrar_chamada(disciplina_id, data, presencas):
    # uma transacao so: se algum aluno nao existir, nada e gravado
    conexao = conectar()
    try:
        cursor = conexao.cursor()
        cursor.execute(
            "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) ON CONFLICT (disciplina_id, data) DO NOTHING",
            (disciplina_id, data),
        )
        cursor.execute("SELECT id FROM aulas WHERE disciplina_id = %s AND data = %s", (disciplina_id, data))
        aula_id = cursor.fetchone()["id"]
        for item in presencas:
            cursor.execute(
                """
                INSERT INTO presencas (aula_id, aluno_id, presente) VALUES (%s, %s, %s)
                ON CONFLICT (aula_id, aluno_id) DO UPDATE SET presente = EXCLUDED.presente
                """,
                (aula_id, item["aluno_id"], item["presente"]),
            )
        conexao.commit()
    finally:
        conexao.close()


def listar_aulas(disciplina_id):
    return consultar("SELECT * FROM aulas WHERE disciplina_id = %s ORDER BY data", (disciplina_id,))


def presencas_do_dia(disciplina_id, data):
    return consultar(
        """
        SELECT p.aluno_id, p.presente FROM presencas p
        JOIN aulas a ON a.id = p.aula_id
        WHERE a.disciplina_id = %s AND a.data = %s
        ORDER BY p.aluno_id
        """,
        (disciplina_id, data),
    )


def frequencia_da_turma(disciplina_id):
    return consultar(
        """
        SELECT al.*,
               (SELECT COUNT(*) FROM aulas au WHERE au.disciplina_id = m.disciplina_id) AS aulas,
               (SELECT COUNT(*) FROM presencas p JOIN aulas au ON au.id = p.aula_id
                 WHERE au.disciplina_id = m.disciplina_id AND p.aluno_id = al.id AND p.presente) AS presentes
        FROM matriculas m
        JOIN alunos al ON al.id = m.aluno_id
        WHERE m.disciplina_id = %s
        ORDER BY al.id
        """,
        (disciplina_id,),
    )


def linhas_frequencia_aluno(aluno_id):
    return consultar(
        """
        SELECT d.id AS d_id, d.nome AS d_nome, d.carga_horaria,
               (SELECT COUNT(*) FROM aulas au WHERE au.disciplina_id = d.id) AS aulas,
               (SELECT COUNT(*) FROM presencas p JOIN aulas au ON au.id = p.aula_id
                 WHERE au.disciplina_id = d.id AND p.aluno_id = m.aluno_id AND p.presente) AS presentes
        FROM matriculas m
        JOIN disciplinas d ON d.id = m.disciplina_id
        WHERE m.aluno_id = %s
        ORDER BY d.id
        """,
        (aluno_id,),
    )
```

- [ ] **Step 4: schemas.py — acrescentar** (e `from datetime import date` no topo)
```python
# --------------------------------------------------------------------------
# FREQUENCIA
# --------------------------------------------------------------------------

class PresencaItem(BaseModel):
    aluno_id: int
    presente: bool


class ChamadaEntrada(BaseModel):
    data: date
    presencas: List[PresencaItem]


class AulaSaida(BaseModel):
    id: int
    disciplina_id: int
    data: date


class FrequenciaDaMateria(BaseModel):
    disciplina: DisciplinaSaida
    percentual: Optional[float]


class AlunoComFrequencia(AlunoSaida):
    percentual: Optional[float]
```

- [ ] **Step 5: routers/frequencia.py**
```python
from datetime import date
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg2.errors import ForeignKeyViolation

import auth
import db
import regras
from schemas import AlunoComFrequencia, AulaSaida, ChamadaEntrada, FrequenciaDaMateria, PresencaItem

router = APIRouter(tags=["frequencia"])
professor = [Depends(auth.exige_professor)]


def _exige_disciplina(disciplina_id):
    if db.buscar_disciplina(disciplina_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")


@router.put("/disciplinas/{disciplina_id}/chamada", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def registrar_chamada(disciplina_id: int, dados: ChamadaEntrada):
    _exige_disciplina(disciplina_id)
    try:
        db.registrar_chamada(disciplina_id, dados.data, [p.model_dump() for p in dados.presencas])
    except ForeignKeyViolation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")


@router.get("/disciplinas/{disciplina_id}/chamada", response_model=List[PresencaItem], dependencies=professor)
def chamada_do_dia(disciplina_id: int, data: date):
    _exige_disciplina(disciplina_id)
    return db.presencas_do_dia(disciplina_id, data)


@router.get("/disciplinas/{disciplina_id}/aulas", response_model=List[AulaSaida], dependencies=professor)
def aulas_da_disciplina(disciplina_id: int):
    _exige_disciplina(disciplina_id)
    return db.listar_aulas(disciplina_id)


@router.get("/disciplinas/{disciplina_id}/frequencia", response_model=List[AlunoComFrequencia], dependencies=professor)
def frequencia_da_turma(disciplina_id: int):
    _exige_disciplina(disciplina_id)
    turma = []
    for linha in db.frequencia_da_turma(disciplina_id):
        turma.append({**linha, "percentual": regras.percentual(linha["presentes"], linha["aulas"])})
    return turma


@router.get("/alunos/{aluno_id}/frequencia", response_model=List[FrequenciaDaMateria], dependencies=[Depends(auth.pode_ver_aluno)])
def frequencia_do_aluno(aluno_id: int):
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
    return [
        {
            "disciplina": {"id": l["d_id"], "nome": l["d_nome"], "carga_horaria": l["carga_horaria"]},
            "percentual": regras.percentual(l["presentes"], l["aulas"]),
        }
        for l in db.linhas_frequencia_aluno(aluno_id)
    ]
```
Em `main.py`: importar `frequencia as rota_frequencia` e `app.include_router(rota_frequencia.router)`.

- [ ] **Step 6:** Run `venv\Scripts\python -m pytest -v` — Expected: tudo PASS.

- [ ] **Step 7: Commit**
```bash
git add routers db.py schemas.py main.py tests
git commit -m "Adiciona chamada, aulas e frequencia"
```

---

### Task 7: Avisos

**Files:**
- Create: `routers/avisos.py`, `tests/test_avisos.py`
- Modify: `db.py` (fim), `schemas.py`, `main.py`

**Interfaces:**
- Produces (db.py): `inserir_aviso(titulo, mensagem, data)`, `listar_avisos(q=None, pagina=1, tamanho=10)` (formato paginado, mais recentes primeiro: `data DESC, id DESC`), `excluir_aviso(aviso_id)->bool`.
- Produces (rotas): `GET /avisos?q=&pagina=&tamanho=` (qualquer usuário logado) → `Pagina[AvisoSaida]`; `POST /avisos` (prof, 201); `DELETE /avisos/{id}` (prof; 204/404).
- Nota: `listar_paginado` (Task 4) ordena por uma coluna só; aqui a ordem é `"data DESC, id DESC"` (constante interna, passa).

- [ ] **Step 1: Testes que falham** — `tests/test_avisos.py`:
```python
def _criar(cliente, prof, titulo, data):
    return cliente.post("/avisos", json={"titulo": titulo, "mensagem": "texto", "data": data}, headers=prof)


def test_criar_listar_mais_recentes_primeiro(cliente, prof):
    assert _criar(cliente, prof, "Velho", "2026-09-01").status_code == 201
    _criar(cliente, prof, "Novo", "2026-10-01")
    corpo = cliente.get("/avisos", headers=prof).json()
    assert [a["titulo"] for a in corpo["itens"]] == ["Novo", "Velho"]
    assert corpo["total"] == 2 and corpo["itens"][0]["data"] == "2026-10-01"


def test_paginacao_e_busca_de_avisos(cliente, prof):
    for i in range(1, 6):
        _criar(cliente, prof, f"Aviso {i}", f"2026-10-0{i}")
    assert len(cliente.get("/avisos?tamanho=2&pagina=3", headers=prof).json()["itens"]) == 1
    assert cliente.get("/avisos?q=aviso 4", headers=prof).json()["total"] == 1


def test_aluno_le_mas_nao_cria_nem_apaga(cliente, prof, criar_aluno_logado):
    _, headers_ana = criar_aluno_logado()
    aviso = _criar(cliente, prof, "A", "2026-10-01").json()
    assert cliente.get("/avisos", headers=headers_ana).status_code == 200
    assert cliente.post("/avisos", json={"titulo": "x", "mensagem": "y", "data": "2026-10-01"}, headers=headers_ana).status_code == 403
    assert cliente.delete(f"/avisos/{aviso['id']}", headers=headers_ana).status_code == 403
    assert cliente.get("/avisos").status_code == 401


def test_excluir_aviso_204_e_depois_404(cliente, prof):
    aviso = _criar(cliente, prof, "A", "2026-10-01").json()
    assert cliente.delete(f"/avisos/{aviso['id']}", headers=prof).status_code == 204
    assert cliente.delete(f"/avisos/{aviso['id']}", headers=prof).status_code == 404


def test_aviso_invalido_422(cliente, prof):
    assert cliente.post("/avisos", json={"titulo": "", "mensagem": "y", "data": "2026-10-01"}, headers=prof).status_code == 422
    assert cliente.post("/avisos", json={"titulo": "x", "mensagem": "y", "data": "ontem"}, headers=prof).status_code == 422
    assert _criar(cliente, prof, "ok", "2026-10-01").status_code == 201
```

- [ ] **Step 2:** Run `venv\Scripts\python -m pytest tests/test_avisos.py -v` — Expected: FAIL.

- [ ] **Step 3: db.py — fim**
```python
# --------------------------------------------------------------------------
# AVISOS
# --------------------------------------------------------------------------

def inserir_aviso(titulo, mensagem, data):
    return executar_retornando(
        "INSERT INTO avisos (titulo, mensagem, data) VALUES (%s, %s, %s) RETURNING *",
        (titulo, mensagem, data),
    )


def listar_avisos(q=None, pagina=1, tamanho=10):
    condicoes = []
    valores = []
    if q is not None:
        condicoes.append("titulo ILIKE %s")
        valores.append(f"%{q}%")
    return listar_paginado("avisos", condicoes, valores, "data DESC, id DESC", pagina, tamanho)


def excluir_aviso(aviso_id):
    return executar("DELETE FROM avisos WHERE id = %s", (aviso_id,)) > 0
```

- [ ] **Step 4: schemas.py — acrescentar**
```python
class AvisoEntrada(BaseModel):
    titulo: str = Field(min_length=1, max_length=100)
    mensagem: str = Field(min_length=1)
    data: date


class AvisoSaida(AvisoEntrada):
    id: int
```

- [ ] **Step 5: routers/avisos.py**
```python
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

import auth
import db
from schemas import AvisoEntrada, AvisoSaida, Pagina

router = APIRouter(tags=["avisos"])


@router.get("/avisos", response_model=Pagina[AvisoSaida], dependencies=[Depends(auth.usuario_atual)])
def listar_avisos(q: Optional[str] = None, pagina: int = Query(1, ge=1), tamanho: int = Query(10, ge=1, le=100)):
    return db.listar_avisos(q, pagina, tamanho)


@router.post("/avisos", response_model=AvisoSaida, status_code=status.HTTP_201_CREATED, dependencies=[Depends(auth.exige_professor)])
def criar_aviso(dados: AvisoEntrada):
    return db.inserir_aviso(dados.titulo, dados.mensagem, dados.data)


@router.delete("/avisos/{aviso_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(auth.exige_professor)])
def excluir_aviso(aviso_id: int):
    if not db.excluir_aviso(aviso_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aviso não encontrado")
```
Em `main.py`: importar `avisos as rota_avisos` e `app.include_router(rota_avisos.router)`.

- [ ] **Step 6:** Run `venv\Scripts\python -m pytest -v` — Expected: tudo PASS.

- [ ] **Step 7: Commit**
```bash
git add routers db.py schemas.py main.py tests
git commit -m "Adiciona avisos"
```

---

### Task 8: Situação do aluno e dashboard

**Files:**
- Create: `routers/dashboard.py`, `tests/test_dashboard.py`
- Modify: `regras.py`, `db.py` (fim), `schemas.py`, `main.py`, `tests/test_regras.py`

**Interfaces:**
- Produces (regras.py): `resumo(medias, percentuais)` → `{"media_geral","frequencia_geral","aprovado"}` (`media_simples` das duas listas + `aprovado`); `montar_dashboard(alunos, medias_por_aluno, percentuais_por_aluno)` → `{"total_alunos","media_turma","frequencia_media","alunos_em_risco","ranking"}` (ranking = top 5 por `media_geral` desc só de quem tem média; risco = `aprovado is False`; cada item `{"id","nome","media_geral","frequencia_geral"}`).
- Produces (db.py): `todos_alunos_resumo()` → `[{id,nome}]`; `medias_por_aluno()` → `{aluno_id: [media_da_disciplina, ...]}` (só disciplinas com nota lançada); `percentuais_por_aluno()` → `{aluno_id: [percentual_ou_None, ...]}` (uma entrada por matrícula); `contar_disciplinas()->int`.
- Produces (rotas): `GET /alunos/{id}/situacao` (`pode_ver_aluno`; 404) → `{"media_geral","frequencia_geral","aprovado"}`; `GET /dashboard` (prof) → `{"total_alunos","total_disciplinas","media_turma","frequencia_media","alunos_em_risco":[...],"ranking":[...]}`.

- [ ] **Step 1: Testes que falham**

Acrescentar em `tests/test_regras.py`:
```python
def test_resumo_e_dashboard():
    assert regras.resumo([], []) == {"media_geral": None, "frequencia_geral": None, "aprovado": None}
    assert regras.resumo([8, 6], [100, None, 50]) == {"media_geral": 7, "frequencia_geral": 75, "aprovado": True}
    alunos = [{"id": 1, "nome": "Ana"}, {"id": 2, "nome": "Bia"}, {"id": 3, "nome": "Cai"}]
    d = regras.montar_dashboard(alunos, {1: [9], 2: [4]}, {1: [100], 2: [100]})
    assert d["total_alunos"] == 3 and d["media_turma"] == 6.5 and d["frequencia_media"] == 100
    assert [r["nome"] for r in d["ranking"]] == ["Ana", "Bia"]
    assert [r["nome"] for r in d["alunos_em_risco"]] == ["Bia"]
```

`tests/test_dashboard.py`:
```python
import db


def _montar(cliente, prof):
    """Ana: media 10, freq 100 (aprovada). Bia: media 4, freq 50 (em risco). Cai: sem nada."""
    d = db.inserir_disciplina("Python", 40)
    ana = db.inserir_aluno("Ana", 20, "1", 0)
    bia = db.inserir_aluno("Bia", 21, "2", 0)
    cai = db.inserir_aluno("Cai", 22, "3", 0)
    for a in (ana, bia):
        db.matricular(a["id"], d["id"])
    av = cliente.post(f"/disciplinas/{d['id']}/avaliacoes", json={"nome": "P1", "peso": 100}, headers=prof).json()
    cliente.put(f"/avaliacoes/{av['id']}/notas/{ana['id']}", json={"valor": 10}, headers=prof)
    cliente.put(f"/avaliacoes/{av['id']}/notas/{bia['id']}", json={"valor": 4}, headers=prof)
    for data, presentes in (("2026-10-01", (ana, bia)), ("2026-10-02", (ana,))):
        itens = [{"aluno_id": a["id"], "presente": a in presentes} for a in (ana, bia)]
        cliente.put(f"/disciplinas/{d['id']}/chamada", json={"data": data, "presencas": itens}, headers=prof)
    return ana, bia, cai


def test_situacao_aprovado_reprovado_e_vazio(cliente, prof):
    ana, bia, cai = _montar(cliente, prof)
    sit = lambda a: cliente.get(f"/alunos/{a['id']}/situacao", headers=prof).json()
    assert sit(ana) == {"media_geral": 10, "frequencia_geral": 100, "aprovado": True}
    assert sit(bia) == {"media_geral": 4, "frequencia_geral": 50, "aprovado": False}
    assert sit(cai) == {"media_geral": None, "frequencia_geral": None, "aprovado": None}
    assert cliente.get("/alunos/999/situacao", headers=prof).status_code == 404


def test_dashboard_bate_com_a_situacao_de_cada_aluno(cliente, prof):
    ana, bia, cai = _montar(cliente, prof)
    d = cliente.get("/dashboard", headers=prof).json()
    assert d["total_alunos"] == 3 and d["total_disciplinas"] == 1
    assert d["media_turma"] == 7 and d["frequencia_media"] == 75
    assert [r["nome"] for r in d["ranking"]] == ["Ana", "Bia"]
    assert [r["nome"] for r in d["alunos_em_risco"]] == ["Bia"]
    for aluno in d["ranking"]:
        sit = cliente.get(f"/alunos/{aluno['id']}/situacao", headers=prof).json()
        assert aluno["media_geral"] == sit["media_geral"] and aluno["frequencia_geral"] == sit["frequencia_geral"]


def test_dashboard_com_banco_vazio(cliente, prof):
    d = cliente.get("/dashboard", headers=prof).json()
    assert d == {"total_alunos": 0, "total_disciplinas": 0, "media_turma": None, "frequencia_media": None,
                 "alunos_em_risco": [], "ranking": []}


def test_permissoes(cliente, prof, criar_aluno_logado):
    ana, headers_ana = criar_aluno_logado()
    outro = db.inserir_aluno("Bia", 21, "2", 0)
    assert cliente.get("/dashboard", headers=headers_ana).status_code == 403
    assert cliente.get("/dashboard", headers=prof).status_code == 200
    assert cliente.get(f"/alunos/{ana['id']}/situacao", headers=headers_ana).status_code == 200
    assert cliente.get(f"/alunos/{outro['id']}/situacao", headers=headers_ana).status_code == 403
```
(O professor `prof` só tem usuário; `total_alunos` conta a tabela `alunos`, por isso `0` no banco vazio.)

- [ ] **Step 2:** Run `venv\Scripts\python -m pytest tests/test_regras.py tests/test_dashboard.py -v` — Expected: FAIL.

- [ ] **Step 3: regras.py — acrescentar**
```python
def resumo(medias, percentuais):
    media_geral = media_simples(medias)
    frequencia_geral = media_simples(percentuais)
    return {
        "media_geral": media_geral,
        "frequencia_geral": frequencia_geral,
        "aprovado": aprovado(media_geral, frequencia_geral),
    }


def montar_dashboard(alunos, medias_por_aluno, percentuais_por_aluno):
    resumos = []
    for aluno in alunos:
        r = resumo(medias_por_aluno.get(aluno["id"], []), percentuais_por_aluno.get(aluno["id"], []))
        resumos.append({"id": aluno["id"], "nome": aluno["nome"], **r})

    com_media = [r for r in resumos if r["media_geral"] is not None]
    return {
        "total_alunos": len(alunos),
        "media_turma": media_simples([r["media_geral"] for r in resumos]),
        "frequencia_media": media_simples([r["frequencia_geral"] for r in resumos]),
        "alunos_em_risco": [r for r in resumos if r["aprovado"] is False],
        "ranking": sorted(com_media, key=lambda r: r["media_geral"], reverse=True)[:5],
    }
```

- [ ] **Step 4: db.py — fim**
```python
# --------------------------------------------------------------------------
# DASHBOARD (consultas em bloco, 1 por assunto, sem N+1)
# --------------------------------------------------------------------------

def todos_alunos_resumo():
    return consultar("SELECT id, nome FROM alunos ORDER BY id")


def contar_disciplinas():
    return consultar("SELECT COUNT(*) AS n FROM disciplinas", um=True)["n"]


def medias_por_aluno():
    linhas = consultar(
        """
        SELECT n.aluno_id, SUM(n.valor * a.peso)::float / SUM(a.peso) AS media
        FROM notas n JOIN avaliacoes a ON a.id = n.avaliacao_id
        GROUP BY n.aluno_id, a.disciplina_id
        """
    )
    resultado = {}
    for linha in linhas:
        resultado.setdefault(linha["aluno_id"], []).append(linha["media"])
    return resultado


def percentuais_por_aluno():
    import regras  # aqui para nao criar dependencia circular no topo

    linhas = consultar(
        """
        SELECT m.aluno_id,
               (SELECT COUNT(*) FROM aulas au WHERE au.disciplina_id = m.disciplina_id) AS aulas,
               (SELECT COUNT(*) FROM presencas p JOIN aulas au ON au.id = p.aula_id
                 WHERE au.disciplina_id = m.disciplina_id AND p.aluno_id = m.aluno_id AND p.presente) AS presentes
        FROM matriculas m
        """
    )
    resultado = {}
    for linha in linhas:
        resultado.setdefault(linha["aluno_id"], []).append(regras.percentual(linha["presentes"], linha["aulas"]))
    return resultado
```
(`regras.py` não importa `db`, então o import no topo também funciona; pode subir para o topo se preferir.)

- [ ] **Step 5: schemas.py — acrescentar**
```python
# --------------------------------------------------------------------------
# SITUACAO E DASHBOARD
# --------------------------------------------------------------------------

class SituacaoSaida(BaseModel):
    media_geral: Optional[float]
    frequencia_geral: Optional[float]
    aprovado: Optional[bool]


class ResumoAluno(BaseModel):
    id: int
    nome: str
    media_geral: Optional[float]
    frequencia_geral: Optional[float]


class DashboardSaida(BaseModel):
    total_alunos: int
    total_disciplinas: int
    media_turma: Optional[float]
    frequencia_media: Optional[float]
    alunos_em_risco: List[ResumoAluno]
    ranking: List[ResumoAluno]
```

- [ ] **Step 6: routers/dashboard.py**
```python
from fastapi import APIRouter, Depends, HTTPException, status

import auth
import db
import regras
from schemas import DashboardSaida, SituacaoSaida

router = APIRouter(tags=["dashboard"])


@router.get("/alunos/{aluno_id}/situacao", response_model=SituacaoSaida, dependencies=[Depends(auth.pode_ver_aluno)])
def situacao_do_aluno(aluno_id: int):
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
    medias = [m["media"] for m in regras.montar_boletim(db.linhas_boletim(aluno_id))]
    percentuais = [regras.percentual(l["presentes"], l["aulas"]) for l in db.linhas_frequencia_aluno(aluno_id)]
    return regras.resumo(medias, percentuais)


@router.get("/dashboard", response_model=DashboardSaida, dependencies=[Depends(auth.exige_professor)])
def dashboard():
    painel = regras.montar_dashboard(db.todos_alunos_resumo(), db.medias_por_aluno(), db.percentuais_por_aluno())
    painel["total_disciplinas"] = db.contar_disciplinas()
    return painel
```
Em `main.py`: importar `dashboard as rota_dashboard` e `app.include_router(rota_dashboard.router)`.

- [ ] **Step 7:** Run `venv\Scripts\python -m pytest -v` — Expected: tudo PASS.

- [ ] **Step 8: Commit**
```bash
git add regras.py routers db.py schemas.py main.py tests
git commit -m "Adiciona situacao do aluno e dashboard"
```

---

### Task 9: Seed de demonstração, .gitignore e verificação ao vivo

**Files:**
- Create: `seed.py`, `tests/test_seed.py`
- Modify: `.gitignore` (liberar `README.md` e `docs/`), `README.md` (criar: como rodar, variáveis de ambiente, credenciais demo, lista de endpoints)

**Interfaces:**
- Consumes: todas as funções `db.*` e `auth.gerar_hash`.
- Produces: `seed.popular()` (idempotência: chamar em banco vazio; zera as tabelas antes); CLI `python seed.py --apagar-tudo` (sem a flag, recusa e explica). Credenciais demo: professor `prof@escola.com`, alunos `ana@escola.com`, `bruno@escola.com`, `carla@escola.com`, `diego@escola.com`, `eva@escola.com`, `fabio@escola.com`; senha de todos = valor de `SEED_SENHA` (padrão `escola123`).

- [ ] **Step 1: Teste que falha** — `tests/test_seed.py`:
```python
import seed


def test_seed_cria_dados_navegaveis(cliente):
    seed.popular()
    r = cliente.post("/auth/login", json={"email": "prof@escola.com", "senha": "escola123"})
    assert r.status_code == 200
    prof = {"Authorization": f"Bearer {r.json()['access_token']}"}
    painel = cliente.get("/dashboard", headers=prof).json()
    assert painel["total_alunos"] == 6 and painel["total_disciplinas"] == 4
    assert painel["ranking"] and painel["alunos_em_risco"]  # demo mostra os dois lados
    ana = cliente.post("/auth/login", json={"email": "ana@escola.com", "senha": "escola123"}).json()
    headers_ana = {"Authorization": f"Bearer {ana['access_token']}"}
    assert cliente.get(f"/alunos/{ana['aluno_id']}/boletim", headers=headers_ana).json()
    assert cliente.get("/avisos", headers=headers_ana).json()["total"] >= 2
```

- [ ] **Step 2:** Run `venv\Scripts\python -m pytest tests/test_seed.py -v` — Expected: FAIL (`ModuleNotFoundError: seed`).

- [ ] **Step 3: seed.py**
```python
"""DADOS DE DEMONSTRACAO. ATENCAO: apaga todas as tabelas antes de popular.

    python seed.py --apagar-tudo
"""

import os
import sys

import auth
import db

ALUNOS = [  # nome, idade, matricula, email
    ("Ana Souza", 20, "2026001", "ana@escola.com"),
    ("Bruno Lima", 22, "2026002", "bruno@escola.com"),
    ("Carla Dias", 19, "2026003", "carla@escola.com"),
    ("Diego Alves", 21, "2026004", "diego@escola.com"),
    ("Eva Rocha", 23, "2026005", "eva@escola.com"),
    ("Fabio Neri", 20, "2026006", "fabio@escola.com"),
]
DISCIPLINAS = [("Python", 40), ("Banco de Dados", 60), ("Algoritmos", 80), ("Redes", 30)]
# notas das duas avaliacoes (P1, P2) por aluno, na ordem das disciplinas matriculadas
NOTAS = {0: (9.5, 8.5), 1: (7.0, 5.0), 2: (4.0, 3.5), 3: (8.0, 9.0), 4: (6.0, 6.5), 5: (5.0, 4.5)}
# aluno 2 (Carla) falta bastante; os demais vao bem
FALTAS = {2: {0, 1, 2}, 5: {1}}
DATAS_AULAS = ["2026-09-21", "2026-09-22", "2026-09-23", "2026-09-24"]


def popular():
    db.criar_tabelas()
    nomes = [l["tablename"] for l in db.consultar("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
    db.executar("TRUNCATE " + ", ".join(nomes) + " RESTART IDENTITY CASCADE")

    senha = os.getenv("SEED_SENHA", "escola123")
    senha_hash = auth.gerar_hash(senha)
    db.inserir_usuario("prof@escola.com", senha_hash, "professor", None)

    alunos = []
    for nome, idade, matricula, email in ALUNOS:
        aluno = db.inserir_aluno(nome, idade, matricula, 0)
        db.inserir_usuario(email, senha_hash, "aluno", aluno["id"])
        alunos.append(aluno)

    disciplinas = [db.inserir_disciplina(nome, carga) for nome, carga in DISCIPLINAS]
    for disciplina in disciplinas:
        db.inserir_avaliacao(disciplina["id"], "P1", 50)
        db.inserir_avaliacao(disciplina["id"], "P2", 50)
        for aluno in alunos:
            db.matricular(aluno["id"], disciplina["id"])

    for disciplina in disciplinas[:3]:  # Redes fica sem notas/aulas (mostra o estado vazio)
        p1, p2 = db.listar_avaliacoes(disciplina["id"])
        for i, aluno in enumerate(alunos):
            db.lancar_nota(p1["id"], aluno["id"], NOTAS[i][0])
            db.lancar_nota(p2["id"], aluno["id"], NOTAS[i][1])
        for numero, data in enumerate(DATAS_AULAS):
            presencas = [
                {"aluno_id": a["id"], "presente": numero not in FALTAS.get(i, set())}
                for i, a in enumerate(alunos)
            ]
            db.registrar_chamada(disciplina["id"], data, presencas)

    db.inserir_aviso("Bem-vindos ao semestre", "As aulas começam na segunda-feira.", "2026-09-20")
    db.inserir_aviso("Prova de Python", "A P1 de Python será na próxima semana.", "2026-09-28")


if __name__ == "__main__":
    if "--apagar-tudo" not in sys.argv:
        sys.exit("Isto APAGA todas as tabelas do banco apontado por DATABASE_URL. Rode: python seed.py --apagar-tudo")
    popular()
    print("Dados de demonstração criados. Login: prof@escola.com / senha do SEED_SENHA (padrão escola123)")
```
Conferir que o cálculo dá: Carla (idx 2) falta 3 de 4 aulas = 25% (< 75) e média ~3,75 → em risco; Ana média ~9 e 100% → ranking. O teste acima só exige `ranking` e `alunos_em_risco` não vazios.

- [ ] **Step 4:** Run `venv\Scripts\python -m pytest -v` — Expected: suíte inteira PASS.

- [ ] **Step 5: .gitignore e README**

No `.gitignore`, trocar o bloco final por:
```
# Documentacao: ignora os .md soltos, mas versiona o README e a pasta docs
*.md
!README.md
!docs/**
```
Criar `README.md` com: o que é; como rodar (`python -m venv venv`, `pip install -r requirements.txt`, `.env` com `DATABASE_URL`, `SECRET_KEY`, `CORS_ORIGINS`, `uvicorn main:app --reload`); `python seed.py --apagar-tudo`; credenciais demo; `pytest` (exige `TEST_DATABASE_URL`); tabela de endpoints com perfil exigido; link de produção (placeholder para a Fase 4).
Verificar: `git status` mostra `README.md` e `docs/` como novos (não ignorados).

- [ ] **Step 6: Verificação ao vivo (local, banco de DEV)**

Run (terminal 1): `venv\Scripts\python seed.py --apagar-tudo` e depois `venv\Scripts\python -m uvicorn main:app --port 8000`.
Run (terminal 2):
```bash
curl -s -o /dev/null -w "%{http_code}\n" localhost:8000/alunos                       # esperado 401
TOKEN=$(curl -s -X POST localhost:8000/auth/login -H "Content-Type: application/json" -d '{"email":"prof@escola.com","senha":"escola123"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -s -w "\n%{http_code}\n" localhost:8000/alunos?tamanho=2 -H "Authorization: Bearer $TOKEN"   # 200 com itens/total
curl -s localhost:8000/dashboard -H "Authorization: Bearer $TOKEN"                     # ranking e alunos_em_risco preenchidos
curl -s -i -X OPTIONS localhost:8000/alunos -H "Origin: http://localhost:5173" -H "Access-Control-Request-Method: GET" | grep -i access-control-allow-origin
```
Expected: 401, depois 200 com 2 itens, dashboard com Ana no ranking e Carla em risco, header CORS presente. Abrir `http://localhost:8000/docs`, clicar em **Authorize** e colar o token: as rotas devem responder.

- [ ] **Step 7: Commit**
```bash
git add seed.py tests/test_seed.py .gitignore README.md docs
git commit -m "Adiciona seed de demonstracao e README"
```
(`docs/` inclui o spec e este plano, que agora deixam de ser ignorados; o commit anterior com `git add -f` do spec não precisa de ajuste.)

---

## Self-review (feito)

- **Cobertura do spec:** auth Bearer + 2 perfis (T3), CORS (T3), tabelas novas (T2), notas/boletim (T5), frequência (T6), avisos (T7), paginação/busca (T4), dashboard/situação (T8), seed + `.gitignore` + verificação ao vivo (T9). Deploy, integração do front e telas ficam nas Fases 2–4 (fora deste plano, como no spec).
- **Consistência de nomes:** helpers `consultar/executar/executar_retornando` (T1) usados em T2–T8; `listar_paginado` (T4) usado em T7; `regras.percentual/media_simples/montar_boletim/resumo` definidos antes de usados; `professor = [Depends(auth.exige_professor)]` repetido por router (intencional, para o router ler sozinho).
- **Placeholders:** nenhum; README e `.env` descritos com conteúdo mínimo exigido.
- **Risco aberto:** todos os testes dependem do banco de teste (Task 0). Sem `TEST_DATABASE_URL` o pytest aborta com mensagem clara.
