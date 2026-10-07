import copy
import io
import json
from datetime import date, timedelta
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError

import pytest

import db
import gemini
import regras

GERAR_REAL = gemini.gerar


def horario(dia=2, inicio="08:00", fim="09:40"):
    # Os itens de grade devolvem sala_id (nulo quando nao ha sala).
    return {"dia_semana": dia, "hora_inicio": inicio, "hora_fim": fim, "sala_id": None}


def ocupado(dia=2, inicio="08:00", fim="09:40", motivo=""):
    # Horario ocupado do professor: nao tem sala.
    return {"dia_semana": dia, "hora_inicio": inicio, "hora_fim": fim, "motivo": motivo}


MENSAGENS = [{"papel": "usuario", "texto": "Organize a grade."}]


@pytest.fixture(autouse=True)
def assistente_simulado(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-de-teste")
    chamadas = []

    def gerar(sistema, mensagens, modelos=None):
        chamadas.append((sistema, copy.deepcopy(mensagens), modelos))
        return {"resposta": "Posso ajudar.", "proposta": []}, "modelo-teste"

    monkeypatch.setattr(gemini, "gerar", gerar)
    return chamadas


def simular_proposta(monkeypatch, proposta):
    chamadas = []

    def gerar(sistema, mensagens, modelos=None):
        chamadas.append((sistema, copy.deepcopy(mensagens), modelos))
        return {"resposta": "Sugestão de grade.", "proposta": copy.deepcopy(proposta)}, "modelo-teste"

    monkeypatch.setattr(gemini, "gerar", gerar)
    return chamadas


def test_assistente_permissoes(cliente, escola, professor_a, criar_aluno_logado, assistente_simulado):
    _, aluno_headers = criar_aluno_logado()
    for headers, codigo in (({}, 401), (professor_a["headers"], 403), (aluno_headers, 403), (escola, 200)):
        resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=headers)
        assert resposta.status_code == codigo
        if codigo == 200:
            assert resposta.json() == {"resposta": "Posso ajudar.", "proposta": [], "recusados": []}
        else:
            assert resposta.json() == {"detail": "Não autenticado" if codigo == 401 else "Sem permissão"}
    assert len(assistente_simulado) == 1


