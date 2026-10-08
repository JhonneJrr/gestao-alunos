import codecs
import csv
import io
from datetime import date, timedelta

import pytest

import auth
import db


@pytest.mark.parametrize("perfil", ["escola", "professor"])
@pytest.mark.parametrize("email", ["equipe@escola.com", "novo@escola.com"])
def test_patch_email_nao_altera_conta_de_equipe_vinculada(cliente, escola, perfil, email, monkeypatch):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    usuario = db.inserir_usuario("equipe@escola.com", auth.gerar_hash("senha123"), perfil, aluno["id"])
    senha_nova = "nova1234"
    monkeypatch.setattr(auth, "gerar_senha_provisoria", lambda: senha_nova)
    assert cliente.post("/auth/login", json={"email": usuario["email"], "senha": "senha123"}).status_code == 200
    resposta = cliente.patch(f"/alunos/{aluno['id']}", headers=escola, json={
        "email": email, "nome": "Mudou", "idade": 22, "matricula": "2", "media": 8,
    })
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Aluno vinculado a uma conta de equipe; não é possível alterar o acesso"}
    assert db.buscar_aluno(aluno["id"]) == aluno
    assert db.buscar_usuario(usuario["id"]) == usuario
    antiga = cliente.post("/auth/login", json={"email": usuario["email"], "senha": "senha123"})
    assert antiga.status_code == 200 and antiga.json()["perfil"] == perfil
    for tentativa in {usuario["email"], email}:
        assert cliente.post("/auth/login", json={"email": tentativa, "senha": senha_nova}).status_code == 401
    normal = db.inserir_aluno("Bia", 21, "3", 0)
    db.inserir_usuario("bia@escola.com", usuario["senha_hash"], "aluno", normal["id"])
    positiva = cliente.patch(f"/alunos/{normal['id']}", headers=escola, json={"email": "acesso@escola.com"})
    assert positiva.status_code == 200
    assert positiva.json()["senha_provisoria_texto"] == senha_nova
    login = cliente.post("/auth/login", json={
        "email": "acesso@escola.com", "senha": positiva.json()["senha_provisoria_texto"],
    })
    assert login.status_code == 200
    assert login.json()["perfil"] == "aluno" and login.json()["aluno_id"] == normal["id"]


@pytest.mark.parametrize("perfil", ["escola", "professor"])
def test_criar_usuario_rejeita_aluno_id_para_equipe(cliente, escola, perfil):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    dados = {"email": "nova@escola.com", "senha": "senha123", "perfil": perfil, "aluno_id": aluno["id"]}
    resposta = cliente.post("/usuarios", json=dados, headers=escola)
    assert resposta.status_code == 422
    assert resposta.json() == {"detail": "Somente usuário aluno pode ter aluno_id"}
    assert db.buscar_usuario_por_email(dados["email"]) is None
    dados["perfil"] = "aluno"
    positiva = cliente.post("/usuarios", json=dados, headers=escola)
    assert positiva.status_code == 201
    assert positiva.json()["perfil"] == "aluno" and positiva.json()["aluno_id"] == aluno["id"]
    dados.update(email="equipe@escola.com", perfil=perfil, aluno_id=None)
    equipe = cliente.post("/usuarios", json=dados, headers=escola)
    assert equipe.status_code == 201 and equipe.json()["perfil"] == perfil


