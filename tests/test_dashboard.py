import db


def _montar(cliente, prof):
    """Ana: media 10, freq 100 (aprovada). Bia: media 4, freq 50 (em risco). Cai: sem nada."""
    d = db.inserir_disciplina("Python", 40)
    ana = db.inserir_aluno("Ana", 20, "1", 0)
    bia = db.inserir_aluno("Bia", 21, "2", 0)
    cai = db.inserir_aluno("Cai", 22, "3", 0)
    for a in (ana, bia):
        db.matricular(a["id"], d["id"])
    av = cliente.post(f"/disciplinas/{d['id']}/avaliacoes", json={"nome": "P1", "peso": 100}, headers=prof).json()
    cliente.put(f"/avaliacoes/{av['id']}/notas/{ana['id']}", json={"valor": 10}, headers=prof)
    cliente.put(f"/avaliacoes/{av['id']}/notas/{bia['id']}", json={"valor": 4}, headers=prof)
    for data, presentes in (("2026-10-01", (ana, bia)), ("2026-10-02", (ana,))):
        db.inserir_aula(d["id"], data)
        itens = [{"aluno_id": a["id"], "presente": a in presentes} for a in (ana, bia)]
        cliente.put(f"/disciplinas/{d['id']}/chamada", json={"data": data, "presencas": itens}, headers=prof)
    return ana, bia, cai


def test_situacao_aprovado_reprovado_e_vazio(cliente, prof):
    ana, bia, cai = _montar(cliente, prof)
    sit = lambda a: cliente.get(f"/alunos/{a['id']}/situacao", headers=prof).json()
    assert sit(ana) == {"media_geral": 10, "frequencia_geral": 100, "aprovado": True}
    assert sit(bia) == {"media_geral": 4, "frequencia_geral": 50, "aprovado": False}
    assert sit(cai) == {"media_geral": None, "frequencia_geral": None, "aprovado": None}
    assert cliente.get("/alunos/999/situacao", headers=prof).status_code == 404


def test_dashboard_bate_com_a_situacao_de_cada_aluno(cliente, prof):
    ana, bia, cai = _montar(cliente, prof)
    d = cliente.get("/dashboard", headers=prof).json()
    assert d["total_alunos"] == 3 and d["total_disciplinas"] == 1
    assert d["media_turma"] == 7 and d["frequencia_media"] == 75
    assert [r["nome"] for r in d["ranking"]] == ["Ana", "Bia"]
    assert [r["nome"] for r in d["alunos_em_risco"]] == ["Bia"]
    for aluno in d["ranking"]:
        sit = cliente.get(f"/alunos/{aluno['id']}/situacao", headers=prof).json()
        assert aluno["media_geral"] == sit["media_geral"] and aluno["frequencia_geral"] == sit["frequencia_geral"]


def test_dashboard_media_ponderada_bate_com_situacao(cliente, prof):
    d = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], d["id"])
    for nome, peso, nota in (("P1", 40, 10), ("P2", 60, 5)):
        r = cliente.post(f"/disciplinas/{d['id']}/avaliacoes", json={"nome": nome, "peso": peso}, headers=prof)
        assert r.status_code == 201
        av = r.json()
        assert cliente.put(f"/avaliacoes/{av['id']}/notas/{aluno['id']}", json={"valor": nota}, headers=prof).status_code == 204
    dashboard = cliente.get("/dashboard", headers=prof)
    assert dashboard.status_code == 200
    ranking = dashboard.json()["ranking"]
    assert len(ranking) == 1 and ranking[0]["id"] == aluno["id"]
    assert ranking[0]["media_geral"] == 7.0
    situacao = cliente.get(f"/alunos/{aluno['id']}/situacao", headers=prof)
    assert situacao.status_code == 200
    assert situacao.json()["media_geral"] == 7.0
    assert ranking[0]["media_geral"] == situacao.json()["media_geral"]


def test_dashboard_com_banco_vazio(cliente, prof):
    d = cliente.get("/dashboard", headers=prof).json()
    assert d == {"total_alunos": 0, "total_disciplinas": 0, "media_turma": None, "frequencia_media": None,
                 "alunos_em_risco": [], "ranking": []}


def test_permissoes(cliente, prof, criar_aluno_logado):
    ana, headers_ana = criar_aluno_logado()
    outro = db.inserir_aluno("Bia", 21, "2", 0)
    assert cliente.get("/dashboard", headers=headers_ana).status_code == 403
    assert cliente.get("/dashboard", headers=prof).status_code == 200
    assert cliente.get(f"/alunos/{ana['id']}/situacao", headers=headers_ana).status_code == 200
    assert cliente.get(f"/alunos/{outro['id']}/situacao", headers=headers_ana).status_code == 403
