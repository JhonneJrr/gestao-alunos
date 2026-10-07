from datetime import date, timedelta

import pytest

import auth
import db
import regras
import seed


@pytest.fixture
def dados_seed(monkeypatch):
    monkeypatch.delenv("SEED_SENHA", raising=False)
    seed.popular()


def test_seed_cria_dados_navegaveis(cliente, dados_seed):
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
    assert cliente.get("/avisos", headers=headers_ana).json()["total"] == 4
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
    assert redes["nome"] == "Redes"
    assert redes["professor_id"] is None


def test_seed_semestre_grades_e_aulas_relativos_a_hoje(dados_seed):
    hoje = date.today()
    semestre = db.semestre_ativo()
    assert semestre["nome"] == "2026.2"
    assert semestre["inicio"] == hoje - timedelta(days=63)
    assert semestre["fim"] == hoje + timedelta(days=70)
    assert semestre["encerrado_em"] is None
    assert len(db.listar_semestres()) == 1

    esperadas = {
        "Python": ("Prof. Carlos", [(2, "08:00", "09:40"), (4, "08:00", "09:40")]),
        "Banco de Dados": ("Prof. Carlos", [(2, "10:00", "11:40"), (3, "08:00", "09:40")]),
        "Algoritmos": ("Profa. Marta", [(3, "10:00", "11:40"), (4, "10:00", "11:40")]),
    }
    disciplinas = db.listar_disciplinas()["itens"]
    assert {d["nome"] for d in disciplinas} == {*esperadas, "Redes"}
    for disciplina in disciplinas:
        assert disciplina["semestre_id"] == semestre["id"]
        assert len(db.alunos_da_disciplina(disciplina["id"])) == 6
        if disciplina["nome"] == "Redes":
            continue
        professor, itens = esperadas[disciplina["nome"]]
        assert disciplina["professor_nome"] == professor
        grade = db.listar_grade(disciplina["id"])
        assert [(g["dia_semana"], g["hora_inicio"], g["hora_fim"]) for g in grade] == itens
        aulas = db.aulas_das_disciplinas([disciplina["id"]])
        datas = [hoje + timedelta(days=offset) for offset in range(-63, 71)]
        assert [a["data"] for a in aulas] == [
            dia for dia in datas if dia.isoweekday() in {item[0] for item in itens}
        ]
        passadas = [a for a in aulas if a["data"] < hoje]
        futuras = [a for a in aulas if a["data"] > hoje]
        assert len(passadas) == 18
        assert len(futuras) == 20
        assert all(a["chamada_feita"] for a in passadas)
        assert all(a["chamada_feita"] is False for a in aulas if a["data"] >= hoje)
        for aula in aulas:
            assert aula["origem"] == "grade" and aula["status"] == "agendada"
            item = next(item for item in itens if item[0] == aula["data"].isoweekday())
            assert (aula["hora_inicio"], aula["hora_fim"]) == item[1:]

    python = next(d for d in disciplinas if d["nome"] == "Python")
    redes = next(d for d in disciplinas if d["nome"] == "Redes")
    assert len(db.listar_grade(python["id"])) == 2
    assert db.listar_grade(redes["id"]) == []
    assert len(db.listar_aulas(python["id"])) >= 38
    assert db.listar_aulas(redes["id"]) == []
    assert python["professor_id"] == db.buscar_usuario_por_email("prof@escola.com")["id"]
    assert redes["professor_id"] is None
    assert db.consultar("SELECT COUNT(*) AS n FROM presencas", um=True)["n"] == 324
    assert db.consultar("""
        SELECT COUNT(*) AS n FROM presencas p JOIN aulas a ON a.id = p.aula_id
        WHERE a.disciplina_id = %s
    """, (redes["id"],), um=True)["n"] == 0


