import pytest
from psycopg2.errors import UniqueViolation

import db


def horario(dia=2, inicio="08:00", fim="09:40", sala_id=None):
    return {"dia_semana": dia, "hora_inicio": inicio, "hora_fim": fim, "sala_id": sala_id}


@pytest.mark.parametrize("recurso, nome", [("turmas", "1º A"), ("salas", "Sala 101")])
def test_turmas_e_salas_permissoes(cliente, escola, professor_a, criar_aluno_logado, recurso, nome):
    _, aluno_headers = criar_aluno_logado()
    # leitura: qualquer perfil logado (e só ele)
    assert cliente.get(f"/{recurso}").status_code == 401
    for headers in (escola, professor_a["headers"], aluno_headers):
        resposta = cliente.get(f"/{recurso}", headers=headers)
        assert resposta.status_code == 200 and resposta.json() == []
    # escrita: só a escola
    for headers, codigo in (({}, 401), (professor_a["headers"], 403), (aluno_headers, 403)):
        resposta = cliente.post(f"/{recurso}", json={"nome": nome}, headers=headers)
        assert resposta.status_code == codigo
        assert resposta.json() == {"detail": "Não autenticado" if codigo == 401 else "Sem permissão"}
    assert cliente.get(f"/{recurso}", headers=escola).json() == []
    criada = cliente.post(f"/{recurso}", json={"nome": nome}, headers=escola)
    assert criada.status_code == 201 and criada.json() == {"id": 1, "nome": nome}
    for headers in (escola, professor_a["headers"], aluno_headers):
        assert cliente.get(f"/{recurso}", headers=headers).json() == [{"id": 1, "nome": nome}]


@pytest.mark.parametrize("recurso, nomes, ordenados", [
    ("turmas", ["3º A", "1º A", "2º A"], ["1º A", "2º A", "3º A"]),
    ("salas", ["Sala 102", "Auditório", "Sala 101"], ["Auditório", "Sala 101", "Sala 102"]),
])
def test_turmas_e_salas_listam_por_nome(cliente, escola, recurso, nomes, ordenados):
    for nome in nomes:
        assert cliente.post(f"/{recurso}", json={"nome": nome}, headers=escola).status_code == 201
    resposta = cliente.get(f"/{recurso}", headers=escola)
    assert resposta.status_code == 200
    assert [item["nome"] for item in resposta.json()] == ordenados
    assert all(set(item) == {"id", "nome"} for item in resposta.json())


@pytest.mark.parametrize("recurso, repetida, mensagem", [
    ("turmas", "1º a", "Turma já cadastrada"), ("salas", "SALA 101", "Sala já cadastrada"),
])
def test_turma_e_sala_repetidas_dao_409_sem_diferenciar_maiusculas(cliente, escola, recurso, repetida, mensagem):
    original = "1º A" if recurso == "turmas" else "Sala 101"
    outra = "2º A" if recurso == "turmas" else "Sala 102"
    assert cliente.post(f"/{recurso}", json={"nome": original}, headers=escola).status_code == 201
    for nome in (original, repetida):
        resposta = cliente.post(f"/{recurso}", json={"nome": nome}, headers=escola)
        assert resposta.status_code == 409 and resposta.json() == {"detail": mensagem}
    assert len(cliente.get(f"/{recurso}", headers=escola).json()) == 1
    # ancora positiva: um nome diferente entra
    assert cliente.post(f"/{recurso}", json={"nome": outra}, headers=escola).status_code == 201
    assert len(cliente.get(f"/{recurso}", headers=escola).json()) == 2


@pytest.mark.parametrize("recurso, limite", [("turmas", 40), ("salas", 60)])
def test_turma_e_sala_validam_tamanho_do_nome(cliente, escola, recurso, limite):
    for invalido in ("", "   ", "x" * (limite + 1), None):
        resposta = cliente.post(f"/{recurso}", json={"nome": invalido}, headers=escola)
        assert resposta.status_code == 422
    assert cliente.post(f"/{recurso}", json={}, headers=escola).status_code == 422
    assert cliente.get(f"/{recurso}", headers=escola).json() == []
    valida = cliente.post(f"/{recurso}", json={"nome": "  " + "x" * limite + "  "}, headers=escola)
    assert valida.status_code == 201 and valida.json()["nome"] == "x" * limite


