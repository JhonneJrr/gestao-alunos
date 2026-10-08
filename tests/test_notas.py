import db


def _cenario():
    d = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], d["id"])
    return aluno, d


def _avaliacao(cliente, prof, d, nome="Extra 1"):
    return cliente.post(f"/disciplinas/{d['id']}/avaliacoes", json={"nome": nome, "periodo_id": "p1"}, headers=prof)


def test_criar_e_listar_avaliacoes(cliente, prof):
    _, d = _cenario()
    r = _avaliacao(cliente, prof, d)
    assert r.status_code == 201
    assert r.json()["nome"] == "Extra 1" and r.json()["peso"] == 1 and r.json()["disciplina_id"] == d["id"]
    assert len(cliente.get(f"/disciplinas/{d['id']}/avaliacoes", headers=prof).json()) == 8
    assert cliente.get("/disciplinas/999/avaliacoes", headers=prof).status_code == 404
    assert cliente.post("/disciplinas/999/avaliacoes", json={"nome": "P", "periodo_id": "p1"}, headers=prof).status_code == 404


def test_limite_de_extras_aceita_duas_e_recusa_terceira(cliente, prof):
    _, d = _cenario()
    assert _avaliacao(cliente, prof, d, "Extra 1").status_code == 201
    assert _avaliacao(cliente, prof, d, "Extra 2").status_code == 201
    r = _avaliacao(cliente, prof, d, "Extra 3")
    assert r.status_code == 409 and r.json()["detail"] == "Limite de 2 atividades extras por período atingido."


def test_lancar_nota_atualiza_sem_duplicar(cliente, prof):
    aluno, d = _cenario()
    av = _avaliacao(cliente, prof, d).json()
    url = f"/avaliacoes/{av['id']}/notas/{aluno['id']}"
    assert cliente.put(url, json={"valor": 7}, headers=prof).status_code == 204
    assert cliente.put(url, json={"valor": 9.5}, headers=prof).status_code == 204
    notas = cliente.get(f"/alunos/{aluno['id']}/boletim", headers=prof).json()[0]["notas"]
    lancadas = [n for n in notas if n["valor"] is not None]
    assert len(lancadas) == 1 and lancadas[0]["avaliacao"]["id"] == av["id"] and lancadas[0]["valor"] == 9.5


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
    com_nota = _avaliacao(cliente, prof, d, "Extra 1").json()
    sem_nota = _avaliacao(cliente, prof, d, "Extra 2").json()
    cliente.put(f"/avaliacoes/{com_nota['id']}/notas/{aluno['id']}", json={"valor": 5}, headers=prof)
    assert cliente.delete(f"/avaliacoes/{com_nota['id']}", headers=prof).status_code == 409
    assert cliente.delete(f"/avaliacoes/{sem_nota['id']}", headers=prof).status_code == 204
    assert cliente.delete(f"/avaliacoes/{sem_nota['id']}", headers=prof).status_code == 404


def test_boletim_media_ponderada_e_parcial(cliente, prof):
    aluno, d = _cenario()
    p1 = db.inserir_avaliacao(d["id"], "P1", 40, periodo_id="p1")
    p2 = db.inserir_avaliacao(d["id"], "P2", 60, periodo_id="p2")
    cliente.put(f"/avaliacoes/{p1['id']}/notas/{aluno['id']}", json={"valor": 10}, headers=prof)
    materia = cliente.get(f"/alunos/{aluno['id']}/boletim", headers=prof).json()[0]
    assert materia["disciplina"]["nome"] == "Python"
    assert materia["media"] == 10 and materia["parcial"] is True
    assert [n["valor"] for n in materia["notas"]] == [10, None]
    cliente.put(f"/avaliacoes/{p2['id']}/notas/{aluno['id']}", json={"valor": 5}, headers=prof)
    materia = cliente.get(f"/alunos/{aluno['id']}/boletim", headers=prof).json()[0]
    assert materia["media"] == 7.5 and materia["parcial"] is False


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
    assert cliente.put(f"/avaliacoes/{av['id']}/notas/{ana['id']}", json={"valor": 5}, headers=prof).status_code == 204
    assert cliente.post(f"/disciplinas/{d['id']}/avaliacoes", json={"nome": "X", "periodo_id": "p1"}, headers=headers_ana).status_code == 403
    assert cliente.post(f"/disciplinas/{d['id']}/avaliacoes", json={"nome": "X", "periodo_id": "p1"}, headers=prof).status_code == 201
    assert cliente.get(f"/disciplinas/{d['id']}/avaliacoes", headers=prof).status_code == 200
    leitura = cliente.get(f"/disciplinas/{d['id']}/avaliacoes", headers=headers_ana)
    assert leitura.status_code == 200
    publicadas = leitura.json()
    assert {(a["periodo_id"], a["tipo"]) for a in publicadas} == {
        ("p1", "recuperacao"), ("p2", "recuperacao"), ("final", "final"),
    }
    assert all(a["publicada"] and a["disciplina_id"] == d["id"] for a in publicadas)
    assert av["id"] not in {a["id"] for a in publicadas}


