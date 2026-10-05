import seed


def test_seed_cria_dados_navegaveis(cliente):
    seed.popular()
    r = cliente.post("/auth/login", json={"email": "prof@escola.com", "senha": "escola123"})
    assert r.status_code == 200
    prof = {"Authorization": f"Bearer {r.json()['access_token']}"}
    painel = cliente.get("/dashboard", headers=prof).json()
    assert painel["total_alunos"] == 6 and painel["total_disciplinas"] == 4
    assert painel["ranking"] and painel["alunos_em_risco"]  # demo mostra os dois lados
    ana = cliente.post("/auth/login", json={"email": "ana@escola.com", "senha": "escola123"}).json()
    headers_ana = {"Authorization": f"Bearer {ana['access_token']}"}
    assert cliente.get(f"/alunos/{ana['aluno_id']}/boletim", headers=headers_ana).json()
    assert cliente.get("/avisos", headers=headers_ana).json()["total"] >= 2
    assert cliente.get(f"/alunos/{ana['aluno_id']}", headers=prof).json()["media"] == 9