def test_disciplina_com_turma_e_sala_na_criacao_e_na_listagem(cliente, escola, professor_a):
    turma = db.inserir_turma("1º A")
    sala = db.inserir_sala("Sala 101")
    dados = {"nome": "Python", "carga_horaria": 40, "turma_id": turma["id"], "sala_id": sala["id"]}
    resposta = cliente.post("/disciplinas", json=dados, headers=escola)
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert (corpo["turma_id"], corpo["sala_id"]) == (turma["id"], sala["id"])
    assert (corpo["turma_nome"], corpo["sala_nome"]) == ("1º A", "Sala 101")
    # sem turma nem sala: tudo nulo
    sem = cliente.post("/disciplinas", json={"nome": "Redes", "carga_horaria": 30}, headers=escola)
    assert sem.status_code == 201
    assert [sem.json()[c] for c in ("turma_id", "sala_id", "turma_nome", "sala_nome")] == [None] * 4
    lista = cliente.get("/disciplinas?tamanho=100", headers=escola).json()["itens"]
    por_nome = {d["nome"]: d for d in lista}
    assert por_nome["Python"]["turma_nome"] == "1º A" and por_nome["Python"]["sala_nome"] == "Sala 101"
    assert por_nome["Redes"]["turma_id"] is None and por_nome["Redes"]["sala_nome"] is None
    assert por_nome["Disciplina A"]["turma_id"] is None


@pytest.mark.parametrize("campo, mensagem", [
    ("turma_id", "turma_id não encontrada"), ("sala_id", "sala_id não encontrada"),
])
def test_disciplina_com_turma_ou_sala_inexistente_da_422(cliente, escola, professor_a, campo, mensagem):
    turma = db.inserir_turma("1º A")
    sala = db.inserir_sala("Sala 101")
    existente = {"turma_id": turma["id"], "sala_id": sala["id"]}[campo]
    inexistente = cliente.post(
        "/disciplinas", json={"nome": "Python", "carga_horaria": 40, campo: 999}, headers=escola,
    )
    assert inexistente.status_code == 422 and inexistente.json() == {"detail": mensagem}
    assert db.consultar("SELECT * FROM disciplinas WHERE nome = 'Python'") == []
    criada = cliente.post(
        "/disciplinas", json={"nome": "Python", "carga_horaria": 40, campo: existente}, headers=escola,
    )
    assert criada.status_code == 201
    caminho = f"/disciplinas/{professor_a['disciplina']['id']}"
    anterior = db.buscar_disciplina(professor_a["disciplina"]["id"])
    resposta = cliente.patch(caminho, json={campo: 999}, headers=escola)
    assert resposta.status_code == 422 and resposta.json() == {"detail": mensagem}
    assert db.buscar_disciplina(professor_a["disciplina"]["id"]) == anterior
    corrigida = cliente.patch(caminho, json={campo: existente}, headers=escola)
    assert corrigida.status_code == 200 and corrigida.json()[campo] == existente


def test_patch_de_disciplina_troca_e_limpa_turma_e_sala(cliente, escola, professor_a):
    turma = db.inserir_turma("1º A")
    sala = db.inserir_sala("Sala 101")
    caminho = f"/disciplinas/{professor_a['disciplina']['id']}"
    resposta = cliente.patch(caminho, json={"turma_id": turma["id"], "sala_id": sala["id"]}, headers=escola)
    assert resposta.status_code == 200
    assert (resposta.json()["turma_nome"], resposta.json()["sala_nome"]) == ("1º A", "Sala 101")
    # os outros campos ficam como estavam
    assert resposta.json()["nome"] == "Disciplina A" and resposta.json()["professor_id"] == professor_a["usuario"]["id"]
    limpa = cliente.patch(caminho, json={"turma_id": None}, headers=escola)
    assert limpa.status_code == 200
    assert limpa.json()["turma_id"] is None and limpa.json()["turma_nome"] is None
    assert limpa.json()["sala_id"] == sala["id"]
    # permissão: professor não edita disciplina
    assert cliente.patch(caminho, json={"sala_id": None}, headers=professor_a["headers"]).status_code == 403


def test_mesmo_nome_so_em_turmas_diferentes(cliente, escola):
    turma_a = db.inserir_turma("1º A")
    turma_b = db.inserir_turma("2º A")
    def criar(turma_id=None):
        dados = {"nome": "Python", "carga_horaria": 40}
        if turma_id is not None:
            dados["turma_id"] = turma_id
        return cliente.post("/disciplinas", json=dados, headers=escola)
    assert criar(turma_a["id"]).status_code == 201
    assert criar(turma_b["id"]).status_code == 201  # outra turma: pode
    repetida = criar(turma_a["id"])
    assert repetida.status_code == 409 and repetida.json() == {"detail": "Disciplina já cadastrada"}
    assert criar().status_code == 201  # sem turma: uma vez só
    sem_turma = criar()
    assert sem_turma.status_code == 409 and sem_turma.json() == {"detail": "Disciplina já cadastrada"}
    assert len(db.consultar("SELECT * FROM disciplinas WHERE nome = 'Python'")) == 3
    # PATCH também respeita a unicidade
    outra = cliente.post("/disciplinas", json={"nome": "Redes", "carga_horaria": 30, "turma_id": turma_a["id"]}, headers=escola)
    colide = cliente.patch(f"/disciplinas/{outra.json()['id']}", json={"nome": "Python"}, headers=escola)
    assert colide.status_code == 409 and colide.json() == {"detail": "Disciplina já cadastrada"}
    livre = cliente.patch(f"/disciplinas/{outra.json()['id']}", json={"nome": "Python 2"}, headers=escola)
    assert livre.status_code == 200


