from datetime import date, timedelta

import pytest

import db


def grade(cliente, escola, disciplina_id, dia=5, inicio="13:30", fim="15:10"):
    resposta = cliente.put(f"/disciplinas/{disciplina_id}/grade", headers=escola, json={
        "itens": [{"dia_semana": dia, "hora_inicio": inicio, "hora_fim": fim}],
    })
    assert resposta.status_code == 200


def matricular(cliente, escola, aluno_id, disciplina_id):
    return cliente.post(f"/alunos/{aluno_id}/matricular/{disciplina_id}", headers=escola)


def avaliacao(cliente, headers, disciplina_id, nome="Extra 1"):
    resposta = cliente.post(f"/disciplinas/{disciplina_id}/avaliacoes", headers=headers,
                            json={"nome": nome, "periodo_id": "p1"})
    assert resposta.status_code == 201
    return resposta.json()


def test_choque_recusa_e_encostar_aceita(cliente, escola, professor_a, professor_b):
    aluno = db.inserir_aluno("Ana", 20, "1")
    da, db_id = professor_a["disciplina"]["id"], professor_b["disciplina"]["id"]
    grade(cliente, escola, da)
    grade(cliente, escola, db_id, inicio="14:00", fim="15:40")
    assert matricular(cliente, escola, aluno["id"], da).status_code == 201
    resposta = matricular(cliente, escola, aluno["id"], db_id)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Ana já está em Disciplina A neste horário (sexta, 13:30–15:10)."}
    assert not db.aluno_matriculado(aluno["id"], db_id)
    grade(cliente, escola, db_id, inicio="15:10", fim="16:00")
    assert matricular(cliente, escola, aluno["id"], db_id).status_code == 201
    assert db.aluno_matriculado(aluno["id"], db_id)


def test_choque_so_no_mesmo_dia_e_semestre(cliente, escola, professor_a, professor_b, semestre):
    aluno = db.inserir_aluno("Ana", 20, "1")
    da, db_id = professor_a["disciplina"]["id"], professor_b["disciplina"]["id"]
    grade(cliente, escola, da)
    grade(cliente, escola, db_id, dia=4)
    assert matricular(cliente, escola, aluno["id"], da).status_code == 201
    assert matricular(cliente, escola, aluno["id"], db_id).status_code == 201
    outra = db.inserir_disciplina("Outra", 40)
    grade(cliente, escola, outra["id"])
    assert matricular(cliente, escola, aluno["id"], outra["id"]).status_code == 409
    db.encerrar_semestre(semestre["id"])
    db.inserir_semestre("Novo", date.today(), date.today() + timedelta(days=365))
    nova = db.inserir_disciplina("Nova", 40)
    grade(cliente, escola, nova["id"])
    assert matricular(cliente, escola, aluno["id"], nova["id"]).status_code == 201


def test_matricula_repetida_recusa_e_primeira_aceita(cliente, escola):
    aluno = db.inserir_aluno("Ana", 20, "1")
    disciplina = db.inserir_disciplina("Python", 40)
    primeira = matricular(cliente, escola, aluno["id"], disciplina["id"])
    assert primeira.status_code == 201 and primeira.json() == {"mensagem": "Matrícula realizada"}
    repetida = matricular(cliente, escola, aluno["id"], disciplina["id"])
    assert repetida.status_code == 409
    assert repetida.json() == {"detail": "O aluno já está matriculado nessa disciplina."}
    assert len(db.alunos_da_disciplina(disciplina["id"])) == 1


def test_r1_r3_matricula_automatica_continua_idempotente(cliente, escola):
    turma = db.inserir_turma("1º A")
    disciplina = db.inserir_disciplina("Python", 40, turma_id=turma["id"])
    criado = cliente.post("/alunos", headers=escola, json={
        "nome": "Ana", "idade": 20, "matricula": "1", "turma_id": turma["id"],
    })
    assert criado.status_code == 201
    aluno_id = criado.json()["id"]
    assert db.aluno_matriculado(aluno_id, disciplina["id"])
    nova = cliente.post("/disciplinas", headers=escola, json={
        "nome": "Java", "carga_horaria": 40, "turma_id": turma["id"],
    })
    assert nova.status_code == 201
    assert db.aluno_matriculado(aluno_id, nova.json()["id"])
    assert cliente.patch(f"/alunos/{aluno_id}", headers=escola,
                         json={"turma_id": turma["id"]}).status_code == 200
    assert len(db.disciplinas_do_aluno(aluno_id)) == 2
    assert matricular(cliente, escola, aluno_id, disciplina["id"]).status_code == 409


