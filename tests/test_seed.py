from datetime import date, timedelta

import pytest

import auth
import db
import regras
import seed
from routers.pedidos import conferir_data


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
    avisos_ana = cliente.get("/avisos", headers=headers_ana).json()
    assert avisos_ana["total"] == 3
    assert {a["titulo"] for a in avisos_ana["itens"]} == {
        "Bem-vindos ao semestre", "Prova de Python", "Atividades de Python",
    }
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
        assert [a["nome"] for a in db.alunos_da_disciplina(disciplina["id"])] == {
            "Python": ["Ana Souza", "Bruno Lima", "Carla Dias"],
            "Banco de Dados": ["Ana Souza", "Bruno Lima", "Carla Dias"],
            "Algoritmos": ["Diego Alves", "Fabio Neri"], "Redes": ["Eva Rocha"],
        }[disciplina["nome"]]
        if disciplina["nome"] == "Redes":
            continue
        professor, itens = esperadas[disciplina["nome"]]
        assert disciplina["professor_nome"] == professor
        grade = db.listar_grade(disciplina["id"])
        assert [(g["dia_semana"], g["hora_inicio"], g["hora_fim"]) for g in grade] == itens
        # A aula extra do pedido aprovado (seed da agenda) nao e de grade: conferida em outro teste.
        aulas = [a for a in db.aulas_das_disciplinas([disciplina["id"]]) if a["origem"] == "grade"]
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
    assert db.consultar("SELECT COUNT(*) AS n FROM presencas", um=True)["n"] == 144
    assert db.consultar("""
        SELECT COUNT(*) AS n FROM presencas p JOIN aulas a ON a.id = p.aula_id
        WHERE a.disciplina_id = %s
    """, (redes["id"],), um=True)["n"] == 0