def test_patch_email_cria_acesso_e_devolve_senha_uma_vez(cliente, prof):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    url = f"/alunos/{aluno['id']}"
    sem_email = cliente.patch(url, json={"idade": None}, headers=prof)
    assert sem_email.status_code == 200
    assert sem_email.json() == {**aluno, "idade": None, "matriculas_mantidas": []}
    assert db.consultar("SELECT * FROM usuarios WHERE aluno_id = %s", (aluno["id"],), um=True) is None
    resposta = cliente.patch(url, json={"email": "ANA@Escola.com", "nome": "Ana Silva"}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["nome"] == "Ana Silva"
    senha = resposta.json()["senha_provisoria_texto"]
    assert len(senha) == 8
    usuario = db.buscar_usuario_por_email("ana@escola.com")
    assert usuario["aluno_id"] == aluno["id"] and usuario["perfil"] == "aluno"
    assert usuario["senha_provisoria"] is True
    assert auth.senha_confere(senha, usuario["senha_hash"])
    login = cliente.post("/auth/login", json={"email": "ana@escola.com", "senha": senha})
    assert login.status_code == 200 and login.json()["aluno_id"] == aluno["id"]
    for resposta in (cliente.get(url, headers=prof), cliente.patch(url, json={"idade": 21}, headers=prof)):
        assert resposta.status_code == 200 and resposta.json()["nome"] == "Ana Silva"
        assert "senha_provisoria_texto" not in resposta.json()
        assert senha not in resposta.text and "senha_hash" not in resposta.text


def test_patch_email_troca_login_e_senha(cliente, prof, conta):
    aluno, email, _ = conta
    usuario = db.buscar_usuario_por_email(email)
    db.trocar_senha(usuario["id"], auth.gerar_hash("definitiva123"))
    assert cliente.post("/auth/login", json={"email": email, "senha": "definitiva123"}).status_code == 200
    url = f"/alunos/{aluno['id']}"
    resposta = cliente.patch(url, json={"email": "NOVA@Escola.com", "idade": 22}, headers=prof)
    assert resposta.status_code == 200 and resposta.json()["idade"] == 22
    senha = resposta.json()["senha_provisoria_texto"]
    assert len(senha) == 8
    novo = db.buscar_usuario_por_email("nova@escola.com")
    assert novo["id"] == usuario["id"] and novo["aluno_id"] == aluno["id"]
    assert novo["senha_provisoria"] is True and auth.senha_confere(senha, novo["senha_hash"])
    assert db.buscar_usuario_por_email(email) is None
    assert cliente.post("/auth/login", json={"email": email, "senha": "definitiva123"}).status_code == 401
    assert cliente.post("/auth/login", json={"email": "nova@escola.com", "senha": "definitiva123"}).status_code == 401
    login = cliente.post("/auth/login", json={"email": "nova@escola.com", "senha": senha})
    assert login.status_code == 200 and login.json()["aluno_id"] == aluno["id"]
    repetida = cliente.patch(url, json={"email": "nova@escola.com"}, headers=prof)
    assert repetida.status_code == 200 and repetida.json()["idade"] == 22
    assert "senha_provisoria_texto" not in repetida.json()
    assert db.buscar_usuario_por_email("nova@escola.com") == novo


@pytest.mark.parametrize("com_acesso", [False, True])
def test_patch_email_duplicado_desfaz_todos_os_campos(cliente, prof, com_acesso):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    usuario = None
    if com_acesso:
        usuario = db.inserir_usuario("ana@escola.com", auth.gerar_hash("senha123"), "aluno", aluno["id"])
    ocupado = db.buscar_usuario_por_email("prof@escola.com")
    url = f"/alunos/{aluno['id']}"
    dados = {"email": "PROF@Escola.com", "nome": "Mudou", "idade": 22, "matricula": "2", "media": 8}
    resposta = cliente.patch(url, json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "E-mail já cadastrado"}
    assert db.buscar_aluno(aluno["id"]) == aluno
    assert db.buscar_usuario_por_email("prof@escola.com") == ocupado
    assert db.consultar("SELECT * FROM usuarios WHERE aluno_id = %s", (aluno["id"],), um=True) == usuario
    dados["email"] = "livre@escola.com"
    resposta = cliente.patch(url, json=dados, headers=prof)
    assert resposta.status_code == 200 and resposta.json()["nome"] == "Mudou"
    senha = resposta.json()["senha_provisoria_texto"]
    login = cliente.post("/auth/login", json={"email": dados["email"], "senha": senha})
    assert login.status_code == 200 and login.json()["aluno_id"] == aluno["id"]


@pytest.mark.parametrize("dados", [{"nome": "Ana Silva"}, {"email": "ANA@Escola.com", "nome": "Ana Silva"}])
def test_patch_email_omitido_ou_igual_preserva_usuario(cliente, prof, conta, dados):
    aluno, email, _ = conta
    usuario = db.buscar_usuario_por_email(email)
    db.trocar_senha(usuario["id"], auth.gerar_hash("definitiva123"))
    usuario = db.buscar_usuario_por_email(email)
    resposta = cliente.patch(f"/alunos/{aluno['id']}", json=dados, headers=prof)
    assert resposta.status_code == 200 and resposta.json()["id"] == aluno["id"]
    assert resposta.json()["nome"] == "Ana Silva"
    assert "senha_provisoria_texto" not in resposta.json()
    assert db.buscar_usuario_por_email(email) == usuario
    login = cliente.post("/auth/login", json={"email": email, "senha": "definitiva123"})
    assert login.status_code == 200 and login.json()["aluno_id"] == aluno["id"]


@pytest.mark.parametrize("email", ["", None, "   "])
def test_patch_email_vazio_ou_nulo_rejeita_e_preserva_conta(cliente, prof, conta, email):
    aluno, atual, _ = conta
    usuario = db.buscar_usuario_por_email(atual)
    url = f"/alunos/{aluno['id']}"
    resposta = cliente.patch(url, json={"email": email, "nome": "Mudou"}, headers=prof)
    assert resposta.status_code == 422
    assert resposta.json() == {"detail": "Informe um e-mail valido."}
    assert db.buscar_aluno(aluno["id"])["nome"] == "Ana"
    assert db.buscar_usuario_por_email(atual) == usuario
    valida = cliente.patch(url, json={"email": "valido@escola.com"}, headers=prof)
    assert valida.status_code == 200 and valida.json()["nome"] == "Ana"
    login = cliente.post("/auth/login", json={"email": "valido@escola.com", "senha": valida.json()["senha_provisoria_texto"]})
    assert login.status_code == 200 and login.json()["aluno_id"] == aluno["id"]


@pytest.mark.parametrize("email", ["ab", "a" * 121])
def test_patch_email_respeita_limites(cliente, prof, email):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    url = f"/alunos/{aluno['id']}"
    assert cliente.patch(url, json={"email": email}, headers=prof).status_code == 422
    assert db.buscar_aluno(aluno["id"]) == aluno
    valida = cliente.patch(url, json={"email": "ana@escola.com"}, headers=prof)
    assert valida.status_code == 200 and valida.json()["senha_provisoria_texto"]
    assert db.buscar_usuario_por_email("ana@escola.com")["aluno_id"] == aluno["id"]


def test_patch_email_so_escola_e_corpo_vazio_rejeitado(cliente, prof, professor_a, conta):
    aluno, email, headers_aluno = conta
    usuario = db.buscar_usuario_por_email(email)
    url = f"/alunos/{aluno['id']}"
    dados = {"email": "nova@escola.com"}
    assert cliente.patch(url, json=dados).status_code == 401
    for headers in (professor_a["headers"], headers_aluno):
        assert cliente.patch(url, json=dados, headers=headers).status_code == 403
    vazia = cliente.patch(url, json={}, headers=prof)
    assert vazia.status_code == 422 and vazia.json() == {"detail": "Informe ao menos um campo"}
    assert db.buscar_usuario_por_email(email) == usuario
    resposta = cliente.patch(url, json=dados, headers=prof)
    assert resposta.status_code == 200 and resposta.json()["senha_provisoria_texto"]
    assert db.buscar_usuario_por_email("nova@escola.com")["aluno_id"] == aluno["id"]


def test_patch_matricula_duplicada_desfaz_troca_de_email(cliente, prof, conta):
    aluno, email, _ = conta
    usuario = db.buscar_usuario_por_email(email)
    outro = db.inserir_aluno("Bia", 21, "2", 0)
    url = f"/alunos/{aluno['id']}"
    resposta = cliente.patch(url, json={"email": "nova@escola.com", "matricula": "2"}, headers=prof)
    assert resposta.status_code == 409 and resposta.json() == {"detail": "Matrícula já cadastrada"}
    assert db.buscar_usuario_por_email("nova@escola.com") is None
    assert db.buscar_usuario_por_email(email) == usuario
    assert db.buscar_aluno(outro["id"])["matricula"] == "2"
    assert db.buscar_aluno(aluno["id"])["matricula"] == "1"
    resposta = cliente.patch(url, json={"email": "nova@escola.com", "matricula": "3"}, headers=prof)
    assert resposta.status_code == 200 and resposta.json()["matricula"] == "3"
    assert db.buscar_usuario_por_email("nova@escola.com")["aluno_id"] == aluno["id"]


def test_criar_aluno_com_email_login_provisorio(cliente, prof):
    dados = {"nome": "Ana", "idade": 20, "matricula": "1", "email": "ANA@Escola.com"}
    resposta = cliente.post("/alunos", json=dados, headers=prof)
    assert resposta.status_code == 201
    aluno = resposta.json()
    assert aluno["nome"] == "Ana" and aluno["matricula"] == "1" and aluno["media"] == 0
    senha = aluno["senha_provisoria_texto"]
    assert len(senha) == 8
    assert set(senha) <= set("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789")
    usuario = db.buscar_usuario_por_email(dados["email"])
    assert usuario["perfil"] == "aluno" and usuario["aluno_id"] == aluno["id"]
    assert usuario["senha_provisoria"] is True
    assert usuario["senha_hash"] != senha and auth.senha_confere(senha, usuario["senha_hash"])
    login = cliente.post("/auth/login", json={"email": dados["email"], "senha": senha})
    assert login.status_code == 200
    assert login.json()["perfil"] == "aluno" and login.json()["aluno_id"] == aluno["id"]


def test_criar_aluno_sem_email_preserva_resposta_e_nao_cria_login(cliente, prof):
    resposta = cliente.post("/alunos", json={"nome": "Ana", "idade": 20, "matricula": "1"}, headers=prof)
    assert resposta.status_code == 201
    assert resposta.json() == {"id": 1, "nome": "Ana", "idade": 20, "matricula": "1", "media": 0,
                               "turma_id": None, "turma_nome": None}
    assert db.consultar("SELECT COUNT(*) AS n FROM usuarios WHERE aluno_id = %s", (1,), um=True)["n"] == 0


def test_email_duplicado_409_desfaz_aluno_e_email_livre_cria(cliente, prof):
    original = db.inserir_aluno("Bia", 21, "1", 0)
    usuario = db.inserir_usuario("ana@escola.com", auth.gerar_hash("senha123"), "aluno", original["id"])
    dados = {"nome": "Ana", "idade": 20, "matricula": "2", "email": "ANA@Escola.com"}
    resposta = cliente.post("/alunos", json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json()["detail"] == "E-mail já cadastrado"
    alunos = cliente.get("/alunos", headers=prof).json()
    assert alunos["total"] == 1 and alunos["itens"][0]["id"] == original["id"]
    assert db.buscar_usuario_por_email(dados["email"])["id"] == usuario["id"]
    db.executar("DELETE FROM usuarios WHERE id = %s", (usuario["id"],))
    resposta = cliente.post("/alunos", json=dados, headers=prof)
    assert resposta.status_code == 201 and resposta.json()["matricula"] == "2"
    assert db.buscar_usuario_por_email(dados["email"])["aluno_id"] == resposta.json()["id"]


def test_matricula_duplicada_com_email_409_e_livre_201(cliente, prof):
    original = db.inserir_aluno("Bia", 21, "1", 0)
    dados = {"nome": "Ana", "idade": 20, "matricula": "1", "email": "ana@escola.com"}
    resposta = cliente.post("/alunos", json=dados, headers=prof)
    assert resposta.status_code == 409 and resposta.json()["detail"] == "Matrícula já cadastrada"
    assert db.buscar_usuario_por_email(dados["email"]) is None
    assert db.buscar_aluno(original["id"])["nome"] == "Bia"
    db.excluir_aluno(original["id"])
    resposta = cliente.post("/alunos", json=dados, headers=prof)
    assert resposta.status_code == 201 and resposta.json()["senha_provisoria_texto"]
    assert db.buscar_usuario_por_email(dados["email"])["aluno_id"] == resposta.json()["id"]


def test_criar_conta_exige_professor(cliente, prof, criar_aluno_logado):
    _, headers_aluno = criar_aluno_logado()
    dados = {"nome": "Bia", "idade": 21, "matricula": "2", "email": "bia@escola.com"}
    assert cliente.post("/alunos", json=dados).status_code == 401
    assert cliente.post("/alunos", json=dados, headers=headers_aluno).status_code == 403
    resposta = cliente.post("/alunos", json=dados, headers=prof)
    assert resposta.status_code == 201 and resposta.json()["senha_provisoria_texto"]


@pytest.fixture
def conta(cliente, prof):
    dados = {"nome": "Ana", "idade": 20, "matricula": "1", "email": "ana@escola.com"}
    resposta = cliente.post("/alunos", json=dados, headers=prof)
    assert resposta.status_code == 201
    aluno = resposta.json()
    login = cliente.post("/auth/login", json={"email": dados["email"], "senha": aluno["senha_provisoria_texto"]})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return aluno, dados["email"], headers


def test_redefinir_sem_login_404_e_com_login_200(cliente, prof):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    url = f"/alunos/{aluno['id']}/redefinir-senha"
    assert cliente.post(url, headers=prof).status_code == 404
    usuario = db.inserir_usuario("ana@escola.com", auth.gerar_hash("senha123"), "aluno", aluno["id"])
    assert cliente.post("/alunos/999/redefinir-senha", headers=prof).status_code == 404
    resposta = cliente.post(url, headers=prof)
    assert resposta.status_code == 200
    senha = resposta.json()["senha_provisoria_texto"]
    assert len(senha) == 8 and set(senha) <= set("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789")
    assert cliente.post("/auth/login", json={"email": usuario["email"], "senha": "senha123"}).status_code == 401
    login = cliente.post("/auth/login", json={"email": usuario["email"], "senha": senha})
    assert login.status_code == 200 and login.json()["aluno_id"] == aluno["id"]
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    me = cliente.get("/auth/me", headers=headers)
    assert me.status_code == 200 and me.json()["senha_provisoria"] is True


def test_redefinir_exige_professor(cliente, prof, conta):
    aluno, email, headers = conta
    url = f"/alunos/{aluno['id']}/redefinir-senha"
    assert cliente.post(url).status_code == 401
    assert cliente.post(url, headers=headers).status_code == 403
    assert cliente.post("/auth/login", json={"email": email, "senha": aluno["senha_provisoria_texto"]}).status_code == 200
    resposta = cliente.post(url, headers=prof)
    assert resposta.status_code == 200
    assert cliente.post("/auth/login", json={"email": email, "senha": resposta.json()["senha_provisoria_texto"]}).status_code == 200


def test_trocar_senha_atual_errada_401_e_correta_200(cliente, conta):
    aluno, email, headers = conta
    dados = {"senha_atual": "errada", "senha_nova": "nova1234"}
    assert cliente.post("/auth/trocar-senha", json=dados, headers=headers).status_code == 401
    assert cliente.get("/auth/me", headers=headers).json()["senha_provisoria"] is True
    assert cliente.post("/auth/login", json={"email": email, "senha": aluno["senha_provisoria_texto"]}).status_code == 200
    dados["senha_atual"] = aluno["senha_provisoria_texto"]
    assert cliente.post("/auth/trocar-senha", json=dados, headers=headers).status_code == 200
    assert cliente.post("/auth/login", json={"email": email, "senha": dados["senha_atual"]}).status_code == 401
    login = cliente.post("/auth/login", json={"email": email, "senha": dados["senha_nova"]})
    assert login.status_code == 200 and login.json()["aluno_id"] == aluno["id"]
    novos_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert cliente.get("/auth/me", headers=novos_headers).json()["senha_provisoria"] is False


@pytest.mark.parametrize("invalida,valida", [("1234567", "12345678"), ("á" * 37, "á" * 36)])
def test_trocar_senha_nova_invalida_422_e_valida_200(cliente, conta, invalida, valida):
    aluno, email, headers = conta
    dados = {"senha_atual": aluno["senha_provisoria_texto"], "senha_nova": invalida}
    assert cliente.post("/auth/trocar-senha", json=dados, headers=headers).status_code == 422
    assert cliente.post("/auth/login", json={"email": email, "senha": dados["senha_atual"]}).status_code == 200
    assert cliente.get("/auth/me", headers=headers).json()["senha_provisoria"] is True
    dados["senha_nova"] = valida
    assert cliente.post("/auth/trocar-senha", json=dados, headers=headers).status_code == 200
    assert cliente.post("/auth/login", json={"email": email, "senha": valida}).status_code == 200
    assert cliente.get("/auth/me", headers=headers).json()["senha_provisoria"] is False


def test_professor_tambem_troca_senha_e_exige_login(cliente, prof):
    me = cliente.get("/auth/me", headers=prof)
    assert me.status_code == 200 and me.json()["senha_provisoria"] is False
    dados = {"senha_atual": "senha123", "senha_nova": "prof1234"}
    assert cliente.post("/auth/trocar-senha", json=dados).status_code == 401
    assert cliente.post("/auth/trocar-senha", json=dados, headers=prof).status_code == 200
    login = cliente.post("/auth/login", json={"email": "prof@escola.com", "senha": dados["senha_nova"]})
    assert login.status_code == 200 and login.json()["perfil"] == "escola"


def test_gets_nao_devolvem_senha_provisoria_texto_nem_hash(cliente, prof, conta):
    aluno, email, headers = conta
    disciplina = db.inserir_disciplina("Python", 40)
    db.matricular(aluno["id"], disciplina["id"])
    rotas = [
        ("/auth/me", headers, "email", email),
        (f"/alunos/{aluno['id']}", headers, "nome", "Ana"),
        ("/alunos", prof, "total", 1),
        (f"/disciplinas/{disciplina['id']}/alunos", prof, None, "Ana"),
    ]
    for url, cabecalhos, campo, esperado in rotas:
        resposta = cliente.get(url, headers=cabecalhos)
        assert resposta.status_code == 200
        if campo is None:
            assert resposta.json()[0]["nome"] == esperado
        else:
            assert resposta.json()[campo] == esperado
        assert "senha_provisoria_texto" not in resposta.text
        assert "senha_hash" not in resposta.text
        assert aluno["senha_provisoria_texto"] not in resposta.text
    redefinida = cliente.post(f"/alunos/{aluno['id']}/redefinir-senha", headers=prof)
    assert redefinida.status_code == 200 and redefinida.json()["senha_provisoria_texto"]
    me = cliente.get("/auth/me", headers=headers)
    assert me.status_code == 200 and me.json()["senha_provisoria"] is True
    assert "senha_provisoria_texto" not in me.json() and "senha_hash" not in me.json()
    assert redefinida.json()["senha_provisoria_texto"] not in me.text


@pytest.fixture
def exportacao(conta):
    aluno = conta[0]
    disciplina = db.inserir_disciplina("Programação; Python", 40)
    db.matricular(aluno["id"], disciplina["id"])
    p1 = db.inserir_avaliacao(disciplina["id"], 'Prova "A"', 40, periodo_id="p1")
    p2 = db.inserir_avaliacao(disciplina["id"], "P2", 60, periodo_id="p1")
    db.lancar_nota(p1["id"], aluno["id"], 10)
    db.lancar_nota(p2["id"], aluno["id"], 5)
    sem_notas = db.inserir_disciplina("Java", 30)
    db.matricular(aluno["id"], sem_notas["id"])
    db.inserir_avaliacao(sem_notas["id"], "Trabalho", 100, periodo_id="p1")
    sem_avaliacoes = db.inserir_disciplina("Sem avaliações", 20)
    db.matricular(aluno["id"], sem_avaliacoes["id"])
    parcial = db.inserir_disciplina("Parcial", 20)
    db.matricular(aluno["id"], parcial["id"])
    primeira = db.inserir_avaliacao(parcial["id"], "P1", 40, periodo_id="p1")
    db.inserir_avaliacao(parcial["id"], "P2", 60, periodo_id="p1")
    db.lancar_nota(primeira["id"], aluno["id"], 8)
    outro = db.inserir_aluno("Bia; Souza", 21, "2", 0)
    db.matricular(outro["id"], disciplina["id"])
    for dia, presente in [(date.today() - timedelta(days=1), True), (date.today(), False)]:
        db.registrar_chamada(disciplina["id"], dia, [
            {"aluno_id": aluno["id"], "presente": presente},
            {"aluno_id": outro["id"], "presente": True},
        ])
    return disciplina, outro


def test_boletim_csv_bom_cabecalho_notas_media_e_campos_vazios(cliente, prof, conta, exportacao):
    aluno = conta[0]
    resposta = cliente.get(f"/alunos/{aluno['id']}/boletim.csv", headers=prof)
    assert resposta.status_code == 200
    assert resposta.content.startswith(codecs.BOM_UTF8)
    assert resposta.headers["content-type"] == "text/csv; charset=utf-8"
    assert resposta.headers["content-disposition"] == f'attachment; filename="boletim-{aluno["id"]}.csv"'
    linhas = list(csv.reader(io.StringIO(resposta.content.decode("utf-8-sig")), delimiter=";"))
    assert linhas == [
        ["Disciplina", "Avaliação", "Peso", "Nota", "Média", "Parcial", "Situação"],
        ["Programação; Python", 'Prova "A"', "40", "10.0", "7.0", "Sim", "Abaixo da frequência"],
        ["Programação; Python", "P2", "60", "5.0", "7.0", "Sim", "Abaixo da frequência"],
        ["Java", "Trabalho", "100", "", "", "Não", "Sem nota"],
        ["Sem avaliações", "", "", "", "", "Não", "Sem nota"],
        ["Parcial", "P1", "40", "8.0", "8.0", "Sim", "Na média"],
        ["Parcial", "P2", "60", "", "8.0", "Sim", "Na média"],
    ]
    assert aluno["senha_provisoria_texto"] not in resposta.text


def test_frequencia_csv_bom_cabecalho_e_linhas(cliente, prof, exportacao):
    disciplina = exportacao[0]
    resposta = cliente.get(f"/disciplinas/{disciplina['id']}/frequencia.csv", headers=prof)
    assert resposta.status_code == 200
    assert resposta.content.startswith(codecs.BOM_UTF8)
    assert resposta.headers["content-type"] == "text/csv; charset=utf-8"
    assert resposta.headers["content-disposition"] == f'attachment; filename="frequencia-{disciplina["id"]}.csv"'
    linhas = list(csv.reader(io.StringIO(resposta.content.decode("utf-8-sig")), delimiter=";"))
    assert linhas == [
        ["Matrícula", "Nome", "Presenças", "Aulas", "Frequência (%)"],
        ["1", "Ana", "1", "2", "50.0"],
        ["2", "Bia; Souza", "2", "2", "100.0"],
    ]


def test_aluno_baixa_so_proprio_boletim_e_frequencia_exige_professor(cliente, prof, conta, exportacao):
    aluno, _, headers = conta
    disciplina, outro = exportacao
    propria = f"/alunos/{aluno['id']}/boletim.csv"
    outra = f"/alunos/{outro['id']}/boletim.csv"
    assert cliente.get(propria).status_code == 401
    propria_resposta = cliente.get(propria, headers=headers)
    assert propria_resposta.status_code == 200 and "Programação; Python" in propria_resposta.text
    assert cliente.get(outra, headers=headers).status_code == 403
    outra_resposta = cliente.get(outra, headers=prof)
    assert outra_resposta.status_code == 200 and "Programação; Python" in outra_resposta.text
    frequencia = f"/disciplinas/{disciplina['id']}/frequencia.csv"
    assert cliente.get(frequencia).status_code == 401
    assert cliente.get(frequencia, headers=headers).status_code == 403
    resposta = cliente.get(frequencia, headers=prof)
    assert resposta.status_code == 200 and "Bia; Souza" in resposta.text


def test_csv_inexistente_404_e_existente_sem_dados_200(cliente, prof):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    disciplina = db.inserir_disciplina("Python", 40)
    casos = [
        ("/alunos/999/boletim.csv", f"/alunos/{aluno['id']}/boletim.csv", "Disciplina;Avaliação;Peso;Nota;Média;Parcial;Situação"),
        ("/disciplinas/999/frequencia.csv", f"/disciplinas/{disciplina['id']}/frequencia.csv", "Matrícula;Nome;Presenças;Aulas;Frequência (%)"),
    ]
    for inexistente, existente, cabecalho in casos:
        assert cliente.get(inexistente, headers=prof).status_code == 404
        resposta = cliente.get(existente, headers=prof)
        assert resposta.status_code == 200
        assert resposta.content.decode("utf-8-sig") == cabecalho + "\r\n"


def test_frequencia_csv_sem_chamadas_tem_percentual_vazio(cliente, prof):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    disciplina = db.inserir_disciplina("Python", 40)
    db.matricular(aluno["id"], disciplina["id"])
    resposta = cliente.get(f"/disciplinas/{disciplina['id']}/frequencia.csv", headers=prof)
    assert resposta.status_code == 200
    linhas = list(csv.reader(io.StringIO(resposta.content.decode("utf-8-sig")), delimiter=";"))
    assert linhas == [
        ["Matrícula", "Nome", "Presenças", "Aulas", "Frequência (%)"],
        ["1", "Ana", "0", "0", ""],
    ]