@pytest.mark.parametrize("regra", ["R2", "R4"])
def test_matricula_automatica_nao_confere_choque_individual(cliente, escola, regra):
    turma = db.inserir_turma("1º A")
    individual = db.inserir_disciplina("Individual", 40)
    automatica = db.inserir_disciplina("Automática", 40, turma_id=turma["id"] if regra == "R2" else None)
    aluno = db.inserir_aluno("Ana", 20, "1", turma_id=turma["id"] if regra == "R4" else None)
    grade(cliente, escola, individual["id"])
    grade(cliente, escola, automatica["id"])
    assert matricular(cliente, escola, aluno["id"], individual["id"]).status_code == 201
    assert matricular(cliente, escola, aluno["id"], automatica["id"]).status_code == 409
    recurso, registro_id = ("alunos", aluno["id"]) if regra == "R2" else ("disciplinas", automatica["id"])
    resposta = cliente.patch(f"/{recurso}/{registro_id}", headers=escola, json={"turma_id": turma["id"]})
    assert resposta.status_code == 200
    assert db.aluno_matriculado(aluno["id"], individual["id"])
    assert db.aluno_matriculado(aluno["id"], automatica["id"])


def test_patch_avaliacao_preserva_notas_limite_e_media(cliente, escola, professor_a):
    disciplina_id = professor_a["disciplina"]["id"]
    aluno = db.inserir_aluno("Ana", 20, "1")
    db.matricular(aluno["id"], disciplina_id)
    p1 = avaliacao(cliente, escola, disciplina_id)
    p2 = avaliacao(cliente, escola, disciplina_id, "Extra 2")
    for av, valor in ((p1, 10), (p2, 0)):
        assert cliente.put(f"/avaliacoes/{av['id']}/notas/{aluno['id']}", headers=escola,
                           json={"valor": valor}).status_code == 204
    notas_antes = db.consultar("SELECT * FROM notas ORDER BY avaliacao_id, aluno_id")
    url = f"/avaliacoes/{p1['id']}"
    resposta = cliente.patch(url, headers=professor_a["headers"], json={"nome": "Prova 1", "publicada": True})
    assert resposta.status_code == 200
    assert resposta.json() == {**p1, "nome": "Prova 1", "publicada": True}
    assert db.consultar("SELECT * FROM notas ORDER BY avaliacao_id, aluno_id") == notas_antes
    assert cliente.get(f"/alunos/{aluno['id']}", headers=escola).json()["media"] == 5
    recusada = cliente.patch(url, headers=escola, json={"nome": "extra 2"})
    assert recusada.status_code == 409
    assert recusada.json() == {"detail": "Já existe uma avaliação com esse nome neste período."}
    assert db.buscar_avaliacao(p1["id"])["nome"] == "Prova 1"
    assert db.buscar_avaliacao(p1["id"])["peso"] == 1
    assert cliente.patch(url, headers=escola, json={"nome": "Final"}).status_code == 200
    assert db.buscar_avaliacao(p1["id"])["peso"] == 1
    assert db.consultar("SELECT * FROM notas ORDER BY avaliacao_id, aluno_id") == notas_antes


@pytest.mark.parametrize("corpo", [{}, {"nome": ""}, {"nome": "a" * 101}, {"peso": 0},
                                  {"peso": -1}, {"peso": 101}, {"nome": None}, {"peso": None}])