def test_seed_chamadas_e_resultados_de_negocio(dados_seed):
    hoje = date.today()
    alunos = db.listar_alunos()["itens"]
    assert [a["nome"] for a in alunos] == [
        "Ana Souza", "Bruno Lima", "Carla Dias", "Diego Alves", "Eva Rocha", "Fabio Neri",
    ]
    for disciplina in db.listar_disciplinas()["itens"]:
        matriculados = db.alunos_da_disciplina(disciplina["id"])
        assert [a["id"] for a in matriculados] == [a["id"] for a in alunos]
        assert [(a["nome"], a["peso"]) for a in db.listar_avaliacoes(disciplina["id"])] == [
            ("P1", 50), ("P2", 50),
        ]
        if disciplina["nome"] == "Redes":
            continue
        passadas = [a for a in db.listar_aulas(disciplina["id"]) if a["data"] < hoje]
        assert len(passadas) == 18
        for indice, aula in enumerate(passadas):
            presencas = db.presencas_do_dia(disciplina["id"], aula["data"])
            assert [p["aluno_id"] for p in presencas] == [a["id"] for a in matriculados]
            assert [p["presente"] for p in presencas] == [
                True, True, indice % 3 == 0, True, True, indice % 4 != 1,
            ]
        assert [a["presentes"] for a in db.frequencia_da_turma(disciplina["id"])] == [18, 18, 6, 18, 18, 13]

    medias = db.medias_por_aluno()
    percentuais = db.percentuais_por_aluno()
    painel = regras.montar_dashboard(db.todos_alunos_resumo(), medias, percentuais)
    assert painel["ranking"][0]["nome"] == "Ana Souza"
    assert painel["ranking"][0]["media_geral"] == 9.0
    assert painel["ranking"][0]["frequencia_geral"] == 100.0
    assert {a["nome"] for a in painel["alunos_em_risco"]} == {"Carla Dias", "Fabio Neri"}
    for aluno, media, presentes in zip(alunos, [9.0, 6.0, 3.75, 8.5, 6.25, 4.75], [18, 18, 6, 18, 18, 13]):
        boletim = regras.montar_boletim(db.linhas_boletim(aluno["id"]))
        assert [m["media"] for m in boletim[:3]] == [media] * 3
        assert [n["valor"] for m in boletim[:3] for n in m["notas"]] == {
            "Ana Souza": [9.5, 8.5] * 3, "Bruno Lima": [7.0, 5.0] * 3,
            "Carla Dias": [4.0, 3.5] * 3, "Diego Alves": [8.0, 9.0] * 3,
            "Eva Rocha": [6.0, 6.5] * 3, "Fabio Neri": [5.0, 4.5] * 3,
        }[aluno["nome"]]
        assert boletim[3]["disciplina"]["nome"] == "Redes"
        assert boletim[3]["media"] is None
        assert [n["valor"] for n in boletim[3]["notas"]] == [None, None]
        frequencias = db.linhas_frequencia_aluno(aluno["id"])
        assert [(f["aulas"], f["presentes"]) for f in frequencias] == [(18, presentes)] * 3 + [(0, 0)]
        resumo = regras.resumo(medias[aluno["id"]], percentuais[aluno["id"]])
        assert resumo["media_geral"] == media
        assert resumo["frequencia_geral"] == pytest.approx(presentes / 18 * 100)
        assert resumo["aprovado"] is (aluno["nome"] not in {"Carla Dias", "Fabio Neri"})
        if aluno["nome"] in {"Bruno Lima", "Diego Alves", "Eva Rocha"}:
            assert resumo["frequencia_geral"] >= 75
        if aluno["nome"] == "Carla Dias":
            assert resumo["media_geral"] == pytest.approx(3.8, abs=0.1)
            assert resumo["frequencia_geral"] < 75
        if aluno["nome"] == "Fabio Neri":
            assert resumo["media_geral"] < 6
            assert resumo["frequencia_geral"] == pytest.approx(75, abs=3)


def test_seed_preserva_avisos_e_acrescenta_autores_por_disciplina(dados_seed):
    hoje = date.today()
    avisos = db.listar_avisos()
    assert avisos["total"] == 4
    gerais = [a for a in avisos["itens"] if a["disciplina_id"] is None]
    assert {(a["titulo"], a["mensagem"], a["data"]) for a in gerais} == {
        ("Bem-vindos ao semestre", "As aulas começam na segunda-feira.", hoje - timedelta(days=16)),
        ("Prova de Python", "A P1 de Python será na próxima semana.", hoje - timedelta(days=8)),
    }
    disciplinares = [a for a in avisos["itens"] if a["disciplina_id"] is not None]
    assert {(a["disciplina_nome"], a["autor_nome"]) for a in disciplinares} == {
        ("Algoritmos", "Profa. Marta"), ("Python", "Prof. Carlos"),
    }
    for aviso in disciplinares:
        disciplina = db.buscar_disciplina(aviso["disciplina_id"])
        assert aviso["autor_id"] == disciplina["professor_id"]
        assert aviso["data"] == hoje
        assert aviso["titulo"] and aviso["mensagem"]


def test_seed_respeita_senha_configurada(monkeypatch):
    monkeypatch.setenv("SEED_SENHA", "senha-da-demonstracao")
    seed.popular()
    usuarios = db.consultar("SELECT * FROM usuarios ORDER BY id")
    assert len(usuarios) == 9
    for usuario in usuarios:
        assert auth.senha_confere("senha-da-demonstracao", usuario["senha_hash"])
