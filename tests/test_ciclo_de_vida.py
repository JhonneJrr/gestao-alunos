from datetime import date, timedelta

import pytest

import db


@pytest.fixture
def cenario():
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    disciplina = db.inserir_disciplina("Python", 40)
    aviso = db.inserir_aviso("Prova", "Estudar", date.today())
    return aluno, disciplina, aviso


@pytest.mark.parametrize("recurso,indice,campos", [
    ("alunos", 0, {"nome": "Bia", "idade": 21, "matricula": "2"}),
    ("disciplinas", 1, {"nome": "Java", "carga_horaria": 60}),
    ("avisos", 2, {"titulo": "Trabalho", "mensagem": "Entregar", "data": "2026-10-08"}),
])
def test_patch_vazio_422_e_campos_validos_persistem(cliente, prof, cenario, recurso, indice, campos):
    registro = cenario[indice]
    url = f"/{recurso}/{registro['id']}"
    assert cliente.patch(url, json={}, headers=prof).status_code == 422
    resposta = cliente.patch(url, json=campos, headers=prof)
    assert resposta.status_code == 200
    esperado = {**registro, **campos}
    if recurso == "alunos":
        salvo = cliente.get(url, headers=prof).json()
    else:
        salvo = cliente.get(f"/{recurso}", headers=prof).json()["itens"][0]
    for campo in campos:
        assert resposta.json()[campo] == esperado[campo]
        assert salvo[campo] == esperado[campo]


@pytest.mark.parametrize("recurso,indice,campos", [
    ("alunos", 0, {"nome": "Bia"}),
    ("disciplinas", 1, {"carga_horaria": 60}),
    ("avisos", 2, {"titulo": "Trabalho"}),
])
def test_patch_inexistente_404_e_parcial_preserva_campos(cliente, prof, cenario, recurso, indice, campos):
    registro = cenario[indice]
    assert cliente.patch(f"/{recurso}/999", json=campos, headers=prof).status_code == 404
    resposta = cliente.patch(f"/{recurso}/{registro['id']}", json=campos, headers=prof)
    assert resposta.status_code == 200
    for campo, valor in registro.items():
        if campo in ("semestre_id", "disciplina_id", "autor_id"):
            continue
        if isinstance(valor, date):
            valor = valor.isoformat()
        assert resposta.json()[campo] == campos.get(campo, valor)