def test_patch_avaliacao_valida_campos(cliente, escola, corpo):
    disciplina = db.inserir_disciplina("Python", 40)
    av = avaliacao(cliente, escola, disciplina["id"])
    url = f"/avaliacoes/{av['id']}"
    assert cliente.patch(url, headers=escola, json={"nome": "a" * 100}).status_code == 200
    assert cliente.patch(url, headers=escola, json=corpo).status_code == 422
    assert db.buscar_avaliacao(av["id"])["peso"] == 1
    assert cliente.patch(url, headers=escola, json={"nome": "P"}).status_code == 200


def test_patch_avaliacao_permissoes_404_e_semestre(cliente, escola, professor_a, professor_b,
                                               criar_aluno_logado, semestre):
    _, aluno_headers = criar_aluno_logado()
    av = avaliacao(cliente, professor_a["headers"], professor_a["disciplina"]["id"])
    url = f"/avaliacoes/{av['id']}"
    assert cliente.patch(url, headers=professor_a["headers"], json={"nome": "Permitido"}).status_code == 200
    for headers, mensagem in ((aluno_headers, "Sem permissão"),
                              (professor_b["headers"], "Sem permissão para esta disciplina")):
        resposta = cliente.patch(url, headers=headers, json={"nome": "Proibido"})
        assert resposta.status_code == 403 and resposta.json() == {"detail": mensagem}
        assert db.buscar_avaliacao(av["id"])["nome"] == "Permitido"
    assert cliente.patch(url, headers=escola, json={"publicada": True}).status_code == 200
    inexistente = cliente.patch("/avaliacoes/999", headers=escola, json={"nome": "P"})
    assert inexistente.status_code == 404 and inexistente.json() == {"detail": "Avaliação não encontrada"}
    db.encerrar_semestre(semestre["id"])
    encerrado = cliente.patch(url, headers=professor_a["headers"], json={"publicada": False})
    assert encerrado.status_code == 409 and encerrado.json() == {"detail": "Semestre encerrado"}
    assert db.buscar_avaliacao(av["id"])["publicada"] is True


@pytest.mark.parametrize("historico", ["nota", "presenca", "falta"])
def test_excluir_disciplina_protege_historico_e_sem_historico_204(cliente, escola, professor_a, historico):
    com = professor_a["disciplina"]
    sem = db.inserir_disciplina("Vazia", 40, professor_a["usuario"]["id"])
    aluno = db.inserir_aluno("Ana", 20, "1")
    for d in (com, sem):
        db.matricular(aluno["id"], d["id"])
        avaliacao(cliente, escola, d["id"])
        db.inserir_aula(d["id"], date.today())
        db.inserir_aviso("Aviso", "Texto", date.today(), d["id"])
        db.inserir_pedido(professor_a["usuario"]["id"], d["id"], date.today(), "08:00", "09:00", None, "Extra")
    if historico == "nota":
        av = next(a for a in db.listar_avaliacoes(com["id"]) if a["tipo"] == "extra")
        db.lancar_nota(av["id"], aluno["id"], 0)
    else:
        db.registrar_chamada(com["id"], date.today(), [{"aluno_id": aluno["id"], "presente": historico == "presenca"}])
    assert cliente.delete(f"/disciplinas/{sem['id']}", headers=escola).status_code == 204
    for tabela in ("matriculas", "aulas", "avaliacoes", "avisos", "pedidos_aula"):
        assert db.consultar(f"SELECT * FROM {tabela} WHERE disciplina_id = %s", (sem["id"],)) == []
    notas = db.consultar("SELECT * FROM notas")
    presencas = db.consultar("SELECT * FROM presencas")
    resposta = cliente.delete(f"/disciplinas/{com['id']}", headers=escola)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "A disciplina tem notas ou chamadas lançadas e não pode ser excluída."}
    assert db.buscar_disciplina(com["id"]) is not None
    assert db.aluno_matriculado(aluno["id"], com["id"])
    assert db.consultar("SELECT * FROM notas") == notas
    assert db.consultar("SELECT * FROM presencas") == presencas


