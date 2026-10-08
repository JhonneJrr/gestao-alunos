from copy import deepcopy

import db


def test_sincronizacao_idempotente_e_criacao_disciplina(cliente, escola, professor_a):
    disciplina = professor_a["disciplina"]["id"]
    rota = f"/disciplinas/{disciplina}/avaliacoes"
    primeira = cliente.get(rota, headers=escola).json()
    assert len(primeira) == 7
    assert sum(a["tipo"] == "obrigatoria" for a in primeira) == 4
    assert sum(a["tipo"] == "recuperacao" for a in primeira) == 2
    assert sum(a["tipo"] == "final" for a in primeira) == 1
    assert all(a["publicada"] == (a["tipo"] in ("recuperacao", "final")) and a["prazo"] is None for a in primeira)
    assert [(a["periodo_id"], a["tipo"]) for a in primeira] == sorted((a["periodo_id"], a["tipo"]) for a in primeira)
    db.executar("UPDATE avaliacoes SET publicada = false WHERE disciplina_id = %s AND tipo IN ('recuperacao', 'final')", (disciplina,))
    assert {a["publicada"] for a in db.listar_avaliacoes(disciplina) if a["tipo"] in ("recuperacao", "final")} == {False}
    assert cliente.get(rota, headers=escola).json() == primeira
    regra = cliente.get("/regra-avaliacao", headers=escola).json()
    alvo = next(a for a in primeira if a["tipo"] == "obrigatoria" and a["item_id"] == "i1")
    assert cliente.patch(f"/avaliacoes/{alvo['id']}", json={"publicada": True, "prazo": "2026-01-01"}, headers=escola).status_code == 200
    regra["itens"][0].update(nome="Projeto", tipo="Trabalho", peso=1.25)
    regra["participacao"] = {"ativo": True, "peso": 0.5}
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    segunda = cliente.get(rota, headers=escola).json()
    assert len(segunda) == 9
    assert {a["id"] for a in primeira} <= {a["id"] for a in segunda}
    alterada = next(a for a in segunda if a["id"] == alvo["id"])
    assert (alterada["nome"], alterada["peso"], alterada["publicada"], alterada["prazo"]) == ("Projeto", 1.25, True, "2026-01-01")
    assert all(a["peso"] == 0.5 and not a["publicada"] for a in segunda if a["tipo"] == "participacao")
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    assert cliente.get(rota, headers=escola).json() == segunda
    nova = cliente.post("/disciplinas", json={"nome": "Nova", "carga_horaria": 40, "professor_id": professor_a["usuario"]["id"]}, headers=escola)
    assert nova.status_code == 201
    assert len(db.listar_avaliacoes(nova.json()["id"])) == 9
    regra["participacao"]["ativo"] = False
    regra["recuperacao"]["ativo"] = False
    regra["final"]["ativo"] = False
    regra["periodos"] = regra["periodos"][:1]
    regra["itens"] = regra["itens"][:1]
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    restante = cliente.get(rota, headers=escola).json()
    assert len(restante) == 1 and restante[0]["id"] == alvo["id"]


def test_extras_limite_duplicado_e_periodo(cliente, escola, professor_a):
    rota = f"/disciplinas/{professor_a['disciplina']['id']}/avaliacoes"
    regra = cliente.get("/regra-avaliacao", headers=escola).json()
    regra["extras"]["peso"] = 2.5
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    dados = {"nome": "Projeto", "periodo_id": "p1"}
    primeira = cliente.post(rota, json=dados, headers=professor_a["headers"])
    assert primeira.status_code == 201
    assert (primeira.json()["tipo"], primeira.json()["peso"], primeira.json()["publicada"]) == ("extra", 2.5, False)
    assert cliente.post(rota, json={**dados, "nome": "projeto"}, headers=escola).status_code == 409
    assert cliente.post(rota, json={**dados, "nome": "P1"}, headers=escola).status_code == 409
    assert cliente.post(rota, json={**dados, "nome": "Outra"}, headers=escola).status_code == 201
    resposta = cliente.post(rota, json={**dados, "nome": "Terceira"}, headers=escola)
    assert resposta.status_code == 409 and resposta.json()["detail"] == "Limite de 2 atividades extras por período atingido."
    assert cliente.post(rota, json={**dados, "periodo_id": "p2"}, headers=escola).status_code == 201
    assert cliente.post(rota, json={**dados, "periodo_id": "inexistente"}, headers=escola).status_code == 422
    regra["extras"]["permitido"] = False
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    resposta = cliente.post(rota, json={"nome": "Nova", "periodo_id": "p2"}, headers=escola)
    assert resposta.status_code == 409 and resposta.json()["detail"] == "Atividades extras desligadas."


