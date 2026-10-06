from datetime import date, timedelta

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


def test_disciplinas_lista_filtrada_com_paginacao_e_busca(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    disciplina_a = professor_a["disciplina"]
    disciplina_b = professor_b["disciplina"]
    outra_a = db.inserir_disciplina("Disciplina A2", 40, professor_a["usuario"]["id"])
    sem_professor = db.inserir_disciplina("Redes", 40)
    aluno, headers_aluno = criar_aluno_logado()
    db.matricular(aluno["id"], disciplina_a["id"])
    db.matricular(aluno["id"], disciplina_b["id"])
    for headers, ids in (
        (professor_a["headers"], [disciplina_a["id"], outra_a["id"]]),
        (professor_b["headers"], [disciplina_b["id"]]),
        (headers_aluno, [disciplina_a["id"], disciplina_b["id"]]),
        (escola, [disciplina_a["id"], disciplina_b["id"], outra_a["id"], sem_professor["id"]]),
    ):
        resposta = cliente.get("/disciplinas", headers=headers)
        assert resposta.status_code == 200
        assert [item["id"] for item in resposta.json()["itens"]] == ids
        assert resposta.json()["total"] == len(ids)
        for pagina, disciplina_id in enumerate(ids, 1):
            resposta = cliente.get(f"/disciplinas?pagina={pagina}&tamanho=1", headers=headers)
            assert resposta.status_code == 200
            assert [item["id"] for item in resposta.json()["itens"]] == [disciplina_id]
            assert resposta.json()["total"] == len(ids)
            assert resposta.json()["pagina"] == pagina and resposta.json()["tamanho"] == 1
        alem = cliente.get(f"/disciplinas?pagina={len(ids) + 1}&tamanho=1", headers=headers)
        assert alem.status_code == 200
        assert alem.json()["itens"] == [] and alem.json()["total"] == len(ids)
    for headers, ids in (
        (professor_a["headers"], [disciplina_a["id"], outra_a["id"]]),
        (professor_b["headers"], []),
        (headers_aluno, [disciplina_a["id"]]),
        (escola, [disciplina_a["id"], outra_a["id"]]),
    ):
        busca = cliente.get("/disciplinas?q=disciplina a&tamanho=1", headers=headers)
        assert busca.status_code == 200
        assert busca.json()["total"] == len(ids)
        assert [item["id"] for item in busca.json()["itens"]] == ids[:1]
    assert cliente.get("/disciplinas").status_code == 401


@pytest.mark.parametrize("recurso", ["grade", "alunos"])
def test_leitura_de_disciplina_exige_escopo(cliente, escola, professor_a, professor_b, criar_aluno_logado, recurso):
    aluno_a, headers_aluno = criar_aluno_logado()
    aluno_b = db.inserir_aluno("Bia", 21, "2", 0)
    disciplina_a = professor_a["disciplina"]["id"]
    disciplina_b = professor_b["disciplina"]["id"]
    db.matricular(aluno_a["id"], disciplina_a)
    db.matricular(aluno_b["id"], disciplina_b)
    grade_a = [{"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:00"}]
    grade_b = [{"dia_semana": 2, "hora_inicio": "09:00", "hora_fim": "10:00"}]
    db.salvar_grade(disciplina_a, grade_a)
    db.salvar_grade(disciplina_b, grade_b)
    for professor, propria, outra, aluno, grade in (
        (professor_a, disciplina_a, disciplina_b, aluno_a, grade_a),
        (professor_b, disciplina_b, disciplina_a, aluno_b, grade_b),
    ):
        rota = f"/disciplinas/{propria}/{recurso}"
        resposta = cliente.get(rota, headers=professor["headers"])
        assert resposta.status_code == 200
        if recurso == "grade":
            assert resposta.json() == grade
        else:
            assert [item["id"] for item in resposta.json()] == [aluno["id"]]
        negada = cliente.get(f"/disciplinas/{outra}/{recurso}", headers=professor["headers"])
        assert negada.status_code == 403
        assert negada.json()["detail"] == "Sem permissão para esta disciplina"
        resposta_escola = cliente.get(rota, headers=escola)
        assert resposta_escola.status_code == 200 and resposta_escola.json() == resposta.json()
        assert cliente.get("/disciplinas/999/" + recurso, headers=professor["headers"]).status_code == 404
    assert cliente.get("/disciplinas/999/" + recurso, headers=escola).status_code == 404
    if recurso == "grade":
        resposta = cliente.get(f"/disciplinas/{disciplina_a}/grade", headers=headers_aluno)
        assert resposta.status_code == 200 and resposta.json() == grade_a
        negada = cliente.get(f"/disciplinas/{disciplina_b}/grade", headers=headers_aluno)
        assert negada.status_code == 403
        assert negada.json()["detail"] == "Sem permissão para esta disciplina"
        assert cliente.get("/disciplinas/999/grade", headers=headers_aluno).status_code == 404
    else:
        assert cliente.get(f"/disciplinas/{disciplina_a}/alunos", headers=headers_aluno).status_code == 403
    assert cliente.get(f"/disciplinas/{disciplina_a}/{recurso}").status_code == 401


def test_listas_de_disciplinas_vazias_sem_vinculo(cliente, escola, professor_a, criar_aluno_logado):
    aluno, headers_aluno = criar_aluno_logado()
    disciplina = professor_a["disciplina"]["id"]
    db.matricular(aluno["id"], disciplina)
    for headers in (professor_a["headers"], headers_aluno):
        resposta = cliente.get("/disciplinas", headers=headers)
        assert resposta.status_code == 200
        assert [item["id"] for item in resposta.json()["itens"]] == [disciplina]
        assert resposta.json()["total"] == 1
    db.desmatricular(aluno["id"], disciplina)
    db.atualizar_disciplina(disciplina, professor_id=None)
    for headers in (professor_a["headers"], headers_aluno):
        resposta = cliente.get("/disciplinas", headers=headers)
        assert resposta.status_code == 200
        assert resposta.json() == {"itens": [], "total": 0, "pagina": 1, "tamanho": 10}
    resposta_escola = cliente.get("/disciplinas", headers=escola)
    assert resposta_escola.status_code == 200
    assert [item["id"] for item in resposta_escola.json()["itens"]] == [disciplina]


def test_alunos_lista_filtrada_sem_duplicar_com_busca_filtros_e_paginacao(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    ana = db.inserir_aluno("Ana", 20, "M-ALVO-1", 8)
    bia = db.inserir_aluno("Bia", 30, "M-ALVO-2", 9)
    caio = db.inserir_aluno("Caio", 25, "M003", 9)
    davi = db.inserir_aluno("Davi", 18, "M004", 5)
    livre = db.inserir_aluno("Livre", 40, "M005", 10)
    outra_a = db.inserir_disciplina("Disciplina A2", 40, professor_a["usuario"]["id"])
    for aluno in (ana, caio, davi):
        db.matricular(aluno["id"], professor_a["disciplina"]["id"])
    db.matricular(caio["id"], outra_a["id"])
    for aluno in (bia, caio):
        db.matricular(aluno["id"], professor_b["disciplina"]["id"])
    for headers, ids in (
        (professor_a["headers"], [ana["id"], caio["id"], davi["id"]]),
        (professor_b["headers"], [bia["id"], caio["id"]]),
        (escola, [ana["id"], bia["id"], caio["id"], davi["id"], livre["id"]]),
    ):
        resposta = cliente.get("/alunos", headers=headers)
        assert resposta.status_code == 200
        assert [item["id"] for item in resposta.json()["itens"]] == ids
        assert resposta.json()["total"] == len(ids)
        for pagina, aluno_id in enumerate(ids, 1):
            resposta = cliente.get(f"/alunos?pagina={pagina}&tamanho=1", headers=headers)
            assert resposta.status_code == 200
            assert [item["id"] for item in resposta.json()["itens"]] == [aluno_id]
            assert resposta.json()["total"] == len(ids)
            assert resposta.json()["pagina"] == pagina and resposta.json()["tamanho"] == 1
        alem = cliente.get(f"/alunos?pagina={len(ids) + 1}&tamanho=1", headers=headers)
        assert alem.status_code == 200
        assert alem.json()["itens"] == [] and alem.json()["total"] == len(ids)
    for query, ids_a, ids_b, ids_escola in (
        ("q=caio", [caio["id"]], [caio["id"]], [caio["id"]]),
        ("q=m-alvo", [ana["id"]], [bia["id"]], [ana["id"], bia["id"]]),
        ("idade_minima=25", [caio["id"]], [bia["id"], caio["id"]], [bia["id"], caio["id"], livre["id"]]),
        ("media_minima=8", [ana["id"], caio["id"]], [bia["id"], caio["id"]], [ana["id"], bia["id"], caio["id"], livre["id"]]),
        ("q=a&idade_minima=25&media_minima=8", [caio["id"]], [bia["id"], caio["id"]], [bia["id"], caio["id"]]),
    ):
        for headers, ids in ((professor_a["headers"], ids_a), (professor_b["headers"], ids_b), (escola, ids_escola)):
            resposta = cliente.get(f"/alunos?{query}&tamanho=1", headers=headers)
            assert resposta.status_code == 200
            assert resposta.json()["total"] == len(ids)
            assert [item["id"] for item in resposta.json()["itens"]] == ids[:1]
    for headers, nome in ((professor_a["headers"], "Bia"), (professor_b["headers"], "Ana")):
        resposta = cliente.get(f"/alunos?q={nome}", headers=headers)
        assert resposta.status_code == 200
        assert resposta.json() == {"itens": [], "total": 0, "pagina": 1, "tamanho": 10}
        permitida = cliente.get(f"/alunos?q={nome}", headers=escola)
        assert permitida.status_code == 200 and permitida.json()["itens"][0]["nome"] == nome
    db.atualizar_disciplina(professor_a["disciplina"]["id"], professor_id=None)
    db.atualizar_disciplina(outra_a["id"], professor_id=None)
    resposta = cliente.get("/alunos", headers=professor_a["headers"])
    assert resposta.status_code == 200
    assert resposta.json() == {"itens": [], "total": 0, "pagina": 1, "tamanho": 10}
    _, headers_aluno = criar_aluno_logado("Eva", "6", "eva@escola.com")
    assert cliente.get("/alunos", headers=escola).status_code == 200
    assert cliente.get("/alunos", headers=headers_aluno).status_code == 403
    assert cliente.get("/alunos").status_code == 401


def test_semestre_atual_aberto_a_todos_os_autenticados(cliente, escola, professor_a, criar_aluno_logado, semestre):
    _, headers_aluno = criar_aluno_logado()
    for headers in (escola, professor_a["headers"], headers_aluno):
        resposta = cliente.get("/semestres/atual", headers=headers)
        assert resposta.status_code == 200
        assert resposta.json()["id"] == semestre["id"]
        assert resposta.json()["nome"] == "Teste"
    assert cliente.get("/semestres/atual").status_code == 401
    db.encerrar_semestre(semestre["id"])
    for headers in (escola, professor_a["headers"], headers_aluno):
        resposta = cliente.get("/semestres/atual", headers=headers)
        assert resposta.status_code == 404
        assert resposta.json()["detail"] == "Semestre ativo não encontrado"


@pytest.mark.parametrize("metodo, rota, dados, codigo", [
    ("POST", "/disciplinas/{disciplina_id}/aulas", "extra", 201),
    ("PATCH", "/aulas/{aula_id}", "cancelar", 200),
    ("PATCH", "/aulas/{aula_id}", "remarcar", 200),
    ("PUT", "/disciplinas/{disciplina_id}/chamada", "chamada", 204),
    ("GET", "/disciplinas/{disciplina_id}/chamada", "dia", 200),
    ("GET", "/disciplinas/{disciplina_id}/aulas", None, 200),
    ("GET", "/disciplinas/{disciplina_id}/frequencia", None, 200),
    ("GET", "/disciplinas/{disciplina_id}/frequencia.csv", None, 200),
    ("POST", "/disciplinas/{disciplina_id}/avaliacoes", "avaliacao", 201),
    ("GET", "/disciplinas/{disciplina_id}/avaliacoes", None, 200),
    ("DELETE", "/avaliacoes/{avaliacao_id}", None, 204),
    ("PUT", "/avaliacoes/{avaliacao_id}/notas/{aluno_id}", "nota", 204),
    ("DELETE", "/avaliacoes/{avaliacao_id}/notas/{aluno_id}", None, 204),
])
def test_operacao_exige_disciplina_do_professor(cliente, escola, professor_a, professor_b, criar_aluno_logado, metodo, rota, dados, codigo):
    aluno, headers_aluno = criar_aluno_logado()
    hoje = date.today()
    recursos = []
    for professor in (professor_a, professor_b):
        disciplina_id = professor["disciplina"]["id"]
        db.matricular(aluno["id"], disciplina_id)
        aula = db.inserir_aula(disciplina_id, hoje)
        avaliacao = db.inserir_avaliacao(disciplina_id, "P1", 40)
        if "notas" in rota and metodo == "DELETE":
            db.lancar_nota(avaliacao["id"], aluno["id"], 7)
        if metodo == "GET":
            db.registrar_chamada(disciplina_id, hoje, [{"aluno_id": aluno["id"], "presente": True}])
        recursos.append({"disciplina_id": disciplina_id, "aula_id": aula["id"],
                         "avaliacao_id": avaliacao["id"], "aluno_id": aluno["id"]})
    argumentos = {
        None: {},
        "extra": {"json": {"data": (hoje + timedelta(days=1)).isoformat()}},
        "cancelar": {"json": {"status": "cancelada"}},
        "remarcar": {"json": {"data": (hoje + timedelta(days=1)).isoformat()}},
        "chamada": {"json": {"data": hoje.isoformat(), "presencas": [{"aluno_id": aluno["id"], "presente": True}]}},
        "dia": {"params": {"data": hoje.isoformat()}},
        "avaliacao": {"json": {"nome": "P2", "peso": 20}},
        "nota": {"json": {"valor": 8}},
    }[dados]
    propria = rota.format(**recursos[0])
    outra = rota.format(**recursos[1])
    permitida = cliente.request(metodo, propria, headers=professor_a["headers"], **argumentos)
    assert permitida.status_code == codigo
    antes = {tabela: db.consultar(f"SELECT * FROM {tabela} ORDER BY 1, 2")
             for tabela in ("aulas", "presencas", "avaliacoes", "notas")}
    negada = cliente.request(metodo, outra, headers=professor_a["headers"], **argumentos)
    assert negada.status_code == 403
    assert negada.json()["detail"] == "Sem permissão para esta disciplina"
    assert cliente.request(metodo, outra, headers=headers_aluno, **argumentos).status_code == 403
    assert {tabela: db.consultar(f"SELECT * FROM {tabela} ORDER BY 1, 2") for tabela in antes} == antes
    permitida_escola = cliente.request(metodo, outra, headers=escola, **argumentos)
    assert permitida_escola.status_code == codigo
    if metodo == "GET":
        for resposta, recurso in ((permitida, recursos[0]), (permitida_escola, recursos[1])):
            if rota.endswith("/chamada"):
                assert resposta.json() == [{"aluno_id": aluno["id"], "presente": True}]
            elif rota.endswith("/aulas"):
                assert [item["id"] for item in resposta.json()] == [recurso["aula_id"]]
            elif rota.endswith("/frequencia"):
                assert [(item["id"], item["percentual"]) for item in resposta.json()] == [(aluno["id"], 100)]
            elif rota.endswith("/frequencia.csv"):
                assert f"{aluno['matricula']};Ana;1;1;100.0" in resposta.content.decode("utf-8-sig")
            else:
                assert [item["id"] for item in resposta.json()] == [recurso["avaliacao_id"]]
    inexistente = rota.format(disciplina_id=999, aula_id=999, avaliacao_id=999, aluno_id=aluno["id"])
    assert cliente.request(metodo, inexistente, headers=professor_a["headers"], **argumentos).status_code == 404


@pytest.mark.parametrize("rota", ["/agenda", "/agenda/mes"])
def test_agenda_filtra_aulas_por_professor(cliente, escola, professor_a, professor_b, criar_aluno_logado, rota):
    _, headers_aluno = criar_aluno_logado()
    inicio = date.today().replace(day=1)
    aula_a = db.inserir_aula(professor_a["disciplina"]["id"], inicio)
    aula_b = db.inserir_aula(professor_b["disciplina"]["id"], inicio)
    outra_b = db.inserir_aula(professor_b["disciplina"]["id"], inicio + timedelta(days=1))
    params = {"data": inicio.isoformat()} if rota == "/agenda" else {"mes": inicio.strftime("%Y-%m")}
    for headers, ids in (
        (professor_a["headers"], [aula_a["id"]]),
        (professor_b["headers"], [aula_b["id"]] if rota == "/agenda" else [aula_b["id"], outra_b["id"]]),
        (escola, [aula_a["id"], aula_b["id"]] if rota == "/agenda" else [aula_a["id"], aula_b["id"], outra_b["id"]]),
    ):
        resposta = cliente.get(rota, params=params, headers=headers)
        assert resposta.status_code == 200
        aulas = resposta.json() if rota == "/agenda" else [aula for dia in resposta.json() for aula in dia["aulas"]]
        assert [aula["aula_id"] for aula in aulas] == ids
        if rota == "/agenda/mes" and headers == professor_a["headers"]:
            assert [dia["data"] for dia in resposta.json()] == [inicio.isoformat()]
    assert cliente.get(rota, params=params, headers=headers_aluno).status_code == 403
    db.atualizar_disciplina(professor_a["disciplina"]["id"], professor_id=None)
    vazia = cliente.get(rota, params=params, headers=professor_a["headers"])
    assert vazia.status_code == 200 and vazia.json() == []
    assert cliente.get(rota, params=params, headers=escola).status_code == 200


def test_pendentes_filtra_avaliacoes_por_professor(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    aluno, headers_aluno = criar_aluno_logado()
    disciplina_a = professor_a["disciplina"]["id"]
    disciplina_b = professor_b["disciplina"]["id"]
    for disciplina_id in (disciplina_a, disciplina_b):
        db.matricular(aluno["id"], disciplina_id)
    completa = db.inserir_avaliacao(disciplina_a, "P1", 40)
    pendente_a = db.inserir_avaliacao(disciplina_a, "P2", 60)
    pendente_b = db.inserir_avaliacao(disciplina_b, "P1", 100)
    db.lancar_nota(completa["id"], aluno["id"], 8)
    for headers, ids in (
        (professor_a["headers"], [pendente_a["id"]]),
        (professor_b["headers"], [pendente_b["id"]]),
        (escola, [pendente_a["id"], pendente_b["id"]]),
    ):
        resposta = cliente.get("/avaliacoes/pendentes", headers=headers)
        assert resposta.status_code == 200
        assert [item["avaliacao"]["id"] for item in resposta.json()] == ids
    assert cliente.get("/avaliacoes/pendentes", headers=headers_aluno).status_code == 403
    db.lancar_nota(pendente_a["id"], aluno["id"], 9)
    vazia = cliente.get("/avaliacoes/pendentes", headers=professor_a["headers"])
    assert vazia.status_code == 200 and vazia.json() == []
    assert cliente.get("/avaliacoes/pendentes", headers=escola).json()[0]["avaliacao"]["id"] == pendente_b["id"]


def test_dashboard_calcula_so_disciplinas_e_matriculados_do_professor(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    ana, headers_aluno = criar_aluno_logado()
    bia = db.inserir_aluno("Bia", 20, "2", 0)
    caio = db.inserir_aluno("Caio", 20, "3", 0)
    davi = db.inserir_aluno("Davi", 20, "4", 0)
    db.inserir_aluno("Livre", 20, "5", 0)
    disciplina_a = professor_a["disciplina"]["id"]
    outra_a = db.inserir_disciplina("Disciplina A2", 40, professor_a["usuario"]["id"])["id"]
    disciplina_b = professor_b["disciplina"]["id"]
    db.inserir_disciplina("Sem professor", 40)
    for disciplina_id, alunos in ((disciplina_a, (ana, bia, davi)), (outra_a, (ana,)), (disciplina_b, (ana, caio))):
        for aluno in alunos:
            db.matricular(aluno["id"], disciplina_id)
    for disciplina_id, nome, peso, notas in (
        (disciplina_a, "P1", 40, ((ana, 10), (bia, 4))),
        (disciplina_a, "P2", 60, ((ana, 5), (bia, 4))),
        (outra_a, "P1", 100, ((ana, 9),)),
        (disciplina_b, "P1", 100, ((ana, 2), (caio, 2))),
    ):
        avaliacao = db.inserir_avaliacao(disciplina_id, nome, peso)
        for aluno, nota in notas:
            db.lancar_nota(avaliacao["id"], aluno["id"], nota)
    hoje = date.today()
    for dia in (hoje, hoje + timedelta(days=1)):
        for disciplina_id, presencas in (
            (disciplina_a, [{"aluno_id": ana["id"], "presente": True},
                            {"aluno_id": bia["id"], "presente": dia == hoje},
                            {"aluno_id": davi["id"], "presente": True}]),
            (outra_a, [{"aluno_id": ana["id"], "presente": dia == hoje}]),
            (disciplina_b, [{"aluno_id": ana["id"], "presente": False},
                            {"aluno_id": caio["id"], "presente": True}]),
        ):
            db.registrar_chamada(disciplina_id, dia, presencas)
    sem_chamada = db.inserir_aula(disciplina_a, hoje + timedelta(days=2))
    cancelada = db.inserir_aula(disciplina_a, hoje + timedelta(days=3))
    db.registrar_chamada(disciplina_a, cancelada["data"], [{"aluno_id": ana["id"], "presente": False}])
    db.atualizar_aula(cancelada["id"], status="cancelada")
    assert sem_chamada["status"] == "agendada"
    for headers, total_alunos, total_disciplinas, media, frequencia, ranking, risco in (
        (professor_a["headers"], 3, 2, 6, 75, [(ana["id"], 8, 75), (bia["id"], 4, 50)], [bia["id"]]),
        (professor_b["headers"], 2, 1, 2, 50, [(ana["id"], 2, 0), (caio["id"], 2, 100)], [ana["id"], caio["id"]]),
        (escola, 5, 4, 4, 75, [(ana["id"], 6, 50), (bia["id"], 4, 50), (caio["id"], 2, 100)], [ana["id"], bia["id"], caio["id"]]),
    ):
        resposta = cliente.get("/dashboard", headers=headers)
        assert resposta.status_code == 200
        painel = resposta.json()
        assert painel["total_alunos"] == total_alunos and painel["total_disciplinas"] == total_disciplinas
        assert painel["media_turma"] == media and painel["frequencia_media"] == frequencia
        assert [(aluno["id"], aluno["media_geral"], aluno["frequencia_geral"]) for aluno in painel["ranking"]] == ranking
        assert [aluno["id"] for aluno in painel["alunos_em_risco"]] == risco
    assert cliente.get("/dashboard", headers=headers_aluno).status_code == 403
    db.atualizar_disciplina(disciplina_a, professor_id=None)
    db.atualizar_disciplina(outra_a, professor_id=None)
    vazia = cliente.get("/dashboard", headers=professor_a["headers"])
    assert vazia.status_code == 200
    assert vazia.json() == {"total_alunos": 0, "total_disciplinas": 0, "media_turma": None,
                           "frequencia_media": None, "alunos_em_risco": [], "ranking": []}
    assert cliente.get("/dashboard", headers=escola).json()["total_alunos"] == 5


def test_criacao_de_aviso_exige_destino_do_professor_e_grava_autor(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    _, headers_aluno = criar_aluno_logado()
    dados = {"titulo": "Aviso", "mensagem": "Mensagem", "data": "2026-10-06"}
    disciplina_a = professor_a["disciplina"]["id"]
    disciplina_b = professor_b["disciplina"]["id"]
    criado = cliente.post("/avisos", json={**dados, "disciplina_id": disciplina_a}, headers=professor_a["headers"])
    assert criado.status_code == 201
    aviso = criado.json()
    assert aviso["disciplina_id"] == disciplina_a
    assert aviso["disciplina_nome"] == "Disciplina A" and aviso["autor_nome"] == "Professor A"
    salvo = db.consultar("SELECT * FROM avisos WHERE id = %s", (aviso["id"],), um=True)
    assert salvo["autor_id"] == professor_a["usuario"]["id"] and salvo["disciplina_id"] == disciplina_a
    for campos in ({}, {"disciplina_id": None}, {"disciplina_id": disciplina_b}):
        negada = cliente.post("/avisos", json={**dados, **campos}, headers=professor_a["headers"])
        assert negada.status_code == 403
        assert negada.json()["detail"] == "Sem permissão para esta disciplina"
    assert cliente.post("/avisos", json={**dados, "disciplina_id": "invalida"}, headers=professor_a["headers"]).status_code == 422
    for headers in (escola, professor_a["headers"]):
        inexistente = cliente.post("/avisos", json={**dados, "disciplina_id": 999}, headers=headers)
        assert inexistente.status_code == 404 and inexistente.json()["detail"] == "Disciplina não encontrada"
    assert cliente.post("/avisos", json={**dados, "disciplina_id": disciplina_a}, headers=headers_aluno).status_code == 403
    assert cliente.get("/avisos", headers=escola).json()["total"] == 1
    for campos, nome in (({}, None), ({"disciplina_id": disciplina_a}, "Disciplina A"), ({"disciplina_id": disciplina_b}, "Disciplina B")):
        criado_escola = cliente.post("/avisos", json={**dados, **campos}, headers=escola)
        assert criado_escola.status_code == 201
        corpo = criado_escola.json()
        assert corpo["disciplina_id"] == campos.get("disciplina_id") and corpo["disciplina_nome"] == nome
        assert corpo["autor_nome"] == "Secretaria"
        autor = db.consultar("SELECT autor_id FROM avisos WHERE id = %s", (corpo["id"],), um=True)
        assert db.buscar_usuario(autor["autor_id"])["perfil"] == "escola"


def test_avisos_listam_so_gerais_e_disciplinas_visiveis_com_busca_e_paginacao(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    aluno, headers_aluno = criar_aluno_logado()
    _, headers_livre = criar_aluno_logado("Bia", "2", "bia@escola.com")
    disciplina_a = professor_a["disciplina"]["id"]
    disciplina_b = professor_b["disciplina"]["id"]
    outra_a = db.inserir_disciplina("Disciplina A2", 40, professor_a["usuario"]["id"])["id"]
    sem_professor = db.inserir_disciplina("Redes", 40)["id"]
    db.matricular(aluno["id"], disciplina_a)
    db.matricular(aluno["id"], sem_professor)
    ids = []
    for i, (disciplina_id, headers) in enumerate((
        (None, escola), (disciplina_a, professor_a["headers"]), (disciplina_b, professor_b["headers"]),
        (outra_a, escola), (sem_professor, escola),
    ), 1):
        dados = {"titulo": f"Aviso {i}", "mensagem": "Mensagem", "data": f"2026-10-0{i}"}
        if disciplina_id is not None:
            dados["disciplina_id"] = disciplina_id
        criado = cliente.post("/avisos", json=dados, headers=headers)
        assert criado.status_code == 201
        ids.append(criado.json()["id"])
    geral, aviso_a, aviso_b, aviso_a2, redes = ids
    for headers, esperados, nomes, disciplinas in (
        (escola, [redes, aviso_a2, aviso_b, aviso_a, geral], ["Secretaria", "Secretaria", "Professor B", "Professor A", "Secretaria"],
         ["Redes", "Disciplina A2", "Disciplina B", "Disciplina A", None]),
        (professor_a["headers"], [aviso_a2, aviso_a, geral], ["Secretaria", "Professor A", "Secretaria"],
         ["Disciplina A2", "Disciplina A", None]),
        (professor_b["headers"], [aviso_b, geral], ["Professor B", "Secretaria"], ["Disciplina B", None]),
        (headers_aluno, [redes, aviso_a, geral], ["Secretaria", "Professor A", "Secretaria"], ["Redes", "Disciplina A", None]),
        (headers_livre, [geral], ["Secretaria"], [None]),
    ):
        resposta = cliente.get("/avisos", headers=headers)
        assert resposta.status_code == 200
        corpo = resposta.json()
        assert [item["id"] for item in corpo["itens"]] == esperados and corpo["total"] == len(esperados)
        assert [item["autor_nome"] for item in corpo["itens"]] == nomes
        assert [item["disciplina_nome"] for item in corpo["itens"]] == disciplinas
        for pagina, aviso_id in enumerate(esperados, 1):
            pagina_aviso = cliente.get(f"/avisos?q=AVISO&pagina={pagina}&tamanho=1", headers=headers)
            assert pagina_aviso.status_code == 200
            corpo = pagina_aviso.json()
            assert [item["id"] for item in corpo["itens"]] == [aviso_id] and corpo["total"] == len(esperados)
            assert corpo["pagina"] == pagina and corpo["tamanho"] == 1
        alem = cliente.get(f"/avisos?pagina={len(esperados) + 1}&tamanho=1", headers=headers)
        assert alem.status_code == 200
        assert alem.json()["itens"] == [] and alem.json()["total"] == len(esperados)
    for headers, esperados in ((professor_a["headers"], []), (professor_b["headers"], [aviso_b]),
                              (headers_aluno, []), (escola, [aviso_b])):
        busca = cliente.get("/avisos?q=aviso 3", headers=headers)
        assert busca.status_code == 200
        assert [item["id"] for item in busca.json()["itens"]] == esperados and busca.json()["total"] == len(esperados)
    db.atualizar_disciplina(disciplina_a, professor_id=None)
    db.atualizar_disciplina(outra_a, professor_id=None)
    assert [item["id"] for item in cliente.get("/avisos", headers=professor_a["headers"]).json()["itens"]] == [geral]
    db.desmatricular(aluno["id"], disciplina_a)
    assert [item["id"] for item in cliente.get("/avisos", headers=headers_aluno).json()["itens"]] == [redes, geral]


@pytest.mark.parametrize("metodo,codigo", [("PATCH", 200), ("DELETE", 204)])
def test_aviso_so_autor_professor_ou_escola_altera(cliente, escola, professor_a, professor_b, criar_aluno_logado, metodo, codigo):
    _, headers_aluno = criar_aluno_logado()
    dados = {"titulo": "Aviso", "mensagem": "Mensagem", "data": "2026-10-06"}
    avisos = []
    for disciplina_id, headers in (
        (professor_a["disciplina"]["id"], professor_a["headers"]),
        (professor_b["disciplina"]["id"], professor_b["headers"]),
        (None, escola), (professor_a["disciplina"]["id"], escola),
    ):
        corpo = {**dados, "disciplina_id": disciplina_id} if disciplina_id is not None else dados
        criado = cliente.post("/avisos", json=corpo, headers=headers)
        assert criado.status_code == 201
        avisos.append(criado.json())
    legado = db.inserir_aviso("Legado", "Mensagem", "2026-10-06")
    avisos.append(legado)
    argumentos = {"json": {"titulo": "Editado", "mensagem": "Nova mensagem", "data": "2026-10-07"}} if metodo == "PATCH" else {}
    proprio = f"/avisos/{avisos[0]['id']}"
    assert cliente.request(metodo, proprio, headers=headers_aluno, **argumentos).status_code == 403
    # A autoria continua autorizando mesmo depois de remover o vinculo da disciplina.
    db.atualizar_disciplina(professor_a["disciplina"]["id"], professor_id=None)
    permitida = cliente.request(metodo, proprio, headers=professor_a["headers"], **argumentos)
    assert permitida.status_code == codigo
    if metodo == "PATCH":
        assert permitida.json()["titulo"] == "Editado" and permitida.json()["mensagem"] == "Nova mensagem"
        assert permitida.json()["data"] == "2026-10-07"
        assert permitida.json()["disciplina_id"] == professor_a["disciplina"]["id"]
        assert permitida.json()["disciplina_nome"] == "Disciplina A" and permitida.json()["autor_nome"] == "Professor A"
    else:
        assert db.consultar("SELECT * FROM avisos WHERE id = %s", (avisos[0]["id"],), um=True) is None
    for aviso, autor_nome in zip(avisos[1:], ("Professor B", "Secretaria", "Secretaria", None)):
        rota = f"/avisos/{aviso['id']}"
        antes = db.consultar("SELECT * FROM avisos WHERE id = %s", (aviso["id"],), um=True)
        negada = cliente.request(metodo, rota, headers=professor_a["headers"], **argumentos)
        assert negada.status_code == 403 and negada.json()["detail"] == "Sem permissão"
        assert db.consultar("SELECT * FROM avisos WHERE id = %s", (aviso["id"],), um=True) == antes
        permitida_escola = cliente.request(metodo, rota, headers=escola, **argumentos)
        assert permitida_escola.status_code == codigo
        if metodo == "PATCH":
            assert permitida_escola.json()["titulo"] == "Editado"
            assert permitida_escola.json()["disciplina_id"] == antes["disciplina_id"]
            assert permitida_escola.json()["autor_nome"] == autor_nome
        else:
            assert db.consultar("SELECT * FROM avisos WHERE id = %s", (aviso["id"],), um=True) is None
    for headers in (escola, professor_a["headers"]):
        inexistente = cliente.request(metodo, "/avisos/999", headers=headers, **argumentos)
        assert inexistente.status_code == 404 and inexistente.json()["detail"] == "Aviso não encontrado"