@pytest.mark.parametrize("historico", ["nota", "presenca", "falta"])
@pytest.mark.parametrize("encerrado", [False, True])
def test_excluir_aluno_protege_qualquer_semestre_e_sem_historico_204(cliente, escola, semestre,
                                                                criar_aluno_logado, historico, encerrado):
    aluno, _ = criar_aluno_logado()
    vazio = db.inserir_aluno("Bia", 20, "2")
    disciplina = db.inserir_disciplina("Python", 40)
    for al in (aluno, vazio):
        db.matricular(al["id"], disciplina["id"])
    if historico == "nota":
        av = avaliacao(cliente, escola, disciplina["id"])
        db.lancar_nota(av["id"], aluno["id"], 0)
    else:
        db.registrar_chamada(disciplina["id"], date.today(), [{"aluno_id": aluno["id"], "presente": historico == "presenca"}])
    if encerrado:
        db.encerrar_semestre(semestre["id"])
        db.inserir_semestre("Novo", date.today(), date.today() + timedelta(days=365))
    assert cliente.delete(f"/alunos/{vazio['id']}", headers=escola).status_code == 204
    assert db.buscar_aluno(vazio["id"]) is None
    notas = db.consultar("SELECT * FROM notas")
    presencas = db.consultar("SELECT * FROM presencas")
    resposta = cliente.delete(f"/alunos/{aluno['id']}", headers=escola)
    mensagem = "Aluno tem historico em semestre encerrado" if encerrado else "O aluno tem notas ou presenças lançadas e não pode ser excluído."
    assert resposta.status_code == 409 and resposta.json() == {"detail": mensagem}
    assert db.buscar_aluno(aluno["id"]) is not None
    assert db.buscar_usuario_por_email("ana@escola.com") is not None
    assert db.consultar("SELECT * FROM notas") == notas
    assert db.consultar("SELECT * FROM presencas") == presencas


def test_frequencia_geral_soma_aulas_na_situacao_portal_e_dashboard(cliente, escola, criar_aluno_logado):
    aluno, aluno_headers = criar_aluno_logado()
    curta = db.inserir_disciplina("Curta", 40)
    longa = db.inserir_disciplina("Longa", 40)
    sem_aulas = db.inserir_disciplina("Sem aulas", 40)
    for d in (curta, longa, sem_aulas):
        db.matricular(aluno["id"], d["id"])
    for d in (curta, longa):
        av = avaliacao(cliente, escola, d["id"])
        db.lancar_nota(av["id"], aluno["id"], 6)
        assert db.publicar_avaliacoes(d["id"]) == 1
    for d, quantidade, presente in ((curta, 10, False), (longa, 90, True)):
        for i in range(quantidade):
            db.registrar_chamada(d["id"], date.today() + timedelta(days=i), [
                {"aluno_id": aluno["id"], "presente": presente},
            ])
    for headers in (escola, aluno_headers):
        situacao = cliente.get(f"/alunos/{aluno['id']}/situacao", headers=headers)
        assert situacao.status_code == 200
        assert situacao.json() == {"media_geral": 6, "frequencia_geral": 90, "aprovado": True}
        portal = cliente.get("/portal/estado", headers=headers)
        assert portal.status_code == 200
        metrica = portal.json()["metricas"][0]
        assert metrica["frequencia_geral"] == 90 and metrica["aprovado"] is True
        assert [d["frequencia"] for d in metrica["disciplinas"]] == [0, 100, None]
    painel = cliente.get("/dashboard", headers=escola)
    assert painel.status_code == 200
    assert painel.json()["frequencia_media"] == 90
    assert painel.json()["ranking"][0]["frequencia_geral"] == 90
    assert painel.json()["alunos_em_risco"] == []
    # Abaixo de 75%, a mesma média 6 reprova, em ambas as respostas HTTP.
    for i in range(20):
        db.registrar_chamada(longa["id"], date.today() + timedelta(days=i), [
            {"aluno_id": aluno["id"], "presente": False},
        ])
    situacao = cliente.get(f"/alunos/{aluno['id']}/situacao", headers=escola)
    assert situacao.status_code == 200
    assert situacao.json() == {"media_geral": 6, "frequencia_geral": 70, "aprovado": False}
    portal = cliente.get("/portal/estado", headers=escola)
    assert portal.status_code == 200
    assert portal.json()["metricas"][0]["frequencia_geral"] == 70
    assert portal.json()["metricas"][0]["aprovado"] is False
