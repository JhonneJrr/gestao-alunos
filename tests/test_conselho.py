import db


def test_conselho_permissoes_matricula_idempotencia(cliente, escola, professor_a, criar_aluno_logado):
    aluno, headers_aluno = criar_aluno_logado()
    disciplina = professor_a["disciplina"]["id"]
    rota = f"/disciplinas/{disciplina}/conselho/{aluno['id']}"
    assert cliente.post(rota, headers=escola).status_code == 404
    db.matricular(aluno["id"], disciplina)
    for metodo in ("POST", "DELETE"):
        for headers in (professor_a["headers"], headers_aluno):
            assert cliente.request(metodo, rota, headers=headers).status_code == 403
        for _ in range(2):
            assert cliente.request(metodo, rota, headers=escola).status_code == 204
        linhas = db.consultar("SELECT * FROM conselho")
        assert linhas == ([{"aluno_id": aluno["id"], "disciplina_id": disciplina}] if metodo == "POST" else [])
    assert cliente.post(f"/disciplinas/999/conselho/{aluno['id']}", headers=escola).status_code == 404


def test_conselho_desligado_e_semestre_encerrado(cliente, escola, professor_a, criar_aluno_logado, semestre):
    aluno, _ = criar_aluno_logado()
    disciplina = professor_a["disciplina"]["id"]
    db.matricular(aluno["id"], disciplina)
    rota = f"/disciplinas/{disciplina}/conselho/{aluno['id']}"
    assert cliente.post(rota, headers=escola).status_code == 204
    regra = cliente.get("/regra-avaliacao", headers=escola).json()
    regra["conselho"] = False
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    assert cliente.post(rota, headers=escola).status_code == 409
    assert cliente.delete(rota, headers=escola).status_code == 204
    regra["conselho"] = True
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    assert cliente.post(rota, headers=escola).status_code == 204
    assert cliente.post(f"/semestres/{semestre['id']}/encerrar", headers=escola).status_code == 200
    for metodo in ("POST", "DELETE"):
        resposta = cliente.request(metodo, rota, headers=escola)
        assert resposta.status_code == 409 and resposta.json()["detail"] == "Semestre encerrado"
    assert db.consultar("SELECT * FROM conselho") == [{"aluno_id": aluno["id"], "disciplina_id": disciplina}]
