import db


def _criar_alunos(n):
    for i in range(1, n + 1):
        db.inserir_aluno(f"Aluno {i:02d}", 18 + i, f"M{i:03d}", i % 11)


def test_paginas_e_alem_do_fim(cliente, prof):
    _criar_alunos(12)
    p2 = cliente.get("/alunos?pagina=2&tamanho=5", headers=prof).json()
    assert [a["nome"] for a in p2["itens"]] == ["Aluno 06", "Aluno 07", "Aluno 08", "Aluno 09", "Aluno 10"]
    assert p2["total"] == 12 and p2["pagina"] == 2 and p2["tamanho"] == 5
    assert len(cliente.get("/alunos?pagina=3&tamanho=5", headers=prof).json()["itens"]) == 2
    alem = cliente.get("/alunos?pagina=4&tamanho=5", headers=prof).json()
    assert alem["itens"] == [] and alem["total"] == 12


def test_parametros_invalidos_422(cliente, prof):
    assert cliente.get("/alunos?tamanho=0", headers=prof).status_code == 422
    assert cliente.get("/alunos?pagina=0", headers=prof).status_code == 422
    assert cliente.get("/alunos?tamanho=101", headers=prof).status_code == 422
    assert cliente.get("/alunos?tamanho=100", headers=prof).status_code == 200


def test_busca_por_nome_ou_matricula_e_filtros(cliente, prof):
    _criar_alunos(12)
    por_nome = cliente.get("/alunos?q=aluno 03", headers=prof).json()
    assert por_nome["total"] == 1 and por_nome["itens"][0]["matricula"] == "M003"
    por_matricula = cliente.get("/alunos?q=m010", headers=prof).json()
    assert por_matricula["total"] == 1 and por_matricula["itens"][0]["nome"] == "Aluno 10"
    combinado = cliente.get("/alunos?idade_minima=28&q=aluno", headers=prof).json()
    assert combinado["total"] == 3  # idades 28, 29, 30
    assert cliente.get("/alunos?q=zzz", headers=prof).json() == {"itens": [], "total": 0, "pagina": 1, "tamanho": 10}


def test_disciplinas_paginadas_com_busca(cliente, prof):
    for nome in ["Python", "Java", "Banco de Dados", "Pyramid"]:
        db.inserir_disciplina(nome, 40)
    todas = cliente.get("/disciplinas", headers=prof).json()
    assert todas["total"] == 4 and len(todas["itens"]) == 4
    assert cliente.get("/disciplinas?q=py&tamanho=1", headers=prof).json()["total"] == 2
    assert len(cliente.get("/disciplinas?q=py&tamanho=1", headers=prof).json()["itens"]) == 1


def test_alunos_da_disciplina(cliente, prof, criar_aluno_logado):
    d = db.inserir_disciplina("Python", 40)
    ana, headers_ana = criar_aluno_logado()
    db.inserir_aluno("Bia", 21, "2", 0)
    db.matricular(ana["id"], d["id"])
    r = cliente.get(f"/disciplinas/{d['id']}/alunos", headers=prof)
    assert [a["nome"] for a in r.json()] == ["Ana"]
    assert cliente.get("/disciplinas/999/alunos", headers=prof).status_code == 404
    assert cliente.get(f"/disciplinas/{d['id']}/alunos", headers=headers_ana).status_code == 403