@pytest.mark.parametrize("mensagens", [
    [], MENSAGENS * 31, [{"papel": "ia", "texto": "Olá"}],
    [{"papel": "outro", "texto": "Olá"}], [{"papel": "usuario", "texto": ""}],
    [{"papel": "usuario", "texto": "x" * 2001}],
])
def test_assistente_valida_conversa(cliente, escola, assistente_simulado, mensagens):
    resposta = cliente.post("/ia/grade", json={"mensagens": mensagens}, headers=escola)
    assert resposta.status_code == 422 and resposta.json()["detail"]
    assert assistente_simulado == []
    valida = [{"papel": "ia", "texto": "x" * 2000}] * 29 + [{"papel": "usuario", "texto": "x"}]
    resposta = cliente.post("/ia/grade", json={"mensagens": valida}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["resposta"] == "Posso ajudar."
    assert len(assistente_simulado) == 1


def test_assistente_sem_chave(cliente, escola, monkeypatch, assistente_simulado):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 503
    assert resposta.json() == {"detail": "O assistente não está configurado neste servidor."}
    assert assistente_simulado == []
    monkeypatch.setenv("GEMINI_API_KEY", "chave-de-teste")
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["proposta"] == []
    assert len(assistente_simulado) == 1


@pytest.mark.parametrize("excecao, codigo, mensagem", [
    (gemini.LimiteDeUso, 429, "O assistente atingiu o limite de uso. Tente de novo em alguns minutos."),
    (gemini.FalhaAssistente, 502, "Não consegui falar com o assistente. Tente de novo."),
    (gemini.NaoConfigurado, 503, "O assistente não está configurado neste servidor."),
])
def test_assistente_mapeia_excecoes(cliente, escola, monkeypatch, excecao, codigo, mensagem):
    def falhar(*args, **kwargs):
        raise excecao()

    monkeypatch.setattr(gemini, "gerar", falhar)
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == codigo and resposta.json() == {"detail": mensagem}
    simular_proposta(monkeypatch, [])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["resposta"] == "Sugestão de grade."


def test_assistente_sem_semestre(cliente, escola, semestre, assistente_simulado):
    db.encerrar_semestre(semestre["id"])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 409 and resposta.json() == {"detail": "Não há semestre ativo."}
    assert assistente_simulado == []
    db.inserir_semestre("Novo", date.today(), date.today() + timedelta(days=30))
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["recusados"] == []


def test_assistente_proposta_nomes_contexto_sem_alunos_e_sem_gravar(
    cliente, escola, professor_a, professor_b, semestre, criar_aluno_logado, monkeypatch,
):
    aluno, _ = criar_aluno_logado(nome="Aluno reservado", email="reservado@escola.com")
    disciplina_id = professor_a["disciplina"]["id"]
    db.matricular(aluno["id"], disciplina_id)
    db.salvar_grade(disciplina_id, [horario(5)])
    aulas = db.listar_aulas(disciplina_id)
    ocupacao = ocupado(1, "08:00", "12:00", "Outra escola")
    db.salvar_ocupacoes(professor_a["usuario"]["id"], [ocupacao])
    chamadas = simular_proposta(monkeypatch, [{"disciplina_id": disciplina_id, "itens": [horario()]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200
    assert resposta.json() == {
        "resposta": "Sugestão de grade.", "proposta": [{"disciplina_id": disciplina_id,
            "disciplina_nome": "Disciplina A", "professor_nome": "Professor A", "itens": [horario()]}],
        "recusados": [],
    }
    assert len(chamadas) == 1 and chamadas[0][1] == MENSAGENS
    contexto = chamadas[0][0]
    for texto in ("Professor A", "Disciplina A", "40", "Outra escola", "12:00", "08:00",
                  "Teste", str(semestre["inicio"]), str(semestre["fim"]), "sexta", "10:00", "11:40",
                  "13:30", "15:10", "15:30", "17:10", "COMPLETA", "português", "já tem grade"):
        assert texto in contexto
    assert "Aluno reservado" not in contexto and "reservado@escola.com" not in contexto
    for professor in (professor_a, professor_b):
        assert professor["usuario"]["email"] not in contexto
        assert professor["usuario"]["nome"] in contexto
    dados_contexto = json.loads(contexto.split("Contexto: ", 1)[1])
    assert dados_contexto["professores"] == [
        {"id": professor_a["usuario"]["id"], "nome": "Professor A", "ocupacoes": [ocupacao]},
        {"id": professor_b["usuario"]["id"], "nome": "Professor B", "ocupacoes": []},
    ]
    assert dados_contexto["disciplinas"][0] == {
        "id": disciplina_id, "nome": "Disciplina A", "carga_horaria": 40,
        "professor_id": professor_a["usuario"]["id"], "professor_nome": "Professor A",
        "turma": None, "sala": None, "grade": [horario(5)],
    }
    assert dados_contexto["turmas"] == [] and dados_contexto["salas"] == []
    assert db.listar_grade(disciplina_id) == [horario(5)]
    assert db.listar_aulas(disciplina_id) == aulas
    assert db.listar_ocupacoes(professor_a["usuario"]["id"]) == [ocupacao]


def test_assistente_contexto_professor_sem_nome_preserva_saida(cliente, escola, professor_a, monkeypatch):
    professor_id = professor_a["usuario"]["id"]
    disciplina_id = professor_a["disciplina"]["id"]
    db.executar("UPDATE usuarios SET nome = NULL WHERE id = %s", (professor_id,))
    ocupacao = ocupado(1, "08:00", "09:40", "Outra escola")
    db.salvar_ocupacoes(professor_id, [ocupacao])
    chamadas = simular_proposta(monkeypatch, [{"disciplina_id": disciplina_id, "itens": [horario()]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200
    assert resposta.json()["proposta"][0]["professor_nome"] == professor_a["usuario"]["email"]
    sistema = chamadas[0][0]
    assert professor_a["usuario"]["email"] not in sistema
    contexto = json.loads(sistema.split("Contexto: ", 1)[1])
    assert contexto["professores"] == [{"id": professor_id, "nome": f"Professor {professor_id}",
                                        "ocupacoes": [ocupacao]}]
    assert contexto["disciplinas"][0]["professor_nome"] == f"Professor {professor_id}"


@pytest.mark.parametrize("inverter", [False, True])
def test_assistente_aceita_troca_de_horarios(cliente, escola, professor_a, professor_b, monkeypatch, inverter):
    a = professor_a["disciplina"]["id"]
    b = professor_b["disciplina"]["id"]
    db.salvar_grade(a, [horario(2)])
    db.salvar_grade(b, [horario(3)])
    proposta = [{"disciplina_id": a, "itens": [horario(3)]},
                {"disciplina_id": b, "itens": [horario(2)]}]
    if inverter:
        proposta.reverse()
    chamadas = simular_proposta(monkeypatch, proposta)
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200
    esperada = [
        {"disciplina_id": a, "disciplina_nome": "Disciplina A", "professor_nome": "Professor A", "itens": [horario(3)]},
        {"disciplina_id": b, "disciplina_nome": "Disciplina B", "professor_nome": "Professor B", "itens": [horario(2)]},
    ]
    assert resposta.json() == {"resposta": "Sugestão de grade.",
                               "proposta": esperada[::-1] if inverter else esperada, "recusados": []}
    assert len(chamadas) == 1


def test_assistente_recusa_cadeia_quando_professor_impede_mudanca(
    cliente, escola, professor_a, professor_b, monkeypatch,
):
    a = professor_a["disciplina"]["id"]
    b = professor_b["disciplina"]["id"]
    db.salvar_grade(a, [horario(2)])
    db.salvar_grade(b, [horario(3)])
    db.salvar_ocupacoes(professor_b["usuario"]["id"], [{**horario(4), "motivo": "Outra escola"}])
    chamadas = simular_proposta(monkeypatch, [
        {"disciplina_id": a, "itens": [horario(3)]},
        {"disciplina_id": b, "itens": [horario(4)]},
    ])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200
    assert resposta.json() == {"resposta": "Sugestão de grade.", "proposta": [], "recusados": [
        {"disciplina_id": a, "disciplina_nome": "Disciplina A", "motivo": "Choca com Disciplina B (quarta, 08:00–09:40)."},
        {"disciplina_id": b, "disciplina_nome": "Disciplina B",
         "motivo": "Choca com um horário ocupado de Professor B (quinta, 08:00–09:40: Outra escola)."},
    ]}
    assert len(chamadas) == 2


def test_assistente_ultima_disciplina_repetida_e_itens_unicos(
    cliente, escola, professor_a, professor_b, monkeypatch,
):
    a = professor_a["disciplina"]["id"]
    b = professor_b["disciplina"]["id"]
    chamadas = simular_proposta(monkeypatch, [
        {"disciplina_id": a, "itens": [horario(7)]},
        {"disciplina_id": b, "itens": [horario(2)]},
        {"disciplina_id": a, "itens": [horario(4), horario(3), horario(4)]},
    ])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200
    assert resposta.json() == {"resposta": "Sugestão de grade.", "proposta": [
        {"disciplina_id": b, "disciplina_nome": "Disciplina B", "professor_nome": "Professor B", "itens": [horario(2)]},
        {"disciplina_id": a, "disciplina_nome": "Disciplina A", "professor_nome": "Professor A",
         "itens": [horario(4), horario(3)]},
    ], "recusados": []}
    assert len(chamadas) == 1


def test_assistente_descarta_outro_semestre(cliente, escola, professor_a, semestre, monkeypatch):
    antiga = professor_a["disciplina"]
    db.encerrar_semestre(semestre["id"])
    db.inserir_semestre("Novo", date.today(), date.today() + timedelta(days=30))
    nova = db.inserir_disciplina("Redes", 40)
    chamadas = simular_proposta(monkeypatch, [
        {"disciplina_id": antiga["id"], "itens": [horario(7)]},
        {"disciplina_id": nova["id"], "itens": [horario()]},
    ])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200
    assert resposta.json()["proposta"] == [{"disciplina_id": nova["id"], "disciplina_nome": "Redes",
        "professor_nome": None, "itens": [horario()]}]
    assert resposta.json()["recusados"] == [] and len(chamadas) == 1


@pytest.mark.parametrize("fonte, motivo", [
    ("janela", "Horário fora da janela da escola (segunda a sexta, 08:00–17:10)."),
    ("ocupacao", "Choca com um horário ocupado de Professor A (terça, 08:00–09:40: Outra escola)."),
    ("disciplina", "Choca com Disciplina B (terça, 08:00–09:40)."),
])
def test_assistente_recusa_inteira_e_pede_correcao_uma_vez(
    cliente, escola, professor_a, professor_b, monkeypatch, fonte, motivo,
):
    disciplina_id = professor_a["disciplina"]["id"]
    item = horario(6) if fonte == "janela" else horario()
    if fonte == "ocupacao":
        db.salvar_ocupacoes(professor_a["usuario"]["id"], [{**horario(), "motivo": "Outra escola"}])
    if fonte == "disciplina":
        db.salvar_grade(professor_b["disciplina"]["id"], [horario()])
    chamadas = simular_proposta(monkeypatch, [{"disciplina_id": disciplina_id, "itens": [horario(4), item]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200
    assert resposta.json()["proposta"] == []
    assert resposta.json()["recusados"] == [{"disciplina_id": disciplina_id,
        "disciplina_nome": "Disciplina A", "motivo": motivo}]
    assert len(chamadas) == 2 and chamadas[1][2] == ["modelo-teste"]
    assert chamadas[1][1][:len(MENSAGENS)] == MENSAGENS
    assert chamadas[1][1][-1]["papel"] == "usuario"
    assert motivo in chamadas[1][1][-1]["texto"] and "corrij" in chamadas[1][1][-1]["texto"].lower()
    assert db.listar_grade(disciplina_id) == []
    simular_proposta(monkeypatch, [{"disciplina_id": disciplina_id, "itens": [horario(4)]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["proposta"][0]["itens"] == [horario(4)]
    assert resposta.json()["recusados"] == []


def test_assistente_devolve_segunda_resposta_corrigida(cliente, escola, professor_a, monkeypatch):
    disciplina_id = professor_a["disciplina"]["id"]
    chamadas = []

    def gerar(sistema, mensagens, modelos=None):
        chamadas.append((copy.deepcopy(mensagens), modelos))
        segunda = len(chamadas) == 2
        return {"resposta": "Corrigi." if segunda else "Primeira.", "proposta": [
            {"disciplina_id": disciplina_id, "itens": [horario(2 if segunda else 7)]},
        ]}, "modelo-teste"

    monkeypatch.setattr(gemini, "gerar", gerar)
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["resposta"] == "Corrigi."
    assert resposta.json()["proposta"][0]["itens"] == [horario()]
    assert resposta.json()["recusados"] == [] and len(chamadas) == 2
    assert chamadas[1][1] == ["modelo-teste"]
    assert db.listar_grade(disciplina_id) == []


@pytest.mark.parametrize("falha", [gemini.NaoConfigurado, gemini.LimiteDeUso, gemini.FalhaAssistente,
                                  {}, {"resposta": "Inválida.", "proposta": "inválida"}])
def test_assistente_falha_na_correcao_preserva_primeira_conferencia(
    cliente, escola, professor_a, professor_b, monkeypatch, falha,
):
    a = professor_a["disciplina"]["id"]
    b = professor_b["disciplina"]["id"]
    chamadas = []

    def gerar(sistema, mensagens, modelos=None):
        chamadas.append((copy.deepcopy(mensagens), modelos))
        if len(chamadas) == 2:
            if isinstance(falha, dict):
                return falha, "modelo-teste"
            raise falha()
        return {"resposta": "Primeira.", "proposta": [
            {"disciplina_id": a, "itens": [horario(2)]},
            {"disciplina_id": b, "itens": [horario(7)]},
        ]}, "modelo-teste"

    monkeypatch.setattr(gemini, "gerar", gerar)
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200
    assert resposta.json() == {"resposta": "Primeira.", "proposta": [
        {"disciplina_id": a, "disciplina_nome": "Disciplina A", "professor_nome": "Professor A", "itens": [horario(2)]},
    ], "recusados": [
        {"disciplina_id": b, "disciplina_nome": "Disciplina B",
         "motivo": "Horário fora da janela da escola (segunda a sexta, 08:00–17:10)."},
    ]}
    assert len(chamadas) == 2 and chamadas[1][1] == ["modelo-teste"]


@pytest.mark.parametrize("dados", [{}, {"resposta": "Olá", "proposta": "inválida"}])
def test_assistente_saida_malformada_da_502(cliente, escola, monkeypatch, dados):
    monkeypatch.setattr(gemini, "gerar", lambda *args, **kwargs: (dados, "modelo-teste"))
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 502
    assert resposta.json() == {"detail": "Não consegui falar com o assistente. Tente de novo."}
    simular_proposta(monkeypatch, [])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["proposta"] == []


def test_conferencia_pura_usa_aceitas_e_grade_atual_das_demais():
    disciplinas = [{"id": 1, "nome": "A", "professor_id": None},
                   {"id": 2, "nome": "B", "professor_id": None},
                   {"id": 3, "nome": "C", "professor_id": None}]
    grades = {1: [horario(1)], 2: [], 3: [horario(3)]}
    proposta = [{"disciplina_id": 1, "itens": [horario()]},
                {"disciplina_id": 2, "itens": [horario()]},
                {"disciplina_id": 3, "itens": [horario(1)]}]
    anterior = copy.deepcopy((proposta, disciplinas, grades))
    aceitas, recusadas = regras.conferir_proposta(proposta, disciplinas, grades, {})
    assert aceitas == [proposta[0], proposta[2]]
    assert recusadas == [{"disciplina_id": 2, "disciplina_nome": "B",
                         "motivo": "Choca com A (terça, 08:00–09:40)."}]
    assert (proposta, disciplinas, grades) == anterior


def test_conferencia_pura_recusada_mantem_grade_atual_na_comparacao():
    disciplinas = [{"id": 1, "nome": "A", "professor_id": None},
                   {"id": 2, "nome": "B", "professor_id": None}]
    grades = {1: [horario()], 2: []}
    proposta = [{"disciplina_id": 1, "itens": [horario(7)]},
                {"disciplina_id": 2, "itens": [horario()]}]
    aceitas, recusadas = regras.conferir_proposta(proposta, disciplinas, grades, {})
    assert aceitas == [] and recusadas == [
        {"disciplina_id": 1, "disciplina_nome": "A",
         "motivo": "Horário fora da janela da escola (segunda a sexta, 08:00–17:10)."},
        {"disciplina_id": 2, "disciplina_nome": "B", "motivo": "Choca com A (terça, 08:00–09:40)."},
    ]
    proposta[1]["itens"] = [horario(3)]
    aceitas, recusadas = regras.conferir_proposta(proposta, disciplinas, grades, {})
    assert aceitas == [proposta[1]] and len(recusadas) == 1


@pytest.mark.parametrize("item", [horario(6), horario(7), horario(0), horario(8),
    horario(inicio="08:10"), horario(fim="09:30"), horario(inicio="08:00", fim="11:40")])
def test_conferencia_pura_janela_exata(item):
    disciplinas = [{"id": 1, "nome": "A", "professor_id": None}]
    aceitas, recusadas = regras.conferir_proposta([{"disciplina_id": 1, "itens": [item]}], disciplinas, {1: []}, {})
    assert aceitas == [] and recusadas == [{"disciplina_id": 1, "disciplina_nome": "A",
        "motivo": "Horário fora da janela da escola (segunda a sexta, 08:00–17:10)."}]
    for inicio, fim in (("08:00", "09:40"), ("10:00", "11:40"), ("13:30", "15:10"), ("15:30", "17:10")):
        proposta = [{"disciplina_id": 1, "itens": [horario(5, inicio, fim)]}]
        assert regras.conferir_proposta(proposta, disciplinas, {1: []}, {}) == (proposta, [])



# ---------------------------------------------------------------------------
# Turma e sala no assistente
# ---------------------------------------------------------------------------

def na_sala(item, sala):
    return {**item, "sala_id": sala["id"]}


@pytest.fixture
def escola_com_salas(professor_a, professor_b):
    turma_1, turma_2 = db.inserir_turma("1º A"), db.inserir_turma("2º A")
    sala_1, sala_2 = db.inserir_sala("Sala 101"), db.inserir_sala("Sala 102")
    return {"t1": turma_1, "t2": turma_2, "s1": sala_1, "s2": sala_2,
            "a": professor_a["disciplina"]["id"], "b": professor_b["disciplina"]["id"]}


def test_assistente_contexto_inclui_turma_sala_e_listas_sem_dados_pessoais(
    cliente, escola, professor_a, professor_b, escola_com_salas, criar_aluno_logado, monkeypatch,
):
    e = escola_com_salas
    db.atualizar_disciplina(e["a"], turma_id=e["t1"]["id"], sala_id=e["s1"]["id"])
    aluno, _ = criar_aluno_logado(nome="Aluno reservado", email="reservado@escola.com")
    db.matricular(aluno["id"], e["a"])
    chamadas = simular_proposta(monkeypatch, [])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200
    sistema = chamadas[0][0]
    contexto = json.loads(sistema.split("Contexto: ", 1)[1])
    por_nome = {d["nome"]: d for d in contexto["disciplinas"]}
    assert (por_nome["Disciplina A"]["turma"], por_nome["Disciplina A"]["sala"]) == ("1º A", "Sala 101")
    assert (por_nome["Disciplina B"]["turma"], por_nome["Disciplina B"]["sala"]) == (None, None)
    assert contexto["turmas"] == ["1º A", "2º A"]
    assert contexto["salas"] == [{"id": e["s1"]["id"], "nome": "Sala 101"}, {"id": e["s2"]["id"], "nome": "Sala 102"}]
    assert "nunca coloque duas disciplinas da mesma turma, nem na mesma sala, no mesmo dia e bloco" in sistema
    assert "sala_id" in sistema
    for texto in ("Aluno reservado", "reservado@escola.com", professor_a["usuario"]["email"], professor_b["usuario"]["email"]):
        assert texto not in sistema


def test_assistente_recusa_choque_de_turma_e_de_sala_e_aceita_o_caso_livre(
    cliente, escola, professor_a, professor_b, escola_com_salas, monkeypatch,
):
    e = escola_com_salas
    outra = db.inserir_disciplina("Redes", 40, professor_b["usuario"]["id"], e["t1"]["id"], e["s1"]["id"])
    db.atualizar_disciplina(e["a"], turma_id=e["t1"]["id"], sala_id=e["s1"]["id"])
    db.salvar_grade(outra["id"], [horario()])
    # mesma turma e mesma sala, professores diferentes: vale a turma
    simular_proposta(monkeypatch, [{"disciplina_id": e["a"], "itens": [horario()]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["proposta"] == []
    assert resposta.json()["recusados"] == [{"disciplina_id": e["a"], "disciplina_nome": "Disciplina A",
        "motivo": "1º A já tem Redes neste horário (terça, 08:00–09:40)."}]
    # outra turma, mesma sala: vale a sala
    db.atualizar_disciplina(e["a"], turma_id=e["t2"]["id"])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.json()["recusados"][0]["motivo"] == (
        "Sala 101 já está com Redes · 1º A neste horário (terça, 08:00–09:40).")
    # sala do item diferente: nada em comum, mas o aviso geral (duas disciplinas no mesmo bloco) continua
    simular_proposta(monkeypatch, [{"disciplina_id": e["a"], "itens": [na_sala(horario(), e["s2"])]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.json()["recusados"][0]["motivo"] == "Choca com Redes (terça, 08:00–09:40)."
    # ancora positiva: outro bloco passa, com a sala do item na saida
    simular_proposta(monkeypatch, [{"disciplina_id": e["a"], "itens": [na_sala(horario(2, "10:00", "11:40"), e["s2"])]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.json()["recusados"] == [] and len(resposta.json()["proposta"]) == 1
    assert resposta.json()["proposta"][0]["itens"][0]["sala_id"] == e["s2"]["id"]


def test_assistente_prioridade_ocupacao_professor_turma_sala(cliente, escola, professor_a, escola_com_salas, monkeypatch):
    e = escola_com_salas
    outra = db.inserir_disciplina("Redes", 40, professor_a["usuario"]["id"], e["t1"]["id"], e["s1"]["id"])
    db.atualizar_disciplina(e["a"], turma_id=e["t1"]["id"], sala_id=e["s1"]["id"])
    db.salvar_grade(outra["id"], [horario()])
    simular_proposta(monkeypatch, [{"disciplina_id": e["a"], "itens": [horario()]}])

    def motivo():
        resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
        assert resposta.status_code == 200
        return resposta.json()["recusados"][0]["motivo"]

    # a ocupacao do professor vem antes de tudo
    db.salvar_ocupacoes(professor_a["usuario"]["id"], [{**horario(), "motivo": "Outra escola"}])
    assert motivo() == "Choca com um horário ocupado de Professor A (terça, 08:00–09:40: Outra escola)."
    db.salvar_ocupacoes(professor_a["usuario"]["id"], [])
    assert motivo() == "Professor A já dá Redes neste horário (terça, 08:00–09:40)."


def test_assistente_devolve_sala_resolvida_em_cada_item(cliente, escola, professor_a, escola_com_salas, monkeypatch):
    e = escola_com_salas
    db.atualizar_disciplina(e["a"], sala_id=e["s1"]["id"])
    simular_proposta(monkeypatch, [{"disciplina_id": e["a"], "itens": [
        horario(2), na_sala(horario(3), e["s2"]), {**horario(4), "sala_id": None},
    ]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["recusados"] == []
    itens = resposta.json()["proposta"][0]["itens"]
    # sem sala_id (ou nulo) vale a sala da disciplina; com sala_id, a escolhida
    assert [i["sala_id"] for i in itens] == [e["s1"]["id"], e["s2"]["id"], e["s1"]["id"]]
    # item sem a chave sala_id (resposta do Gemini sem o campo opcional)
    sem_chave = [{"dia_semana": 2, "hora_inicio": "08:00", "hora_fim": "09:40"}]
    simular_proposta(monkeypatch, [{"disciplina_id": e["a"], "itens": sem_chave}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.json()["proposta"][0]["itens"] == [{**sem_chave[0], "sala_id": e["s1"]["id"]}]
    # disciplina sem sala: continua nulo
    db.atualizar_disciplina(e["a"], sala_id=None)
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.json()["proposta"][0]["itens"][0]["sala_id"] is None


def test_assistente_recusa_sala_que_nao_existe(cliente, escola, professor_a, escola_com_salas, monkeypatch):
    e = escola_com_salas
    simular_proposta(monkeypatch, [{"disciplina_id": e["a"], "itens": [{**horario(), "sala_id": 999}]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["proposta"] == []
    assert resposta.json()["recusados"][0]["motivo"] == "Sala não encontrada."
    simular_proposta(monkeypatch, [{"disciplina_id": e["a"], "itens": [na_sala(horario(), e["s2"])]}])
    resposta = cliente.post("/ia/grade", json={"mensagens": MENSAGENS}, headers=escola)
    assert resposta.json()["recusados"] == [] and resposta.json()["proposta"][0]["itens"][0]["sala_id"] == e["s2"]["id"]


def test_conferencia_pura_com_turma_e_sala_e_aviso_geral_quando_nada_em_comum():
    disciplinas = [
        {"id": 1, "nome": "A", "professor_id": None, "turma_id": 5, "turma_nome": "1º A", "sala_id": 7, "sala_nome": "Sala 101"},
        {"id": 2, "nome": "B", "professor_id": None, "turma_id": 5, "turma_nome": "1º A", "sala_id": 8, "sala_nome": "Sala 102"},
        {"id": 3, "nome": "C", "professor_id": None, "turma_id": 6, "turma_nome": "2º A", "sala_id": 7, "sala_nome": "Sala 101"},
        {"id": 4, "nome": "D", "professor_id": None, "turma_id": 6, "turma_nome": "2º A", "sala_id": 9, "sala_nome": "Lab"},
    ]
    grades = {1: [horario()], 2: [], 3: [], 4: []}
    salas = {7: "Sala 101", 8: "Sala 102", 9: "Lab"}
    quando = "terça, 08:00–09:40"
    for proposto, motivo in (
        (2, f"1º A já tem A neste horário ({quando})."),
        (3, f"Sala 101 já está com A · 1º A neste horário ({quando})."),
        (4, f"Choca com A ({quando})."),
    ):
        aceitas, recusadas = regras.conferir_proposta(
            [{"disciplina_id": proposto, "itens": [horario()]}], disciplinas, grades, {}, salas)
        assert aceitas == [] and recusadas[0]["motivo"] == motivo
    # a sala do item decide a mensagem: C na sala 8 (livre) cai no aviso geral, e a 7 e a ocupada
    na_oito = [{"disciplina_id": 3, "itens": [{**horario(), "sala_id": 8}]}]
    aceitas, recusadas = regras.conferir_proposta(na_oito, disciplinas, grades, {}, salas)
    assert aceitas == [] and recusadas[0]["motivo"] == f"Choca com A ({quando})."
    livre = [{"disciplina_id": 3, "itens": [{**horario(2, "10:00", "11:40"), "sala_id": 8}]}]
    aceitas, recusadas = regras.conferir_proposta(livre, disciplinas, grades, {}, salas)
    assert recusadas == [] and aceitas[0]["itens"][0]["sala_id"] == 8
    # outro bloco: nao ha choque nenhum
    outro = [{"disciplina_id": 2, "itens": [horario(2, "10:00", "11:40")]}]
    assert regras.conferir_proposta(outro, disciplinas, grades, {}, salas)[1] == []


# Nestes testes, somente o transporte urllib é simulado; gerar é a função real.
@pytest.fixture
def gerar_real(monkeypatch):
    monkeypatch.setattr(gemini, "gerar", GERAR_REAL)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    return gemini.gerar


def resposta_gemini():
    return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [
        {"text": '{"resposta": "Olá",'}, {"thoughtSignature": "assinatura"},
        {"text": '"proposta": []}'},
    ]}}, {"content": {"parts": [{"text": "ignorar candidato extra"}]}}]}).encode())


def test_gemini_corpo_papeis_parts_modelo_e_chave_so_no_cabecalho(monkeypatch, gerar_real):
    chamadas = []
    monkeypatch.setenv("GEMINI_MODEL", " primeiro , segundo ")
    mensagens = [{"papel": "usuario", "texto": "Olá"}, {"papel": "ia", "texto": "Oi"}, *MENSAGENS]

    def abrir(requisicao, timeout):
        chamadas.append((requisicao, timeout))
        return resposta_gemini()

    monkeypatch.setattr(gemini.urllib.request, "urlopen", abrir)
    dados, modelo = gerar_real("Regras da escola", mensagens)
    assert dados == {"resposta": "Olá", "proposta": []} and modelo == "primeiro"
    assert len(chamadas) == 1
    requisicao, timeout = chamadas[0]
    assert requisicao.full_url == "https://generativelanguage.googleapis.com/v1beta/models/primeiro:generateContent"
    assert requisicao.method == "POST" and timeout == 20
    assert dict((k.lower(), v) for k, v in requisicao.header_items())["x-goog-api-key"] == "chave-de-teste"
    corpo = json.loads(requisicao.data)
    assert corpo["system_instruction"] == {"parts": [{"text": "Regras da escola"}]}
    assert corpo["contents"] == [{"role": "user", "parts": [{"text": "Olá"}]},
        {"role": "model", "parts": [{"text": "Oi"}]},
        {"role": "user", "parts": [{"text": "Organize a grade."}]}]
    config = corpo["generationConfig"]
    assert config["temperature"] == 0.2 and config["responseMimeType"] == "application/json"
    esquema = config["responseSchema"]
    assert esquema["required"] == ["resposta", "proposta"]
    assert esquema["properties"]["resposta"]["type"] == "STRING"
    proposta = esquema["properties"]["proposta"]
    assert proposta["type"] == "ARRAY" and proposta["items"]["required"] == ["disciplina_id", "itens"]
    assert proposta["items"]["properties"]["disciplina_id"]["type"] == "INTEGER"
    item = proposta["items"]["properties"]["itens"]["items"]
    assert item["required"] == ["dia_semana", "hora_inicio", "hora_fim"]
    assert item["properties"] == {"dia_semana": {"type": "INTEGER"},
        "hora_inicio": {"type": "STRING"}, "hora_fim": {"type": "STRING"}, "sala_id": {"type": "INTEGER"}}
    assert "chave-de-teste" not in requisicao.full_url and b"chave-de-teste" not in requisicao.data


@pytest.mark.parametrize("erro", [503, "timeout", "url_timeout"])
def test_gemini_tenta_segundo_so_em_sobrecarga_ou_tempo(monkeypatch, gerar_real, erro):
    chamadas = []

    def abrir(requisicao, timeout):
        chamadas.append(requisicao.full_url)
        if len(chamadas) == 1:
            if erro == 503:
                raise HTTPError(requisicao.full_url, 503, "chave-de-teste", {}, None)
            if erro == "url_timeout":
                raise URLError(TimeoutError("chave-de-teste"))
            raise TimeoutError("chave-de-teste")
        return resposta_gemini()

    monkeypatch.setattr(gemini.urllib.request, "urlopen", abrir)
    dados, modelo = gerar_real("Regras", MENSAGENS)
    assert dados == {"resposta": "Olá", "proposta": []} and modelo == "gemini-3.5-flash"
    assert chamadas == [
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash:generateContent",
    ]
    chamadas.clear()
    dados, modelo = gerar_real("Regras", MENSAGENS, modelos=["unico", "reserva"])
    assert dados["resposta"] == "Olá" and modelo == "reserva"
    assert len(chamadas) == 2 and "/models/unico:" in chamadas[0] and "/models/reserva:" in chamadas[1]


@pytest.mark.parametrize("erro, excecao, tentativas", [
    (429, gemini.LimiteDeUso, 1), (400, gemini.FalhaAssistente, 1),
    (500, gemini.FalhaAssistente, 1), (503, gemini.FalhaAssistente, 2),
    ("rede", gemini.FalhaAssistente, 1), ("timeout", gemini.FalhaAssistente, 2),
    ("incompleta", gemini.FalhaAssistente, 1),
])
def test_gemini_mapeia_erros_sem_expor_chave(monkeypatch, gerar_real, erro, excecao, tentativas):
    chamadas = []

    def abrir(requisicao, timeout):
        chamadas.append(requisicao.full_url)
        if erro == "rede":
            raise URLError("chave-de-teste")
        if erro == "timeout":
            raise TimeoutError("chave-de-teste")
        if erro == "incompleta":
            raise IncompleteRead(b"chave-de-teste")
        raise HTTPError(requisicao.full_url, erro, "chave-de-teste", {}, None)

    monkeypatch.setattr(gemini.urllib.request, "urlopen", abrir)
    with pytest.raises(excecao) as resultado:
        gerar_real("Regras", MENSAGENS)
    assert len(chamadas) == tentativas
    assert str(resultado.value) and "chave-de-teste" not in str(resultado.value)
    monkeypatch.setattr(gemini.urllib.request, "urlopen", lambda *args, **kwargs: resposta_gemini())
    assert gerar_real("Regras", MENSAGENS)[0] == {"resposta": "Olá", "proposta": []}


@pytest.mark.parametrize("corpo", [b"json errado", b'{}', b'{"candidates": []}',
    b'{"candidates": [{"content": {"parts": [{"text": "json errado"}]}}]}'])
def test_gemini_json_invalido_da_falha(monkeypatch, gerar_real, corpo):
    chamadas = []

    def abrir(requisicao, timeout):
        chamadas.append(requisicao.full_url)
        return io.BytesIO(corpo)

    monkeypatch.setattr(gemini.urllib.request, "urlopen", abrir)
    with pytest.raises(gemini.FalhaAssistente) as resultado:
        gerar_real("Regras", MENSAGENS)
    assert str(resultado.value) and "chave-de-teste" not in str(resultado.value)
    assert len(chamadas) == 1
    monkeypatch.setattr(gemini.urllib.request, "urlopen", lambda *args, **kwargs: resposta_gemini())
    assert gerar_real("Regras", MENSAGENS, modelos=["direto"])[1] == "direto"


def test_gemini_sem_chave_nao_chama_rede(monkeypatch, gerar_real):
    chamadas = []

    def abrir(*args, **kwargs):
        chamadas.append(True)
        return resposta_gemini()

    monkeypatch.setattr(gemini.urllib.request, "urlopen", abrir)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(gemini.NaoConfigurado):
        gerar_real("Regras", MENSAGENS)
    assert chamadas == []
    monkeypatch.setenv("GEMINI_API_KEY", "chave-de-teste")
    assert gerar_real("Regras", MENSAGENS)[0]["resposta"] == "Olá"
    assert chamadas == [True]
