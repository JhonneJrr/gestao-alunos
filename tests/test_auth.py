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


def test_login_senha_72_bytes_ok_e_73_bytes_401(cliente, prof):
    email = "limite@escola.com"
    senha = "a" * 72
    corpo = {"email": email, "senha": senha, "perfil": "professor"}
    assert cliente.post("/usuarios", json=corpo, headers=prof).status_code == 201
    assert cliente.post("/auth/login", json={"email": email, "senha": senha}).status_code == 200
    assert cliente.post("/auth/login", json={"email": email, "senha": senha + "a"}).status_code == 401


def test_criar_usuario_senha_utf8_74_bytes_422_e_72_bytes_ok(cliente, prof):
    corpo = {"email": "utf8@escola.com", "senha": "á" * 37, "perfil": "professor"}
    assert cliente.post("/usuarios", json=corpo, headers=prof).status_code == 422
    corpo["senha"] = "á" * 36
    assert cliente.post("/usuarios", json=corpo, headers=prof).status_code == 201
    assert cliente.post("/auth/login", json={"email": corpo["email"], "senha": corpo["senha"]}).status_code == 200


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
    assert cliente.post("/disciplinas", json={"nome": "X", "carga_horaria": 10}, headers=prof).status_code == 201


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
    assert r.json()["email"] == "ana@escola.com"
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
