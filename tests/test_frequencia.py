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
    d, _, _ = _cenario()
    assert cliente.put("/disciplinas/999/chamada", json={"data": "2026-10-01", "presencas": []}, headers=prof).status_code == 404
    assert _chamada(cliente, prof, d, "2026-10-01", []).status_code == 204
    assert cliente.get("/disciplinas/999/aulas", headers=prof).status_code == 404
    assert cliente.get(f"/disciplinas/{d['id']}/aulas", headers=prof).status_code == 200
    assert cliente.get("/disciplinas/999/frequencia", headers=prof).status_code == 404
    assert cliente.get(f"/disciplinas/{d['id']}/frequencia", headers=prof).status_code == 200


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
