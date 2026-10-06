import pytest
from fastapi import HTTPException

import auth
import db


def test_migracao_converte_professor_uma_vez_e_preserva_dados(semestre):
    db.executar("ALTER TABLE usuarios DROP CONSTRAINT usuarios_perfil_check")
    db.executar("ALTER TABLE usuarios ADD CONSTRAINT usuarios_perfil_check CHECK (perfil IN ('professor', 'aluno'))")
    db.executar("ALTER TABLE usuarios DROP COLUMN nome")
    db.executar("ALTER TABLE disciplinas DROP COLUMN professor_id")
    db.executar("ALTER TABLE avisos DROP COLUMN disciplina_id, DROP COLUMN autor_id")
    inserir_usuario = "INSERT INTO usuarios (email, senha_hash, perfil, aluno_id) VALUES (%s, %s, %s, %s) RETURNING *"
    antigo = db.executar_retornando(inserir_usuario, ("antigo@escola.com", auth.gerar_hash("senha123"), "professor", None))
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    login = db.executar_retornando(inserir_usuario, ("ana@escola.com", antigo["senha_hash"], "aluno", aluno["id"]))
    disciplina = db.executar_retornando(
        "INSERT INTO disciplinas (nome, carga_horaria, semestre_id) VALUES (%s, %s, %s) RETURNING *",
        ("Python", 40, semestre["id"]),
    )
    db.matricular(aluno["id"], disciplina["id"])
    aviso = db.inserir_aviso("Aviso", "Mensagem", "2026-10-06")

    db.criar_tabelas()
    assert db.buscar_usuario(antigo["id"])["perfil"] == "escola"
    assert db.buscar_usuario(antigo["id"])["senha_hash"] == antigo["senha_hash"]
    novo = db.inserir_usuario("novo@escola.com", antigo["senha_hash"], "professor", None)
    db.criar_tabelas()
    assert db.buscar_usuario(antigo["id"])["perfil"] == "escola"
    assert db.buscar_usuario(novo["id"])["perfil"] == "professor"
    assert db.buscar_usuario(login["id"])["aluno_id"] == aluno["id"]
    assert db.aluno_matriculado(aluno["id"], disciplina["id"])
    assert db.buscar_disciplina(disciplina["id"])["professor_id"] is None
    assert db.buscar_usuario(antigo["id"])["nome"] is None
    salvo = db.consultar("SELECT * FROM avisos WHERE id = %s", (aviso["id"],), um=True)
    assert salvo["titulo"] == "Aviso"
    assert salvo["disciplina_id"] is None and salvo["autor_id"] is None


def test_guards_e_escopo_do_aluno():
    escola = db.inserir_usuario("escola@escola.com", auth.gerar_hash("senha123"), "escola", None)
    professor = db.inserir_usuario("a@escola.com", escola["senha_hash"], "professor", None)
    outro = db.inserir_usuario("b@escola.com", escola["senha_hash"], "professor", None)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    login = db.inserir_usuario("ana@escola.com", escola["senha_hash"], "aluno", aluno["id"])
    disciplina = db.inserir_disciplina("Python", 40)
    db.atualizar_disciplina(disciplina["id"], professor_id=professor["id"])
    db.matricular(aluno["id"], disciplina["id"])

    assert auth.exige_escola(escola) == escola
    for usuario in (professor, login):
        with pytest.raises(HTTPException) as erro:
            auth.exige_escola(usuario)
        assert erro.value.status_code == 403
    assert auth.exige_equipe(escola) == escola
    assert auth.exige_equipe(professor) == professor
    with pytest.raises(HTTPException) as erro:
        auth.exige_equipe(login)
    assert erro.value.status_code == 403
    sem_professor = db.inserir_disciplina("Redes", 30)
    assert db.professor_da_disciplina(sem_professor["id"]) is None
    assert auth.exigir_professor_da_disciplina(sem_professor["id"], escola) == escola
    with pytest.raises(HTTPException) as erro:
        auth.exigir_professor_da_disciplina(sem_professor["id"], professor)
    assert erro.value.status_code == 403
    assert db.professor_da_disciplina(disciplina["id"]) == professor["id"]
    assert auth.exigir_professor_da_disciplina(disciplina["id"], escola) == escola
    assert auth.exigir_professor_da_disciplina(disciplina["id"], professor) == professor
    for usuario in (outro, login):
        with pytest.raises(HTTPException) as erro:
            auth.exigir_professor_da_disciplina(disciplina["id"], usuario)
        assert erro.value.status_code == 403
        assert erro.value.detail == "Sem permissão para esta disciplina"
    with pytest.raises(HTTPException) as erro:
        auth.exigir_professor_da_disciplina(999, escola)
    assert erro.value.status_code == 404
    for usuario in (escola, professor, login):
        assert auth.pode_ver_aluno(aluno["id"], usuario) == usuario
    with pytest.raises(HTTPException) as erro:
        auth.pode_ver_aluno(aluno["id"], outro)
    assert erro.value.status_code == 403


