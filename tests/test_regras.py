import regras


def test_media_ponderada():
    assert regras.media_ponderada([]) is None
    assert regras.media_ponderada([(10, 40)]) == 10
    assert regras.media_ponderada([(10, 40), (5, 60)]) == 7.0


def test_media_simples_ignora_none():
    assert regras.media_simples([]) is None
    assert regras.media_simples([None, None]) is None
    assert regras.media_simples([8, None, 6]) == 7


def test_percentual():
    assert regras.percentual(0, 0) is None
    assert regras.percentual(1, 2) == 50
    assert regras.percentual(0, 4) == 0


def test_aprovado():
    assert regras.aprovado(6, 75) is True
    assert regras.aprovado(5.9, 100) is False
    assert regras.aprovado(10, 74.9) is False
    assert regras.aprovado(None, 100) is None
    assert regras.aprovado(7, None) is None


def test_montar_boletim_parcial_e_disciplina_sem_avaliacao():
    linhas = [
        {"d_id": 1, "d_nome": "Py", "carga_horaria": 40, "a_id": 1, "a_nome": "P1", "peso": 40, "valor": 10.0},
        {"d_id": 1, "d_nome": "Py", "carga_horaria": 40, "a_id": 2, "a_nome": "P2", "peso": 60, "valor": None},
        {"d_id": 2, "d_nome": "Java", "carga_horaria": 30, "a_id": None, "a_nome": None, "peso": None, "valor": None},
    ]
    py, java = regras.montar_boletim(linhas)
    assert py["media"] == 10 and py["parcial"] is True and len(py["notas"]) == 2
    assert java["media"] is None and java["parcial"] is False and java["notas"] == []


def test_resumo_e_dashboard():
    assert regras.resumo([], []) == {"media_geral": None, "frequencia_geral": None, "aprovado": None}
    assert regras.resumo([8, 6], [(2, 2), (0, 0), (1, 2)]) == {"media_geral": 7, "frequencia_geral": 75, "aprovado": True}
    alunos = [{"id": 1, "nome": "Ana"}, {"id": 2, "nome": "Bia"}, {"id": 3, "nome": "Cai"}]
    d = regras.montar_dashboard(alunos, {1: [9], 2: [4]}, {1: [(1, 1)], 2: [(1, 1)]})
    assert d["total_alunos"] == 3 and d["media_turma"] == 6.5 and d["frequencia_media"] == 100
    assert [r["nome"] for r in d["ranking"]] == ["Ana", "Bia"]
    assert [r["nome"] for r in d["alunos_em_risco"]] == ["Bia"]


def test_frequencia_geral_soma_presentes_e_aulas_de_disciplinas_desiguais():
    assert regras.resumo([6], [(0, 10), (90, 90), (0, 0)]) == {
        "media_geral": 6, "frequencia_geral": 90, "aprovado": True,
    }
    assert regras.resumo([6], [(0, 10), (70, 90)])["aprovado"] is False
    assert regras.resumo([6], [(0, 0)])["frequencia_geral"] is None
    painel = regras.montar_dashboard([{"id": 1, "nome": "Ana"}], {1: [6]}, {1: [(0, 10), (90, 90)]})
    assert painel["frequencia_media"] == 90
    assert painel["ranking"][0]["frequencia_geral"] == 90
    assert painel["alunos_em_risco"] == []
