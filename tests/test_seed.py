import db
import seed


def test_seed_cria_dados_navegaveis(cliente):
    seed.popular()
    r = cliente.post("/auth/login", json={"email": "escola@escola.com", "senha": "escola123"})
    assert r.status_code == 200
    assert r.json()["perfil"] == "escola"
    prof = {"Authorization": f"Bearer {r.json()['access_token']}"}
    painel = cliente.get("/dashboard", headers=prof).json()
    assert painel["total_alunos"] == 6 and painel["total_disciplinas"] == 4
    assert painel["ranking"] and painel["alunos_em_risco"]  # demo mostra os dois lados
    ana = cliente.post("/auth/login", json={"email": "ana@escola.com", "senha": "escola123"}).json()
    headers_ana = {"Authorization": f"Bearer {ana['access_token']}"}
    assert cliente.get(f"/alunos/{ana['aluno_id']}/boletim", headers=headers_ana).json()
    assert cliente.get("/avisos", headers=headers_ana).json()["total"] >= 2
    assert cliente.get(f"/alunos/{ana['aluno_id']}", headers=prof).json()["media"] == 9
    assert db.consultar("SELECT COUNT(*) AS n FROM usuarios", um=True)["n"] == 9
    escola = cliente.get("/auth/me", headers=prof).json()
    assert escola["nome"] == "Secretaria" and escola["senha_provisoria"] is False
    for email, nome, disciplinas in (
        ("prof@escola.com", "Prof. Carlos", ["Python", "Banco de Dados"]),
        ("marta@escola.com", "Profa. Marta", ["Algoritmos"]),
    ):
        login = cliente.post("/auth/login", json={"email": email, "senha": "escola123"})
        assert login.status_code == 200 and login.json()["perfil"] == "professor"
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        me = cliente.get("/auth/me", headers=headers).json()
        assert me["nome"] == nome and me["senha_provisoria"] is False
        assert [d["nome"] for d in db.consultar(
            "SELECT nome FROM disciplinas WHERE professor_id = %s ORDER BY id", (me["id"],),
        )] == disciplinas
    redes = db.consultar("SELECT * FROM disciplinas WHERE nome = 'Redes'", um=True)
    assert redes["professor_id"] is None