@pytest.mark.parametrize("metodo,rota,corpo,codigo", [
    ("POST", "/semestres", {"nome": "Novo", "inicio": "2026-10-01", "fim": "2027-01-01"}, 201),
    ("GET", "/semestres", None, 200),
    ("GET", "/semestres/{semestre}/resumo", None, 200),
    ("POST", "/semestres/{semestre}/encerrar", None, 200),
    ("POST", "/disciplinas", {"nome": "Nova", "carga_horaria": 40}, 201),
    ("PATCH", "/disciplinas/{disciplina}", {"nome": "Editada"}, 200),
    ("DELETE", "/disciplinas/{disciplina}", None, 204),
    ("PUT", "/disciplinas/{disciplina}/grade", {"itens": []}, 200),
    ("POST", "/alunos", {"nome": "Bia", "idade": 21, "matricula": "2"}, 201),
    ("PATCH", "/alunos/{aluno}", {"nome": "Editada"}, 200),
    ("DELETE", "/alunos/{aluno}", None, 204),
    ("POST", "/alunos/{aluno}/redefinir-senha", None, 200),
    ("POST", "/alunos/{aluno}/matricular/{disciplina}", None, 201),
    ("DELETE", "/alunos/{aluno}/matricular/{disciplina}", None, 204),
    ("POST", "/usuarios", {"email": "novo@escola.com", "senha": "senha123", "perfil": "escola"}, 201),
    ("POST", "/professores", {"nome": "Carlos", "email": "carlos@escola.com"}, 201),
    ("GET", "/professores", None, 200),
    ("POST", "/professores/{professor}/redefinir-senha", None, 200),
])
def test_rotas_exclusivas_da_escola(cliente, escola, professor_a, semestre, criar_aluno_logado, metodo, rota, corpo, codigo):
    aluno, headers_aluno = criar_aluno_logado()
    disciplina = professor_a["disciplina"]
    if metodo == "DELETE" and "/matricular/" in rota:
        db.matricular(aluno["id"], disciplina["id"])
    if rota == "/semestres" and metodo == "POST":
        db.encerrar_semestre(semestre["id"])
    rota = rota.format(semestre=semestre["id"], disciplina=disciplina["id"], aluno=aluno["id"], professor=professor_a["usuario"]["id"])
    for headers in (professor_a["headers"], headers_aluno):
        resposta = cliente.request(metodo, rota, json=corpo, headers=headers)
        assert resposta.status_code == 403
    assert cliente.request(metodo, rota, json=corpo, headers=escola).status_code == codigo


def test_professor_criacao_listagem_senha_e_duplicado(cliente):
    escola = db.inserir_usuario("escola@escola.com", auth.gerar_hash("senha123"), "escola", None)
    headers = {"Authorization": f"Bearer {auth.criar_token(escola)}"}
    dados = {"nome": "Prof. Carlos", "email": "CARLOS@escola.com"}
    criado = cliente.post("/professores", json=dados, headers=headers)
    assert criado.status_code == 201
    corpo = criado.json()
    assert corpo["nome"] == "Prof. Carlos" and corpo["email"] == "carlos@escola.com"
    senha = corpo["senha_provisoria_texto"]
    assert senha and "senha_hash" not in corpo
    usuario = db.buscar_usuario(corpo["id"])
    assert usuario["perfil"] == "professor" and usuario["senha_provisoria"] is True
    assert auth.senha_confere(senha, usuario["senha_hash"])
    assert cliente.post("/auth/login", json={"email": corpo["email"], "senha": senha}).status_code == 200
    assert cliente.post("/professores", json=dados, headers=headers).status_code == 409
    assert cliente.get("/professores", headers=headers).json() == [
        {"id": corpo["id"], "nome": "Prof. Carlos", "email": "carlos@escola.com", "disciplinas": []}
    ]
    redefinida = cliente.post(f"/professores/{corpo['id']}/redefinir-senha", headers=headers)
    assert redefinida.status_code == 200
    nova = redefinida.json()["senha_provisoria_texto"]
    assert cliente.post("/auth/login", json={"email": corpo["email"], "senha": nova}).status_code == 200
    assert cliente.post("/auth/login", json={"email": corpo["email"], "senha": senha}).status_code == 401
    for professor_id in (escola["id"], 999):
        assert cliente.post(f"/professores/{professor_id}/redefinir-senha", headers=headers).status_code == 404