def test_patch_exclusao_e_permissoes(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    aluno, headers_aluno = criar_aluno_logado()
    disciplina = professor_a["disciplina"]["id"]
    db.matricular(aluno["id"], disciplina)
    rota = f"/disciplinas/{disciplina}/avaliacoes"
    primeira = cliente.post(rota, json={"nome": "Extra", "periodo_id": "p1"}, headers=escola).json()
    segunda = cliente.post(rota, json={"nome": "Outra", "periodo_id": "p1"}, headers=escola).json()
    url = f"/avaliacoes/{primeira['id']}"
    for headers in (professor_b["headers"], headers_aluno):
        assert cliente.patch(url, json={"nome": "Editada"}, headers=headers).status_code == 403
        assert cliente.delete(url, headers=headers).status_code == 403
        assert cliente.post(rota + "/publicar", headers=headers).status_code == 403
        assert cliente.post(rota, json={"nome": "Nova", "periodo_id": "p2"}, headers=headers).status_code == 403
    assert cliente.post(rota + "/publicar", headers=professor_a["headers"]).json() == {"publicadas": 0}
    editada = cliente.patch(url, json={"nome": "Editada", "prazo": "2026-01-01", "publicada": True}, headers=professor_a["headers"])
    assert editada.status_code == 200 and editada.json()["nome"] == "Editada"
    assert editada.json()["prazo"] == "2026-01-01" and editada.json()["publicada"] is True
    assert cliente.put(url + f"/notas/{aluno['id']}", json={"valor": 7}, headers=escola).status_code == 204
    assert cliente.patch(url, json={"prazo": None}, headers=escola).json()["prazo"] is None
    assert cliente.patch(url, json={"nome": "outra"}, headers=escola).status_code == 409
    assert cliente.patch(url, json={"peso": 3}, headers=escola).status_code == 422
    resposta = cliente.delete(url, headers=escola)
    assert resposta.status_code == 409 and resposta.json()["detail"] == "Só dá para excluir atividade sem notas."
    assert db.buscar_avaliacao(primeira["id"]) is not None
    assert cliente.delete(f"/avaliacoes/{segunda['id']}", headers=professor_a["headers"]).status_code == 204
    assert db.buscar_avaliacao(segunda["id"]) is None
    obrigatoria = next(a for a in cliente.get(rota, headers=escola).json() if a["tipo"] == "obrigatoria")
    assert cliente.patch(f"/avaliacoes/{obrigatoria['id']}", json={"nome": "Nova"}, headers=escola).status_code == 409
    assert cliente.delete(f"/avaliacoes/{obrigatoria['id']}", headers=escola).status_code == 409
    assert cliente.patch(f"/avaliacoes/{obrigatoria['id']}", json={"publicada": True}, headers=escola).status_code == 200
    assert cliente.patch("/avaliacoes/999", json={"publicada": True}, headers=escola).status_code == 404
    assert cliente.delete("/avaliacoes/999", headers=escola).status_code == 404


def test_periodo_fechado_trava_notas_mas_final_nao(cliente, escola, professor_a):
    disciplina = professor_a["disciplina"]["id"]
    aluno = db.inserir_aluno("Ana", 20, "1")
    db.matricular(aluno["id"], disciplina)
    rota = f"/disciplinas/{disciplina}/avaliacoes"
    avaliacoes = cliente.get(rota, headers=escola).json()
    alvo = next(a for a in avaliacoes if a["tipo"] == "obrigatoria" and a["periodo_id"] == "p1")
    final = next(a for a in avaliacoes if a["tipo"] == "final")
    url = f"/avaliacoes/{alvo['id']}/notas/{aluno['id']}"
    assert cliente.put(url, json={"valor": 6}, headers=escola).status_code == 204
    regra = cliente.get("/regra-avaliacao", headers=escola).json()
    fechada = deepcopy(regra)
    for periodo in fechada["periodos"]:
        periodo["fechado"] = True
    assert cliente.put("/regra-avaliacao", json=fechada, headers=escola).status_code == 200
    for metodo, corpo in (("PUT", {"valor": 8}), ("DELETE", None)):
        resposta = cliente.request(metodo, url, headers=professor_a["headers"], **({"json": corpo} if corpo else {}))
        assert resposta.status_code == 409 and resposta.json()["detail"] == "Período fechado pela escola: notas travadas."
    assert db.consultar("SELECT valor FROM notas WHERE avaliacao_id = %s", (alvo["id"],), um=True)["valor"] == 6
    assert cliente.post(rota, json={"nome": "Extra", "periodo_id": "p1"}, headers=escola).status_code == 409
    url_final = f"/avaliacoes/{final['id']}/notas/{aluno['id']}"
    assert cliente.put(url_final, json={"valor": 8}, headers=escola).status_code == 204
    assert cliente.delete(url_final, headers=escola).status_code == 204
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    assert cliente.delete(url, headers=escola).status_code == 204


def test_publicar_contagem_e_aluno_so_ve_publicadas(cliente, escola, professor_a, criar_aluno_logado):
    aluno, headers = criar_aluno_logado()
    livre, headers_livre = criar_aluno_logado("Bia", "2", "bia@escola.com")
    disciplina = professor_a["disciplina"]["id"]
    db.matricular(aluno["id"], disciplina)
    rota = f"/disciplinas/{disciplina}/avaliacoes"
    todas = cliente.get(rota, headers=escola).json()
    automaticas = [a for a in todas if a["tipo"] in ("recuperacao", "final")]
    assert len(automaticas) == 3
    assert cliente.get(rota, headers=headers).json() == automaticas
    assert cliente.get(rota, headers=headers_livre).status_code == 403
    assert cliente.post(rota + "/publicar", headers=escola).json() == {"publicadas": 0}
    com_nota = [next(a for a in todas if a["tipo"] == "obrigatoria" and a["periodo_id"] == p) for p in ("p1", "p2")]
    for avaliacao in com_nota:
        assert cliente.put(f"/avaliacoes/{avaliacao['id']}/notas/{aluno['id']}", json={"valor": 0}, headers=escola).status_code == 204
    assert cliente.post(rota + "/publicar", json={"periodo_id": "p1"}, headers=professor_a["headers"]).json() == {"publicadas": 1}
    assert cliente.post(rota + "/publicar", json={"periodo_id": "p1"}, headers=escola).json() == {"publicadas": 0}
    assert {a["id"] for a in cliente.get(rota, headers=headers).json()} == {com_nota[0]["id"]} | {a["id"] for a in automaticas}
    assert cliente.post(rota + "/publicar", headers=escola).json() == {"publicadas": 1}
    assert {a["id"] for a in cliente.get(rota, headers=headers).json()} == {a["id"] for a in com_nota + automaticas}
    assert len(cliente.get(rota, headers=professor_a["headers"]).json()) == len(todas)


def test_aluno_ve_notas_de_recuperacao_e_final_sem_publicar_mas_p2_fica_escondida(cliente, escola, professor_a, criar_aluno_logado):
    aluno, headers = criar_aluno_logado()
    disciplina = professor_a["disciplina"]["id"]
    db.matricular(aluno["id"], disciplina)
    db.sincronizar_avaliacoes(disciplina)
    avaliacoes = db.listar_avaliacoes(disciplina)
    recuperacao = next(a for a in avaliacoes if a["tipo"] == "recuperacao" and a["periodo_id"] == "p2")
    final = next(a for a in avaliacoes if a["tipo"] == "final")
    p2 = next(a for a in avaliacoes if a["tipo"] == "obrigatoria" and a["periodo_id"] == "p2" and a["item_id"] == "i2")
    assert recuperacao["publicada"] is True and final["publicada"] is True
    assert p2["publicada"] is False
    for avaliacao, valor in ((recuperacao, 7), (final, 8), (p2, 9)):
        assert cliente.put(f"/avaliacoes/{avaliacao['id']}/notas/{aluno['id']}", json={"valor": valor}, headers=escola).status_code == 204
    resposta = cliente.get("/portal/estado", headers=headers)
    assert resposta.status_code == 200
    portal = resposta.json()
    ids = {a["id"] for a in portal["avaliacoes"]}
    assert {recuperacao["id"], final["id"]} <= ids
    assert p2["id"] not in ids
    assert {n["avaliacao_id"]: n["valor"] for n in portal["notas"]} == {recuperacao["id"]: 7, final["id"]: 8}
    equipe = cliente.get("/portal/estado", headers=escola)
    assert equipe.status_code == 200
    assert {n["avaliacao_id"]: n["valor"] for n in equipe.json()["notas"]} == {recuperacao["id"]: 7, final["id"]: 8, p2["id"]: 9}