def test_seed_chamadas_e_resultados_de_negocio(dados_seed):
    hoje = date.today()
    regra = db.buscar_regra_avaliacao()
    assert db.consultar("SELECT dados FROM regra_avaliacao WHERE id = 1", um=True)["dados"] == regra
    assert [p["fechado"] for p in regra["periodos"]] == [False, False]
    alunos = db.listar_alunos()["itens"]
    assert [a["nome"] for a in alunos] == [
        "Ana Souza", "Bruno Lima", "Carla Dias", "Diego Alves", "Eva Rocha", "Fabio Neri",
    ]
    alunos_por_disciplina = {
        "Python": [0, 1, 2], "Banco de Dados": [0, 1, 2], "Algoritmos": [3, 5], "Redes": [4],
    }
    for disciplina in db.listar_disciplinas()["itens"]:
        matriculados = db.alunos_da_disciplina(disciplina["id"])
        indices = alunos_por_disciplina[disciplina["nome"]]
        assert [a["id"] for a in matriculados] == [alunos[i]["id"] for i in indices]
        avaliacoes = db.listar_avaliacoes(disciplina["id"])
        assert len(avaliacoes) == 7
        obrigatorias = [a for a in avaliacoes if a["tipo"] == "obrigatoria"]
        assert [(a["periodo_id"], a["nome"], a["peso"], a["publicada"]) for a in obrigatorias] == [
            ("p1", "P1", 1, True), ("p1", "P2", 1, True),
            ("p2", "P1", 1, False), ("p2", "P2", 1, False),
        ]
        assert obrigatorias[-1]["prazo"] == hoje + timedelta(days=14)
        assert all(a["publicada"] for a in avaliacoes if a["periodo_id"] == "p1")
        if disciplina["nome"] == "Redes":
            continue
        passadas = [a for a in db.listar_aulas(disciplina["id"]) if a["data"] < hoje]
        assert len(passadas) == 18
        for indice, aula in enumerate(passadas):
            presencas = db.presencas_do_dia(disciplina["id"], aula["data"])
            assert [p["aluno_id"] for p in presencas] == [a["id"] for a in matriculados]
            esperadas = [True, True, indice % 3 == 0, True, True, indice % 4 != 1]
            assert [p["presente"] for p in presencas] == [esperadas[i] for i in indices]
        assert [a["presentes"] for a in db.frequencia_da_turma(disciplina["id"])] == [
            [18, 18, 6, 18, 18, 13][i] for i in indices
        ]

    medias = db.medias_por_aluno()
    percentuais = db.percentuais_por_aluno()
    painel = regras.montar_dashboard(db.todos_alunos_resumo(), medias, percentuais, regra)
    assert painel["ranking"][0]["nome"] == "Ana Souza"
    assert painel["ranking"][0]["media_geral"] == 9.0
    assert painel["ranking"][0]["frequencia_geral"] == 100.0
    assert {a["nome"] for a in painel["alunos_em_risco"]} == {"Carla Dias", "Fabio Neri"}
    materias_por_aluno = [
        ["Python", "Banco de Dados"], ["Python", "Banco de Dados"], ["Python", "Banco de Dados"],
        ["Algoritmos"], ["Redes"], ["Algoritmos"],
    ]
    notas_por_aluno = [
        [9.5, 8.5, None, 9, 9, None, None], [7, 5, None, 6.5, 5.5, None, None],
        [4, 3.5, None, 3.5, 4, None, None], [8, 9, None, 7.5, 9.5, None, None],
        [6, 6.5, None, 5.5, 7, None, None], [5, 4.5, None, 4.5, 5, None, None],
    ]
    medias_disciplinas = [[9, 9], [6, 6], [4.9, 3.8], [8.5], [6.3], [4.8]]
    for i, (aluno, media, presentes) in enumerate(zip(alunos, [9, 6, 4.35, 8.5, 6.3, 4.8], [18, 18, 6, 18, 0, 13])):
        boletim = regras.montar_boletim(db.linhas_boletim(aluno["id"]), regra)
        quantidade = len(materias_por_aluno[i])
        assert [m["disciplina"]["nome"] for m in boletim] == materias_por_aluno[i]
        assert [m["media"] for m in boletim] == medias_disciplinas[i]
        esperadas = notas_por_aluno[i] * quantidade
        if i == 2:
            esperadas[2] = 8
        assert [n["valor"] for m in boletim for n in m["notas"]] == esperadas
        frequencias = db.linhas_frequencia_aluno(aluno["id"])
        assert [(f["aulas"], f["presentes"]) for f in frequencias] == [
            (0 if i == 4 else 18, presentes)
        ] * quantidade
        resumo = regras.resumo(medias.get(aluno["id"], []), percentuais[aluno["id"]], regra)
        assert resumo["media_geral"] == media
        if i == 4:
            assert resumo["frequencia_geral"] is None and resumo["aprovado"] is True
            assert float(aluno["media"]) == 6.3
        else:
            assert resumo["frequencia_geral"] == pytest.approx(presentes / 18 * 100)
            assert resumo["aprovado"] is (aluno["nome"] not in {"Carla Dias", "Fabio Neri"})
        if aluno["nome"] in {"Bruno Lima", "Diego Alves"}:
            assert resumo["frequencia_geral"] >= 75
        if aluno["nome"] == "Carla Dias":
            assert resumo["media_geral"] == 4.35
            assert resumo["frequencia_geral"] < 75
        if aluno["nome"] == "Fabio Neri":
            assert resumo["media_geral"] < 6
            assert resumo["frequencia_geral"] == pytest.approx(75, abs=3)
    python = db.consultar("SELECT id FROM disciplinas WHERE nome = 'Python'", um=True)
    assert db.listar_conselho() == [{"aluno_id": alunos[2]["id"], "disciplina_id": python["id"]}]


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


# ---------------------------------------------------------------------------
# Turmas, salas, calendario e pedidos de aula extra no seed
# ---------------------------------------------------------------------------