def test_vinculo_professor_criar_alterar_remover_e_validar(cliente, criar_aluno_logado):
    escola = db.inserir_usuario("escola@escola.com", auth.gerar_hash("senha123"), "escola", None)
    headers = {"Authorization": f"Bearer {auth.criar_token(escola)}"}
    professor = cliente.post("/professores", json={"nome": "Carlos", "email": "carlos@escola.com"}, headers=headers)
    assert professor.status_code == 201
    professor_id = professor.json()["id"]
    dados = {"nome": "Python", "carga_horaria": 40, "professor_id": professor_id}
    criada = cliente.post("/disciplinas", json=dados, headers=headers)
    assert criada.status_code == 201
    disciplina = criada.json()
    assert disciplina["professor_id"] == professor_id and disciplina["professor_nome"] == "Carlos"
    rota = f"/disciplinas/{disciplina['id']}"
    alterada = cliente.patch(rota, json={"nome": "Python 2"}, headers=headers)
    assert alterada.status_code == 200 and alterada.json()["professor_id"] == professor_id
    assert cliente.get("/professores", headers=headers).json()[0]["disciplinas"] == [
        {"id": disciplina["id"], "nome": "Python 2"}
    ]
    listada = cliente.get("/disciplinas", headers=headers).json()["itens"][0]
    assert listada["professor_id"] == professor_id and listada["professor_nome"] == "Carlos"
    aluno, headers_aluno = criar_aluno_logado()
    aluno_id = cliente.get("/auth/me", headers=headers_aluno).json()["id"]
    for invalido, codigo in ((aluno_id, 422), (escola["id"], 422), (999, 404)):
        assert cliente.post("/disciplinas", json={**dados, "nome": "Inválida", "professor_id": invalido}, headers=headers).status_code == codigo
        assert cliente.patch(rota, json={"professor_id": invalido}, headers=headers).status_code == codigo
    for campos in ({"nome": None}, {"carga_horaria": None}, {}):
        assert cliente.patch(rota, json=campos, headers=headers).status_code == 422
    assert cliente.post("/disciplinas", json={**dados, "nome": "Nula", "professor_id": None}, headers=headers).status_code == 422
    removida = cliente.patch(rota, json={"professor_id": None}, headers=headers)
    assert removida.status_code == 200
    assert removida.json()["professor_id"] is None and removida.json()["professor_nome"] is None
    assert db.professor_da_disciplina(disciplina["id"]) is None
    assert cliente.get("/professores", headers=headers).json()[0]["disciplinas"] == []
    religada = cliente.patch(rota, json={"professor_id": professor_id}, headers=headers)
    assert religada.status_code == 200 and religada.json()["professor_nome"] == "Carlos"
    db.matricular(aluno["id"], disciplina["id"])
    cursada = cliente.get(f"/alunos/{aluno['id']}/disciplinas", headers=headers_aluno).json()[0]
    assert cursada["professor_id"] == professor_id and cursada["professor_nome"] == "Carlos"
    sem_professor = cliente.post("/disciplinas", json={"nome": "Redes", "carga_horaria": 30}, headers=headers)
    assert sem_professor.status_code == 201 and sem_professor.json()["professor_id"] is None