def test_avaliacoes_pendentes(cliente, prof):
    aluno, d = _cenario()
    p1 = db.inserir_avaliacao(d["id"], "P1", 40, periodo_id="p1")
    db.inserir_avaliacao(d["id"], "P2", 40, periodo_id="p1")
    cliente.put(f"/avaliacoes/{p1['id']}/notas/{aluno['id']}", json={"valor": 5}, headers=prof)
    pendentes = cliente.get("/avaliacoes/pendentes", headers=prof).json()
    assert [p["avaliacao"]["nome"] for p in pendentes] == ["P2"]
    assert pendentes[0]["disciplina"]["nome"] == "Python"


def test_lancar_nota_atualiza_a_media_do_aluno(cliente, prof):
    aluno, d = _cenario()
    p1 = db.inserir_avaliacao(d["id"], "P1", 40, periodo_id="p1")
    p2 = db.inserir_avaliacao(d["id"], "P2", 60, periodo_id="p1")
    java = db.inserir_disciplina("Java", 30)
    db.matricular(aluno["id"], java["id"])
    j1 = db.inserir_avaliacao(java["id"], "J1", 100, periodo_id="p1")

    def media():
        return cliente.get(f"/alunos/{aluno['id']}", headers=prof).json()["media"]

    def nota(avaliacao, valor):
        cliente.put(f"/avaliacoes/{avaliacao['id']}/notas/{aluno['id']}", json={"valor": valor}, headers=prof)

    assert media() == 0
    nota(p1, 10)
    assert media() == 10  # so Python, parcial: 10
    nota(p2, 5)
    assert media() == 7  # (10*40 + 5*60) / 100
    nota(j1, 9)
    assert media() == 8  # (7 + 9) / 2
    acima = cliente.get("/alunos?media_minima=8", headers=prof).json()
    abaixo = cliente.get("/alunos?media_minima=8.1", headers=prof).json()
    assert acima["total"] == 1 and abaixo["total"] == 0


def test_excluir_disciplina_recalcula_a_media(cliente, prof):
    aluno, d = _cenario()
    p1 = db.inserir_avaliacao(d["id"], "P1", 100, periodo_id="p1")
    java = db.inserir_disciplina("Java", 30)
    db.matricular(aluno["id"], java["id"])
    j1 = db.inserir_avaliacao(java["id"], "J1", 100, periodo_id="p1")
    cliente.put(f"/avaliacoes/{p1['id']}/notas/{aluno['id']}", json={"valor": 6}, headers=prof)
    cliente.put(f"/avaliacoes/{j1['id']}/notas/{aluno['id']}", json={"valor": 10}, headers=prof)
    assert cliente.get(f"/alunos/{aluno['id']}", headers=prof).json()["media"] == 8
    # A exclusão exige disciplina sem histórico: apagar a nota antes mantém o caso permitido.
    assert cliente.delete(f"/avaliacoes/{j1['id']}/notas/{aluno['id']}", headers=prof).status_code == 204
    assert cliente.delete(f"/disciplinas/{java['id']}", headers=prof).status_code == 204
    assert cliente.get(f"/alunos/{aluno['id']}", headers=prof).json()["media"] == 6
    assert cliente.delete(f"/avaliacoes/{p1['id']}/notas/{aluno['id']}", headers=prof).status_code == 204
    assert cliente.delete(f"/disciplinas/{d['id']}", headers=prof).status_code == 204
    assert cliente.get(f"/alunos/{aluno['id']}", headers=prof).json()["media"] == 0