def test_seed_cria_turmas_salas_e_vincula_as_disciplinas(dados_seed):
    assert [t["nome"] for t in db.listar_turmas()] == ["1º A", "2º A", "3º A"]
    assert [s["nome"] for s in db.listar_salas()] == ["Auditório", "Lab. de Informática", "Sala 101", "Sala 102"]
    esperadas = {
        "Python": ("1º A", "Lab. de Informática"), "Banco de Dados": ("1º A", "Lab. de Informática"),
        "Algoritmos": ("2º A", "Sala 101"), "Redes": ("3º A", "Sala 102"),
    }
    for disciplina in db.listar_disciplinas()["itens"]:
        assert (disciplina["turma_nome"], disciplina["sala_nome"]) == esperadas[disciplina["nome"]]
    assert [(a["nome"], a["turma_nome"]) for a in db.listar_alunos()["itens"]] == [
        ("Ana Souza", "1º A"), ("Bruno Lima", "1º A"), ("Carla Dias", "1º A"),
        ("Diego Alves", "2º A"), ("Eva Rocha", "3º A"), ("Fabio Neri", "2º A"),
    ]
    assert db.consultar("""
        SELECT m.aluno_id FROM matriculas m JOIN alunos al ON al.id = m.aluno_id
        JOIN disciplinas d ON d.id = m.disciplina_id WHERE al.turma_id IS DISTINCT FROM d.turma_id
    """) == []
    assert db.consultar("SELECT COUNT(*) AS n FROM matriculas", um=True)["n"] == 9
    assert db.consultar("""
        SELECT n.aluno_id FROM notas n JOIN avaliacoes a ON a.id = n.avaliacao_id
        WHERE NOT EXISTS (SELECT 1 FROM matriculas m
                          WHERE m.aluno_id = n.aluno_id AND m.disciplina_id = a.disciplina_id)
    """) == []
    assert db.consultar("SELECT COUNT(*) AS n FROM notas", um=True)["n"] == 37
    assert db.consultar("""
        SELECT p.aluno_id FROM presencas p JOIN aulas a ON a.id = p.aula_id
        WHERE NOT EXISTS (SELECT 1 FROM matriculas m
                          WHERE m.aluno_id = p.aluno_id AND m.disciplina_id = a.disciplina_id)
    """) == []
    assert db.consultar("SELECT COUNT(*) AS n FROM presencas", um=True)["n"] == 144


def test_seed_grade_sem_choque_de_professor_turma_sala_nem_ocupacao(dados_seed):
    semestre = db.semestre_ativo()
    for disciplina in db.listar_disciplinas()["itens"]:
        grade = db.listar_grade(disciplina["id"])
        professor = db.buscar_usuario(disciplina["professor_id"]) if disciplina["professor_id"] else None
        ocupacoes = db.listar_ocupacoes(professor["id"]) if professor else []
        outras = db.grades_do_semestre(semestre["id"], disciplina["id"])
        assert regras.choque_grade(grade, ocupacoes, outras, professor, db.buscar_disciplina(disciplina["id"])) is None
        assert regras.horario_da_grade_invalido(grade) is None