def test_auth_me_traz_nome_de_cada_perfil_sem_expor_senhas(cliente, criar_aluno_logado):
    escola = db.inserir_usuario("escola@escola.com", auth.gerar_hash("senha123"), "escola", None)
    db.executar("UPDATE usuarios SET nome = 'Secretaria' WHERE id = %s", (escola["id"],))
    headers_escola = {"Authorization": f"Bearer {auth.criar_token(escola)}"}
    criado = cliente.post("/professores", json={"nome": "Carlos", "email": "carlos@escola.com"}, headers=headers_escola)
    assert criado.status_code == 201
    login = cliente.post("/auth/login", json={"email": "carlos@escola.com", "senha": criado.json()["senha_provisoria_texto"]})
    assert login.status_code == 200
    headers_professor = {"Authorization": f"Bearer {login.json()['access_token']}"}
    _, headers_aluno = criar_aluno_logado()
    for headers, perfil, nome, provisoria in (
        (headers_escola, "escola", "Secretaria", False),
        (headers_professor, "professor", "Carlos", True),
        (headers_aluno, "aluno", "Ana", False),
    ):
        resposta = cliente.get("/auth/me", headers=headers)
        assert resposta.status_code == 200
        corpo = resposta.json()
        assert corpo["perfil"] == perfil and corpo["nome"] == nome and corpo["senha_provisoria"] is provisoria
        assert "senha_hash" not in corpo and "senha_provisoria_texto" not in corpo
        assert criado.json()["senha_provisoria_texto"] not in resposta.text
    trocada = cliente.post("/auth/trocar-senha", json={
        "senha_atual": criado.json()["senha_provisoria_texto"], "senha_nova": "nova1234",
    }, headers=headers_professor)
    assert trocada.status_code == 200
    assert cliente.get("/auth/me", headers=headers_professor).json()["senha_provisoria"] is False
    redefinida = cliente.post(f"/professores/{criado.json()['id']}/redefinir-senha", headers=headers_escola)
    assert redefinida.status_code == 200
    assert cliente.get("/auth/me", headers=headers_professor).json()["senha_provisoria"] is True
    assert cliente.post("/auth/login", json={"email": "carlos@escola.com", "senha": "nova1234"}).status_code == 401
    assert cliente.post("/auth/login", json={"email": "carlos@escola.com", "senha": redefinida.json()["senha_provisoria_texto"]}).status_code == 200


@pytest.mark.parametrize("sufixo", ["", "/boletim", "/boletim.csv", "/frequencia", "/situacao", "/disciplinas"])
def test_professor_so_pode_ver_aluno_matriculado_em_sua_disciplina(cliente, escola, professor_a, professor_b, criar_aluno_logado, sufixo):
    ana, headers_ana = criar_aluno_logado()
    bia, _ = criar_aluno_logado("Bia", "2", "bia@escola.com")
    db.matricular(ana["id"], professor_a["disciplina"]["id"])
    db.matricular(bia["id"], professor_b["disciplina"]["id"])
    propria = f"/alunos/{ana['id']}{sufixo}"
    outra = f"/alunos/{bia['id']}{sufixo}"
    assert cliente.get(propria, headers=professor_a["headers"]).status_code == 200
    assert cliente.get(outra, headers=professor_a["headers"]).status_code == 403
    assert cliente.get(outra, headers=professor_b["headers"]).status_code == 200
    assert cliente.get(propria, headers=professor_b["headers"]).status_code == 403
    assert cliente.get(propria, headers=headers_ana).status_code == 200
    assert cliente.get(outra, headers=headers_ana).status_code == 403
    assert cliente.get(propria, headers=escola).status_code == 200
    assert cliente.get(outra, headers=escola).status_code == 200


def test_novas_chaves_estrangeiras_preservam_disciplina_e_apagam_aviso(professor_a):
    usuario = professor_a["usuario"]
    disciplina = professor_a["disciplina"]
    aviso = db.executar_retornando(
        """INSERT INTO avisos (titulo, mensagem, data, disciplina_id, autor_id)
           VALUES ('Aviso', 'Mensagem', CURRENT_DATE, %s, %s) RETURNING *""",
        (disciplina["id"], usuario["id"]),
    )
    assert aviso["disciplina_id"] == disciplina["id"] and aviso["autor_id"] == usuario["id"]
    assert db.professor_da_disciplina(disciplina["id"]) == usuario["id"]
    db.executar("DELETE FROM usuarios WHERE id = %s", (usuario["id"],))
    assert db.buscar_disciplina(disciplina["id"])["nome"] == "Disciplina A"
    assert db.professor_da_disciplina(disciplina["id"]) is None
    salvo = db.consultar("SELECT * FROM avisos WHERE id = %s", (aviso["id"],), um=True)
    assert salvo["titulo"] == "Aviso" and salvo["autor_id"] is None
    db.excluir_disciplina(disciplina["id"])
    assert db.consultar("SELECT * FROM avisos WHERE id = %s", (aviso["id"],), um=True) is None