def test_grade_devolve_e_grava_sala_do_item(cliente, escola, professor_a):
    sala = db.inserir_sala("Lab. de Informática")
    disciplina_id = professor_a["disciplina"]["id"]
    caminho = f"/disciplinas/{disciplina_id}/grade"
    itens = [horario(4, "10:00", "11:40", sala["id"]), horario(2)]
    resposta = cliente.put(caminho, json={"itens": itens}, headers=escola)
    assert resposta.status_code == 200
    assert resposta.json()["itens"] == [horario(2), horario(4, "10:00", "11:40", sala["id"])]
    assert cliente.get(caminho, headers=professor_a["headers"]).json() == [
        horario(2), horario(4, "10:00", "11:40", sala["id"]),
    ]
    # sala inexistente: 422 e nada muda
    invalida = cliente.put(caminho, json={"itens": [horario(3, sala_id=999)]}, headers=escola)
    assert invalida.status_code == 422 and invalida.json() == {"detail": "sala_id não encontrada"}
    assert db.listar_grade(disciplina_id) == [horario(2), horario(4, "10:00", "11:40", sala["id"])]
    # sem sala_id no corpo: item sem sala
    sem = cliente.put(caminho, json={"itens": [{"dia_semana": 3, "hora_inicio": "08:00", "hora_fim": "09:40"}]}, headers=escola)
    assert sem.status_code == 200 and sem.json()["itens"] == [horario(3)]


def test_apagar_turma_ou_sala_solta_a_disciplina(professor_a):
    turma = db.inserir_turma("1º A")
    sala = db.inserir_sala("Sala 101")
    disciplina_id = professor_a["disciplina"]["id"]
    db.atualizar_disciplina(disciplina_id, turma_id=turma["id"], sala_id=sala["id"])
    db.salvar_grade(disciplina_id, [horario(sala_id=sala["id"])])
    db.executar("DELETE FROM turmas WHERE id = %s", (turma["id"],))
    db.executar("DELETE FROM salas WHERE id = %s", (sala["id"],))
    disciplina = db.buscar_disciplina(disciplina_id)
    assert disciplina["turma_id"] is None and disciplina["sala_id"] is None
    assert db.listar_grade(disciplina_id) == [horario()]


def test_migracao_idempotente_preserva_turmas_salas_e_vinculos(professor_a):
    turma = db.inserir_turma("1º A")
    sala = db.inserir_sala("Sala 101")
    disciplina_id = professor_a["disciplina"]["id"]
    db.atualizar_disciplina(disciplina_id, turma_id=turma["id"], sala_id=sala["id"])
    db.salvar_grade(disciplina_id, [horario(sala_id=sala["id"])])
    antes = db.buscar_disciplina(disciplina_id)
    db.criar_tabelas()
    db.criar_tabelas()
    assert db.listar_turmas() == [turma] and db.listar_salas() == [sala]
    assert db.buscar_disciplina(disciplina_id) == antes
    assert db.listar_grade(disciplina_id) == [horario(sala_id=sala["id"])]


def test_migracao_troca_restricao_antiga_pela_unicidade_com_turma():
    db.executar("""
        DROP INDEX disciplinas_semestre_turma_nome;
        ALTER TABLE disciplinas ADD CONSTRAINT disciplinas_semestre_id_nome_key UNIQUE (semestre_id, nome);
    """)
    turma = db.inserir_turma("1º A")
    outra = db.inserir_turma("2º A")
    db.inserir_disciplina("Python", 40, None, turma["id"])
    with pytest.raises(UniqueViolation):  # no esquema antigo o nome nao podia repetir no semestre
        db.inserir_disciplina("Python", 40, None, outra["id"])
    db.criar_tabelas()
    db.criar_tabelas()
    restricoes = db.consultar("SELECT conname FROM pg_constraint WHERE conname = 'disciplinas_semestre_id_nome_key'")
    assert restricoes == []
    db.inserir_disciplina("Python", 40, None, outra["id"])
    with pytest.raises(UniqueViolation):
        db.inserir_disciplina("Python", 40, None, outra["id"])
    assert len(db.consultar("SELECT * FROM disciplinas WHERE nome = 'Python'")) == 2