def test_seed_cria_o_calendario_de_2026(dados_seed):
    eventos = db.listar_eventos({"perfil": "escola"})
    por_tipo = {}
    for evento in eventos:
        por_tipo.setdefault(evento["tipo"], []).append(evento)
    assert {tipo: len(itens) for tipo, itens in por_tipo.items()} == {
        "bimestre": 4, "feriado": 10, "prova": 4, "entrega": 1, "gincana": 1, "evento": 1, "reuniao": 1, "conselho": 1,
    }
    feriados = {e["titulo"]: (e["data"], e["fim"]) for e in por_tipo["feriado"]}
    assert feriados == {
        "Carnaval": (date(2026, 2, 16), date(2026, 2, 18)), "Sexta-feira Santa": (date(2026, 4, 3), None),
        "Tiradentes": (date(2026, 4, 21), None), "Dia do Trabalho": (date(2026, 5, 1), None),
        "Corpus Christi": (date(2026, 6, 4), None), "Recesso escolar": (date(2026, 7, 6), date(2026, 7, 31)),
        "Independência do Brasil": (date(2026, 9, 7), None), "Nossa Senhora Aparecida": (date(2026, 10, 12), None),
        "Finados": (date(2026, 11, 2), None), "Consciência Negra": (date(2026, 11, 20), None),
    }
    bimestres = sorted(por_tipo["bimestre"], key=lambda e: e["data"])
    assert [e["titulo"] for e in bimestres] == ["1º bimestre", "2º bimestre", "3º bimestre", "4º bimestre"]
    assert bimestres[-1]["fim"] == date(2026, 12, 11)
    assert all(a["fim"] < b["data"] for a, b in zip(bimestres, bimestres[1:]))
    # provas ligadas as disciplinas do seed, na turma delas
    por_disciplina = {d["id"]: d for d in db.listar_disciplinas()["itens"]}
    for prova in por_tipo["prova"]:
        disciplina = por_disciplina[prova["disciplina_id"]]
        assert prova["todas_turmas"] is False and prova["turma_ids"] == [disciplina["turma_id"]]
        assert prova["hora_inicio"] and prova["hora_fim"]
    assert {p["titulo"] for p in por_tipo["prova"]} >= {"P2 de Python"}
    assert por_tipo["gincana"][0]["todas_turmas"] and por_tipo["evento"][0]["titulo"] == "Feira de ciências"
    assert por_tipo["reuniao"][0]["titulo"] == "Reunião de pais"
    assert por_tipo["conselho"][0]["titulo"] == "Conselho de classe"
    # tudo passa pela mesma regra de validacao do calendario
    for evento in eventos:
        assert regras.validar_evento(evento) is None


def test_seed_cria_os_tres_pedidos_de_aula_extra(dados_seed):
    pedidos = {p["status"]: p for p in db.listar_pedidos({"perfil": "escola"})}
    assert set(pedidos) == {"pendente", "aprovada", "recusada"}
    assert len(db.listar_pedidos({"perfil": "escola"})) == 3
    assert pedidos["pendente"]["professor_nome"] == "Profa. Marta"
    assert pedidos["pendente"]["disciplina_nome"] == "Algoritmos" and pedidos["pendente"]["aula_id"] is None
    aprovado = pedidos["aprovada"]
    aula = db.buscar_aula(aprovado["aula_id"])
    assert aula["origem"] == "extra" and aula["data"] == aprovado["data"] and aula["disciplina_id"] == aprovado["disciplina_id"]
    assert pedidos["recusada"]["resposta"] and pedidos["recusada"]["aula_id"] is None
    assert all(p["sugestao"] is None for p in pedidos.values())
    # os pedidos pendente e recusado passam na conferencia de data: dia util, fora de feriado, sem choque
    semestre = db.semestre_ativo()
    for status in ("pendente", "recusada"):
        pedido = pedidos[status]
        disciplina = db.buscar_disciplina(pedido["disciplina_id"])
        assert conferir_data(
            disciplina, pedido["data"], pedido["hora_inicio"], pedido["hora_fim"], pedido["sala_id"], semestre,
        ) is None
    # o aprovado ocupa o horario: um novo pedido igual da turma dele agora chocaria
    disciplina = db.buscar_disciplina(aprovado["disciplina_id"])
    assert conferir_data(
        disciplina, aprovado["data"], aprovado["hora_inicio"], aprovado["hora_fim"], aprovado["sala_id"], semestre,
        ignorar_aula_id=aula["id"],
    ) is None


def test_seed_repetido_e_deterministico_e_nao_duplica(dados_seed):
    def retrato():
        return (
            db.listar_turmas(), db.listar_salas(), db.listar_eventos({"perfil": "escola"}),
            db.listar_pedidos({"perfil": "escola"}),
            db.consultar("SELECT COUNT(*) AS n FROM aulas", um=True)["n"],
            db.listar_alunos()["itens"], db.consultar("SELECT * FROM matriculas ORDER BY id"),
            db.consultar("SELECT * FROM notas ORDER BY avaliacao_id, aluno_id"),
            db.consultar("SELECT * FROM presencas ORDER BY aula_id, aluno_id"),
        )

    primeiro = retrato()
    seed.popular()
    assert retrato() == primeiro
    assert len(primeiro[0]) == 3 and len(primeiro[1]) == 4 and len(primeiro[2]) == 23 and len(primeiro[3]) == 3