def test_patch_matricula_duplicada_409_e_livre_200(cliente, prof, cenario):
    aluno = cenario[0]
    outro = db.inserir_aluno("Bia", 21, "2", 0)
    url = f"/alunos/{aluno['id']}"
    campos = {"nome": "Ana Maria", "matricula": "2"}
    resposta = cliente.patch(url, json=campos, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json()["detail"] == "Matrícula já cadastrada"
    salvo = cliente.get(url, headers=prof).json()
    assert salvo["matricula"] == "1" and salvo["nome"] == "Ana"
    db.excluir_aluno(outro["id"])
    resposta = cliente.patch(url, json=campos, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["matricula"] == "2" and resposta.json()["nome"] == "Ana Maria"


def test_patch_disciplina_nome_duplicado_409_e_livre_200(cliente, prof, cenario):
    disciplina = cenario[1]
    outra = db.inserir_disciplina("Java", 30)
    url = f"/disciplinas/{disciplina['id']}"
    campos = {"nome": "Java", "carga_horaria": 60}
    resposta = cliente.patch(url, json=campos, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json()["detail"] == "Disciplina já cadastrada"
    salvo = db.buscar_disciplina(disciplina["id"])
    assert salvo["nome"] == "Python" and salvo["carga_horaria"] == 40
    db.excluir_disciplina(outra["id"])
    resposta = cliente.patch(url, json=campos, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["nome"] == "Java" and resposta.json()["carga_horaria"] == 60


def test_patch_disciplina_aceita_nome_de_outro_semestre(cliente, prof, cenario):
    disciplina = cenario[1]
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (disciplina["semestre_id"],))
    hoje = date.today()
    db.inserir_semestre("Novo", hoje, hoje + timedelta(days=120))
    nova = db.inserir_disciplina("Java", 30)
    resposta = cliente.patch(f"/disciplinas/{nova['id']}", json={"nome": "Python"}, headers=prof)
    assert resposta.status_code == 200 and resposta.json()["nome"] == "Python"
    assert db.buscar_disciplina(disciplina["id"])["nome"] == "Python"


def test_desmatricular_404_e_matriculado_204_preserva_outros_vinculos(cliente, prof, cenario):
    aluno, disciplina, _ = cenario
    outra = db.inserir_disciplina("Java", 30)
    outro = db.inserir_aluno("Bia", 21, "2", 0)
    db.matricular(aluno["id"], outra["id"])
    db.matricular(outro["id"], disciplina["id"])
    avaliacao = db.inserir_avaliacao(disciplina["id"], "P1", 100)
    db.lancar_nota(avaliacao["id"], outro["id"], 5)
    db.registrar_chamada(disciplina["id"], date.today(), [{"aluno_id": outro["id"], "presente": True}])
    url = f"/alunos/{aluno['id']}/matricular/{disciplina['id']}"
    assert cliente.delete(url, headers=prof).status_code == 404
    assert cliente.post(url, headers=prof).status_code == 201
    resposta = cliente.delete(url, headers=prof)
    assert resposta.status_code == 204 and resposta.content == b""
    disciplinas = cliente.get(f"/alunos/{aluno['id']}/disciplinas", headers=prof).json()
    assert [d["id"] for d in disciplinas] == [outra["id"]]
    alunos = cliente.get(f"/disciplinas/{disciplina['id']}/alunos", headers=prof).json()
    assert [a["id"] for a in alunos] == [outro["id"]]


@pytest.mark.parametrize("historico", ["nota", "presenca", "falta"])
def test_desmatricular_com_historico_409_e_sem_historico_204(cliente, prof, cenario, historico):
    aluno, disciplina, _ = cenario
    db.matricular(aluno["id"], disciplina["id"])
    outra = db.inserir_disciplina("Java", 30)
    db.matricular(aluno["id"], outra["id"])
    outra_avaliacao = db.inserir_avaliacao(outra["id"], "P1", 100)
    db.lancar_nota(outra_avaliacao["id"], aluno["id"], 8)
    db.registrar_chamada(outra["id"], date.today(), [{"aluno_id": aluno["id"], "presente": True}])
    if historico == "nota":
        avaliacao = db.inserir_avaliacao(disciplina["id"], "P1", 100)
        db.lancar_nota(avaliacao["id"], aluno["id"], 0)
    else:
        db.registrar_chamada(disciplina["id"], date.today(), [{"aluno_id": aluno["id"], "presente": historico == "presenca"}])
    url = f"/alunos/{aluno['id']}/matricular/{disciplina['id']}"
    resposta = cliente.delete(url, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json()["detail"] == "aluno já tem notas ou frequência"
    assert db.aluno_matriculado(aluno["id"], disciplina["id"])
    if historico == "nota":
        assert cliente.delete(f"/avaliacoes/{avaliacao['id']}/notas/{aluno['id']}", headers=prof).status_code == 204
    else:
        aula = db.buscar_aula_do_dia(disciplina["id"], date.today())
        db.executar("DELETE FROM presencas WHERE aula_id = %s AND aluno_id = %s", (aula["id"], aluno["id"]))
    assert cliente.delete(url, headers=prof).status_code == 204
    assert db.aluno_matriculado(aluno["id"], disciplina["id"]) is False
    assert db.aluno_matriculado(aluno["id"], outra["id"])


def test_apagar_nota_404_e_com_nota_204_preserva_outras_notas(cliente, prof, cenario):
    aluno, disciplina, _ = cenario
    outro = db.inserir_aluno("Bia", 21, "2", 0)
    db.matricular(aluno["id"], disciplina["id"])
    db.matricular(outro["id"], disciplina["id"])
    avaliacao = db.inserir_avaliacao(disciplina["id"], "P1", 40, periodo_id="p1")
    outra = db.inserir_avaliacao(disciplina["id"], "P2", 60, periodo_id="p1")
    db.lancar_nota(avaliacao["id"], outro["id"], 9)
    db.lancar_nota(outra["id"], aluno["id"], 6)
    url = f"/avaliacoes/{avaliacao['id']}/notas/{aluno['id']}"
    assert cliente.delete(url, headers=prof).status_code == 404
    assert cliente.put(url, json={"valor": 0}, headers=prof).status_code == 204
    resposta = cliente.delete(url, headers=prof)
    assert resposta.status_code == 204 and resposta.content == b""
    boletim = cliente.get(f"/alunos/{aluno['id']}/boletim", headers=prof).json()[0]
    assert [n["valor"] for n in boletim["notas"]] == [None, 6]
    assert boletim["media"] == 6 and boletim["parcial"] is True
    notas_outro = cliente.get(f"/alunos/{outro['id']}/boletim", headers=prof).json()[0]["notas"]
    assert [n["valor"] for n in notas_outro] == [9, None]
    assert cliente.get(f"/alunos/{outro['id']}", headers=prof).json()["media"] == 9
    assert cliente.delete(url, headers=prof).status_code == 404


def test_apagar_nota_recalcula_media_ponderada_geral_e_ultima_nota(cliente, prof, cenario):
    aluno, disciplina, _ = cenario
    db.matricular(aluno["id"], disciplina["id"])
    p1 = db.inserir_avaliacao(disciplina["id"], "P1", 40, periodo_id="p1")
    p2 = db.inserir_avaliacao(disciplina["id"], "P2", 60, periodo_id="p1")
    outra = db.inserir_disciplina("Java", 30)
    db.matricular(aluno["id"], outra["id"])
    j1 = db.inserir_avaliacao(outra["id"], "J1", 100, periodo_id="p1")
    db.lancar_nota(p1["id"], aluno["id"], 10)
    db.lancar_nota(p2["id"], aluno["id"], 5)
    db.lancar_nota(j1["id"], aluno["id"], 9)
    url_aluno = f"/alunos/{aluno['id']}"
    assert cliente.get(url_aluno, headers=prof).json()["media"] == 8
    assert cliente.delete(f"/avaliacoes/{p2['id']}/notas/{aluno['id']}", headers=prof).status_code == 204
    assert cliente.get(url_aluno, headers=prof).json()["media"] == 9.5
    assert cliente.delete(f"/avaliacoes/{p1['id']}/notas/{aluno['id']}", headers=prof).status_code == 204
    assert cliente.get(url_aluno, headers=prof).json()["media"] == 9
    assert cliente.delete(f"/avaliacoes/{j1['id']}/notas/{aluno['id']}", headers=prof).status_code == 204
    assert cliente.get(url_aluno, headers=prof).json()["media"] == 0


@pytest.mark.parametrize("recurso,indice,invalido,valido", [
    ("alunos", 0, {"nome": None}, {"nome": "Bia"}),
    ("alunos", 0, {"matricula": None}, {"matricula": "2"}),
    ("alunos", 0, {"media": None}, {"idade": 22}),
    ("disciplinas", 1, {"nome": None}, {"nome": "Java"}),
    ("disciplinas", 1, {"carga_horaria": None}, {"carga_horaria": 60}),
    ("avisos", 2, {"titulo": None}, {"titulo": "Trabalho"}),
    ("avisos", 2, {"mensagem": None}, {"mensagem": "Entregar"}),
    ("avisos", 2, {"data": None}, {"data": "2026-10-08"}),
    ("alunos", 0, {"matricula": ""}, {"matricula": "2"}),
    ("disciplinas", 1, {"nome": ""}, {"nome": "Java"}),
    ("disciplinas", 1, {"carga_horaria": 0}, {"carga_horaria": 60}),
    ("avisos", 2, {"titulo": ""}, {"titulo": "Trabalho"}),
    ("avisos", 2, {"mensagem": ""}, {"mensagem": "Entregar"}),
    ("avisos", 2, {"data": "ontem"}, {"data": "2026-10-08"}),
])
def test_patch_campo_invalido_422_e_valido_200(cliente, prof, cenario, recurso, indice, invalido, valido):
    url = f"/{recurso}/{cenario[indice]['id']}"
    assert cliente.patch(url, json=invalido, headers=prof).status_code == 422
    resposta = cliente.patch(url, json=valido, headers=prof)
    assert resposta.status_code == 200
    for campo, valor in valido.items():
        assert resposta.json()[campo] == valor


def test_patch_aluno_idade_nula_continua_permitida(cliente, prof, cenario):
    aluno = cenario[0]
    resposta = cliente.patch(f"/alunos/{aluno['id']}", json={"idade": None}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["idade"] is None
    assert db.buscar_aluno(aluno["id"])["idade"] is None
    assert resposta.json()["nome"] == aluno["nome"]


@pytest.mark.parametrize("operacao", ["aluno", "disciplina", "aviso", "desmatricular", "apagar_nota"])
def test_escrita_exige_professor(cliente, prof, criar_aluno_logado, cenario, operacao):
    aluno, headers_aluno = criar_aluno_logado()
    disciplina, aviso = cenario[1:]
    db.matricular(aluno["id"], disciplina["id"])
    if operacao == "aluno":
        metodo, url, argumentos = cliente.patch, f"/alunos/{aluno['id']}", {"json": {"nome": "Ana Maria"}}
    elif operacao == "disciplina":
        metodo, url, argumentos = cliente.patch, f"/disciplinas/{disciplina['id']}", {"json": {"nome": "Java"}}
    elif operacao == "aviso":
        metodo, url, argumentos = cliente.patch, f"/avisos/{aviso['id']}", {"json": {"titulo": "Trabalho"}}
    elif operacao == "desmatricular":
        metodo, url, argumentos = cliente.delete, f"/alunos/{aluno['id']}/matricular/{disciplina['id']}", {}
    else:
        avaliacao = db.inserir_avaliacao(disciplina["id"], "P1", 100)
        db.lancar_nota(avaliacao["id"], aluno["id"], 5)
        metodo, url, argumentos = cliente.delete, f"/avaliacoes/{avaliacao['id']}/notas/{aluno['id']}", {}
    assert metodo(url, **argumentos).status_code == 401
    assert metodo(url, headers=headers_aluno, **argumentos).status_code == 403
    assert metodo(url, headers=prof, **argumentos).status_code == (200 if metodo == cliente.patch else 204)
