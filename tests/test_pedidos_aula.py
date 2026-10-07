from datetime import date, timedelta

import pytest

import db
import regras


def proxima_segunda():
    # Uma segunda-feira dentro do semestre de teste (de hoje-30 a hoje+365), a pelo menos 14 dias.
    dia = date.today() + timedelta(days=14)
    return dia + timedelta(days=(0 - dia.weekday()) % 7)


SEGUNDA = proxima_segunda()
TERCA = SEGUNDA + timedelta(days=1)
SABADO = SEGUNDA + timedelta(days=5)


def quando(dia, ini, fim):
    nomes = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
    return f"{nomes[dia.weekday()]} {dia:%d/%m}, {ini}–{fim}"


def corpo(disciplina_id, dia=SEGUNDA, inicio="13:30", fim="15:10", **campos):
    return {
        "disciplina_id": disciplina_id, "data": dia.isoformat(), "hora_inicio": inicio, "hora_fim": fim,
        "motivo": "Reposição da aula do feriado.", **campos,
    }


def pedir(cliente, headers, disciplina_id, *args, **campos):
    return cliente.post("/pedidos", json=corpo(disciplina_id, *args, **campos), headers=headers)


def feriado(titulo, data, fim=None):
    db.salvar_evento({
        "tipo": "feriado", "titulo": titulo, "data": data, "fim": fim, "hora_inicio": None, "hora_fim": None,
        "todas_turmas": True, "turma_ids": [], "disciplina_id": None, "descricao": "",
    })


@pytest.fixture
def mundo(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    turma = db.inserir_turma("1º A")
    outra_turma = db.inserir_turma("2º A")
    sala = db.inserir_sala("Sala 101")
    outra_sala = db.inserir_sala("Sala 102")
    disciplina_a = professor_a["disciplina"]["id"]
    disciplina_b = professor_b["disciplina"]["id"]
    db.atualizar_disciplina(disciplina_a, turma_id=turma["id"], sala_id=sala["id"])
    db.atualizar_disciplina(disciplina_b, turma_id=outra_turma["id"], sala_id=outra_sala["id"])
    aluno, aluno_headers = criar_aluno_logado()
    db.matricular(aluno["id"], disciplina_a)
    return {
        "escola": escola, "a": professor_a["headers"], "b": professor_b["headers"], "aluno": aluno_headers,
        "da": disciplina_a, "db": disciplina_b, "turma": turma, "outra_turma": outra_turma,
        "sala": sala, "outra_sala": outra_sala, "aluno_id": aluno["id"],
        "prof_a": professor_a["usuario"], "prof_b": professor_b["usuario"],
    }


# ------------------------------------------------------------------ permissoes e formato

def test_criar_pedido_so_o_professor_da_disciplina(cliente, mundo):
    m = mundo
    for headers, codigo, detalhe in (
        ({}, 401, "Não autenticado"), (m["escola"], 403, "Sem permissão"), (m["aluno"], 403, "Sem permissão"),
        (m["b"], 403, "Sem permissão para esta disciplina"),
    ):
        resposta = pedir(cliente, headers, m["da"])
        assert resposta.status_code == codigo and resposta.json() == {"detail": detalhe}
    assert db.consultar("SELECT * FROM pedidos_aula") == []
    assert pedir(cliente, m["a"], m["da"]).status_code == 201
    assert pedir(cliente, m["a"], 999).status_code == 404


def test_pedido_criado_tem_o_formato_do_contrato(cliente, mundo):
    m = mundo
    resposta = pedir(cliente, m["a"], m["da"], motivo="  Reposição.  ")
    assert resposta.status_code == 201
    assert resposta.json() == {
        "id": 1, "professor_id": m["prof_a"]["id"], "professor_nome": "Professor A",
        "disciplina_id": m["da"], "disciplina_nome": "Disciplina A", "data": SEGUNDA.isoformat(),
        "hora_inicio": "13:30", "hora_fim": "15:10", "sala_id": m["sala"]["id"],
        "motivo": "Reposição.", "status": "pendente", "resposta": "", "sugestao": None, "aula_id": None,
    }
    assert db.consultar("SELECT * FROM aulas") == []  # só a aprovação cria a aula


def test_sala_do_pedido_e_a_informada_ou_a_da_disciplina(cliente, mundo):
    m = mundo
    padrao = pedir(cliente, m["a"], m["da"]).json()
    assert padrao["sala_id"] == m["sala"]["id"]
    escolhida = pedir(cliente, m["a"], m["da"], sala_id=m["outra_sala"]["id"]).json()
    assert escolhida["sala_id"] == m["outra_sala"]["id"]
    inexistente = pedir(cliente, m["a"], m["da"], sala_id=999)
    assert inexistente.status_code == 422 and inexistente.json() == {"detail": "sala_id não encontrada"}
    assert len(db.consultar("SELECT * FROM pedidos_aula")) == 2
    db.atualizar_disciplina(m["da"], sala_id=None)
    assert pedir(cliente, m["a"], m["da"]).json()["sala_id"] is None


@pytest.mark.parametrize("motivo", ["", "   "])
def test_motivo_vazio_da_422(cliente, mundo, motivo):
    resposta = pedir(cliente, mundo["a"], mundo["da"], motivo=motivo)
    assert resposta.status_code == 422 and resposta.json() == {"detail": "Explique o motivo da aula extra."}
    assert db.consultar("SELECT * FROM pedidos_aula") == []
    assert pedir(cliente, mundo["a"], mundo["da"], motivo="x" * 300).status_code == 201


@pytest.mark.parametrize("campos", [
    {"hora_inicio": "8:00"}, {"hora_fim": "25:00"}, {"data": "2026-13-45"}, {"motivo": "x" * 301},
])
def test_pedido_com_forma_invalida_da_422_do_schema(cliente, mundo, campos):
    resposta = pedir(cliente, mundo["a"], mundo["da"], **campos)
    assert resposta.status_code == 422
    assert db.consultar("SELECT * FROM pedidos_aula") == []
    assert pedir(cliente, mundo["a"], mundo["da"]).status_code == 201


# ------------------------------------------------------------------ conferencia de data (itens 1 a 5)

def test_pedido_fora_do_semestre_da_409(cliente, mundo, semestre):
    m = mundo
    semestre["inicio"] = SEGUNDA
    db.executar("UPDATE semestres SET inicio = %s WHERE id = %s", (SEGUNDA, semestre["id"]))
    intervalo = f"{semestre['inicio']:%d/%m} a {semestre['fim']:%d/%m}"
    for dia in (semestre["fim"] + timedelta(days=1), semestre["inicio"] - timedelta(days=1)):
        resposta = pedir(cliente, m["a"], m["da"], dia)
        assert resposta.status_code == 409 and resposta.json() == {"detail": f"Fora do semestre ({intervalo})."}
    assert db.consultar("SELECT * FROM pedidos_aula") == []
    assert pedir(cliente, m["a"], m["da"], SEGUNDA).status_code == 201


def test_pedido_em_feriado_da_409_com_o_titulo_e_vale_no_intervalo(cliente, mundo):
    m = mundo
    feriado("Recesso", SEGUNDA, SEGUNDA + timedelta(days=2))
    for dia in (SEGUNDA, TERCA, SEGUNDA + timedelta(days=2)):
        resposta = pedir(cliente, m["a"], m["da"], dia)
        assert resposta.status_code == 409 and resposta.json() == {"detail": "Dia sem aula: Recesso."}
    assert pedir(cliente, m["a"], m["da"], SEGUNDA + timedelta(days=3)).status_code == 201
    # a data vem antes do horario: feriado e fora da janela => vale o feriado
    resposta = pedir(cliente, m["a"], m["da"], SEGUNDA, "07:00", "08:00")
    assert resposta.json() == {"detail": "Dia sem aula: Recesso."}


def test_pedido_com_horario_ou_dia_invalido_da_409(cliente, mundo):
    m = mundo
    for dia, inicio, fim, mensagem in (
        (SEGUNDA, "15:10", "13:30", "O fim precisa ser depois do início."),
        (SEGUNDA, "13:30", "13:30", "O fim precisa ser depois do início."),
        (SEGUNDA, "07:50", "09:00", "Fora da janela da escola (08:00 às 17:10)."),
        (SEGUNDA, "16:30", "17:20", "Fora da janela da escola (08:00 às 17:10)."),
        (SABADO, "13:30", "15:10", "Escolha um dia de segunda a sexta."),
        (SABADO + timedelta(days=1), "13:30", "15:10", "Escolha um dia de segunda a sexta."),
        (SABADO, "07:00", "08:00", "Fora da janela da escola (08:00 às 17:10)."),
    ):
        resposta = pedir(cliente, m["a"], m["da"], dia, inicio, fim)
        assert resposta.status_code == 409 and resposta.json() == {"detail": mensagem}
    assert db.consultar("SELECT * FROM pedidos_aula") == []
    assert pedir(cliente, m["a"], m["da"], SEGUNDA, "08:00", "17:10").status_code == 201


def test_pedido_em_horario_ocupado_do_professor_da_409(cliente, mundo):
    m = mundo
    db.salvar_ocupacoes(m["prof_a"]["id"], [
        {"dia_semana": 1, "hora_inicio": "13:00", "hora_fim": "14:00", "motivo": "Outra escola"},
    ])
    resposta = pedir(cliente, m["a"], m["da"], SEGUNDA, "13:30", "15:10")
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Choca com um horário ocupado de Professor A (segunda, 13:00–14:00: Outra escola)."}
    assert pedir(cliente, m["a"], m["da"], SEGUNDA, "14:00", "15:00").status_code == 201  # encosta
    assert pedir(cliente, m["a"], m["da"], TERCA, "13:30", "15:10").status_code == 201  # outro dia da semana


def test_pedido_choca_com_aula_do_mesmo_professor_da_mesma_turma_e_da_mesma_sala(cliente, mundo):
    m = mundo
    # aula do professor B, em turma e sala diferentes das da disciplina A
    db.inserir_aula(m["db"], SEGUNDA, "13:30", "15:10")
    resposta = pedir(cliente, m["a"], m["da"], SEGUNDA, "13:30", "15:10")
    assert resposta.status_code == 201  # sem professor, turma ou sala em comum: nao ha choque
    # mesmo professor: outra disciplina do professor A, no mesmo dia
    outra_do_a = db.inserir_disciplina("Redes", 30, m["prof_a"]["id"])
    db.inserir_aula(outra_do_a["id"], TERCA, "08:00", "09:40")
    resposta = pedir(cliente, m["a"], m["da"], TERCA, "09:00", "10:00")
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": f"Professor A já dá Redes neste horário ({quando(TERCA, '08:00', '09:40')})."}
    assert pedir(cliente, m["a"], m["da"], TERCA, "09:40", "10:00").status_code == 201  # encosta
    # mesma turma: disciplina de outro professor, na mesma turma
    mesma_turma = db.inserir_disciplina("Banco de Dados", 30, m["prof_b"]["id"], m["turma"]["id"])
    quarta = SEGUNDA + timedelta(days=2)
    db.inserir_aula(mesma_turma["id"], quarta, "10:00", "11:40")
    resposta = pedir(cliente, m["a"], m["da"], quarta, "11:00", "12:00")
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": f"1º A já tem Banco de Dados neste horário ({quando(quarta, '10:00', '11:40')})."}
    assert pedir(cliente, m["a"], m["da"], quarta, "11:40", "12:00").status_code == 201
    # mesma sala (sem turma na outra): vale a sala, citando "sem turma"
    mesma_sala = db.inserir_disciplina("Algoritmos", 30, m["prof_b"]["id"], None, m["sala"]["id"])
    quinta = SEGUNDA + timedelta(days=3)
    db.inserir_aula(mesma_sala["id"], quinta, "15:30", "17:10")
    resposta = pedir(cliente, m["a"], m["da"], quinta, "15:30", "16:00")
    assert resposta.status_code == 409
    assert resposta.json() == {
        "detail": f"Sala 101 já está com Algoritmos · sem turma neste horário ({quando(quinta, '15:30', '17:10')})."}
    # a sala do proprio pedido vale mais que a da disciplina
    assert pedir(cliente, m["a"], m["da"], quinta, "15:30", "16:00", sala_id=m["outra_sala"]["id"]).status_code == 201


def test_aula_cancelada_ou_sem_horario_nao_conta_como_choque(cliente, mundo):
    m = mundo
    cancelada = db.inserir_aula(m["db"], SEGUNDA, "13:30", "15:10")
    db.atualizar_disciplina(m["db"], turma_id=m["turma"]["id"])  # mesma turma da A: choca quando ativa
    resposta = pedir(cliente, m["a"], m["da"], SEGUNDA, "13:30", "15:10")
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": f"1º A já tem Disciplina B neste horário ({quando(SEGUNDA, '13:30', '15:10')})."}
    db.executar("UPDATE aulas SET status = 'cancelada' WHERE id = %s", (cancelada["id"],))
    assert pedir(cliente, m["a"], m["da"], SEGUNDA, "13:30", "15:10").status_code == 201
    db.executar("UPDATE aulas SET status = 'agendada', hora_inicio = NULL, hora_fim = NULL WHERE id = %s", (cancelada["id"],))
    assert pedir(cliente, m["a"], m["da"], SEGUNDA, "13:30", "15:10").status_code == 201


def test_sala_da_aula_de_grade_vem_do_item_da_grade(cliente, escola, mundo):
    m = mundo
    # a disciplina B (sem sala propria) da aula na Sala 101 por causa do item da grade
    db.atualizar_disciplina(m["db"], sala_id=None)
    resposta = cliente.put(f"/disciplinas/{m['db']}/grade", json={"itens": [
        {"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:40", "sala_id": m["sala"]["id"]},
    ]}, headers=escola)
    assert resposta.status_code == 200
    assert db.buscar_aula_do_dia(m["db"], SEGUNDA)["origem"] == "grade"
    resposta = pedir(cliente, m["a"], m["da"], SEGUNDA, "09:00", "10:00")
    assert resposta.status_code == 409
    assert resposta.json() == {
        "detail": f"Sala 101 já está com Disciplina B · 2º A neste horário ({quando(SEGUNDA, '08:00', '09:40')})."}
    assert pedir(cliente, m["a"], m["da"], SEGUNDA, "09:00", "10:00", sala_id=m["outra_sala"]["id"]).status_code == 201


def test_pedido_na_data_em_que_a_disciplina_ja_tem_aula_da_409(cliente, mundo):
    m = mundo
    db.inserir_aula(m["da"], SEGUNDA, "08:00", "09:40")
    resposta = pedir(cliente, m["a"], m["da"], SEGUNDA, "13:30", "15:10")
    assert resposta.status_code == 409 and resposta.json() == {"detail": "Já existe aula nessa data"}
    assert pedir(cliente, m["a"], m["da"], TERCA, "13:30", "15:10").status_code == 201


# ------------------------------------------------------------------ aprovar

def test_aprovar_cria_aula_extra_e_a_chamada_funciona_nela(cliente, mundo):
    m = mundo
    pedido = pedir(cliente, m["a"], m["da"]).json()
    caminho = f"/pedidos/{pedido['id']}/aprovar"
    for headers, codigo, detalhe in (
        ({}, 401, "Não autenticado"), (m["a"], 403, "Sem permissão"), (m["aluno"], 403, "Sem permissão"),
    ):
        resposta = cliente.post(caminho, headers=headers)
        assert resposta.status_code == codigo and resposta.json() == {"detail": detalhe}
    assert db.consultar("SELECT * FROM aulas") == []
    resposta = cliente.post(caminho, headers=m["escola"])
    assert resposta.status_code == 200
    aprovado = resposta.json()
    aula = db.buscar_aula_do_dia(m["da"], SEGUNDA)
    assert aula["origem"] == "extra" and aula["status"] == "agendada"
    assert (aula["hora_inicio"].strftime("%H:%M"), aula["hora_fim"].strftime("%H:%M")) == ("13:30", "15:10")
    assert aprovado == {**pedido, "status": "aprovada", "aula_id": aula["id"]}
    assert cliente.get("/pedidos", headers=m["escola"]).json() == [aprovado]
    # a chamada ja funciona nesta aula
    chamada = cliente.put(f"/disciplinas/{m['da']}/chamada", headers=m["a"], json={
        "data": SEGUNDA.isoformat(), "presencas": [{"aluno_id": m["aluno_id"], "presente": True}],
    })
    assert chamada.status_code == 204
    assert db.presencas_do_dia(m["da"], SEGUNDA) == [{"aluno_id": m["aluno_id"], "presente": True}]
    agenda = cliente.get("/agenda", params={"data": SEGUNDA.isoformat()}, headers=m["a"]).json()
    assert len(agenda) == 1 and agenda[0]["aula_id"] == aula["id"] and agenda[0]["origem"] == "extra"
    assert agenda[0]["chamada_feita"] is True and agenda[0]["hora_inicio"] == "13:30"


def test_aprovar_pedido_ja_respondido_ou_inexistente(cliente, mundo):
    m = mundo
    pedido = pedir(cliente, m["a"], m["da"]).json()
    caminho = f"/pedidos/{pedido['id']}/aprovar"
    assert cliente.post("/pedidos/999/aprovar", headers=m["escola"]).json() == {"detail": "Pedido não encontrado"}
    assert cliente.post(caminho, headers=m["escola"]).status_code == 200
    segunda_vez = cliente.post(caminho, headers=m["escola"])
    assert segunda_vez.status_code == 409 and segunda_vez.json() == {"detail": "Este pedido já foi respondido."}
    assert len(db.consultar("SELECT * FROM aulas")) == 1
    recusado = pedir(cliente, m["a"], m["da"], TERCA).json()
    assert cliente.post(f"/pedidos/{recusado['id']}/recusar", json={"motivo": "Sem sala."}, headers=m["escola"]).status_code == 200
    resposta = cliente.post(f"/pedidos/{recusado['id']}/aprovar", headers=m["escola"])
    assert resposta.status_code == 409 and resposta.json() == {"detail": "Este pedido já foi respondido."}


def test_aprovar_refaz_a_conferencia_e_com_choque_nada_muda(cliente, mundo):
    m = mundo
    pedido = pedir(cliente, m["a"], m["da"]).json()
    # depois do pedido, aparece uma aula da mesma turma no mesmo horario
    db.atualizar_disciplina(m["db"], turma_id=m["turma"]["id"])
    db.inserir_aula(m["db"], SEGUNDA, "13:30", "15:10")
    resposta = cliente.post(f"/pedidos/{pedido['id']}/aprovar", headers=m["escola"])
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": f"1º A já tem Disciplina B neste horário ({quando(SEGUNDA, '13:30', '15:10')})."}
    assert db.buscar_pedido(pedido["id"])["status"] == "pendente"
    assert db.buscar_aula_do_dia(m["da"], SEGUNDA) is None
    db.executar("DELETE FROM aulas WHERE disciplina_id = %s", (m["db"],))
    assert cliente.post(f"/pedidos/{pedido['id']}/aprovar", headers=m["escola"]).status_code == 200


def test_pedido_aprovado_ocupa_o_horario_para_os_proximos(cliente, mundo):
    m = mundo
    primeiro = pedir(cliente, m["a"], m["da"]).json()
    db.atualizar_disciplina(m["db"], turma_id=m["turma"]["id"])
    segundo = pedir(cliente, m["b"], m["db"], SEGUNDA, "14:00", "15:00")
    assert segundo.status_code == 201  # o primeiro ainda e so um pedido
    assert cliente.post(f"/pedidos/{primeiro['id']}/aprovar", headers=m["escola"]).status_code == 200
    recusa = pedir(cliente, m["b"], m["db"], SEGUNDA, "14:00", "15:00")
    assert recusa.status_code == 409
    assert recusa.json() == {
        "detail": f"1º A já tem Disciplina A neste horário ({quando(SEGUNDA, '13:30', '15:10')})."}
    resposta = cliente.post(f"/pedidos/{segundo.json()['id']}/aprovar", headers=m["escola"])
    assert resposta.status_code == 409 and "1º A já tem Disciplina A" in resposta.json()["detail"]


# ------------------------------------------------------------------ recusar

def test_recusar_grava_o_motivo_e_so_a_escola_recusa(cliente, mundo):
    m = mundo
    pedido = pedir(cliente, m["a"], m["da"]).json()
    caminho = f"/pedidos/{pedido['id']}/recusar"
    for headers, codigo, detalhe in (
        ({}, 401, "Não autenticado"), (m["a"], 403, "Sem permissão"), (m["aluno"], 403, "Sem permissão"),
    ):
        resposta = cliente.post(caminho, json={"motivo": "Sem sala."}, headers=headers)
        assert resposta.status_code == codigo and resposta.json() == {"detail": detalhe}
    for motivo in ("", "   "):
        vazio = cliente.post(caminho, json={"motivo": motivo}, headers=m["escola"])
        assert vazio.status_code == 422
        assert vazio.json() == {"detail": "Escreva o motivo da recusa. O professor vai ver."}
    assert db.buscar_pedido(pedido["id"])["status"] == "pendente"
    resposta = cliente.post(caminho, json={"motivo": "  Sem sala.  "}, headers=m["escola"])
    assert resposta.status_code == 200
    assert resposta.json() == {**pedido, "status": "recusada", "resposta": "Sem sala."}
    assert db.consultar("SELECT * FROM aulas") == []
    outra_vez = cliente.post(caminho, json={"motivo": "De novo."}, headers=m["escola"])
    assert outra_vez.status_code == 409 and outra_vez.json() == {"detail": "Este pedido já foi respondido."}
    assert cliente.post("/pedidos/999/recusar", json={"motivo": "x"}, headers=m["escola"]).status_code == 404
    assert cliente.get("/pedidos", headers=m["a"]).json()[0]["resposta"] == "Sem sala."


# ------------------------------------------------------------------ sugerir, aceitar e recusar sugestao

def sugerir(cliente, headers, pedido_id, dia=TERCA, inicio="08:00", fim="09:40", sala_id=None):
    return cliente.post(f"/pedidos/{pedido_id}/sugerir", headers=headers, json={
        "data": dia.isoformat(), "hora_inicio": inicio, "hora_fim": fim, "sala_id": sala_id,
    })


def test_sugerir_grava_a_sugestao_e_confere_o_horario(cliente, mundo):
    m = mundo
    pedido = pedir(cliente, m["a"], m["da"]).json()
    for headers, codigo, detalhe in (
        ({}, 401, "Não autenticado"), (m["a"], 403, "Sem permissão"), (m["aluno"], 403, "Sem permissão"),
    ):
        resposta = sugerir(cliente, headers, pedido["id"])
        assert resposta.status_code == codigo and resposta.json() == {"detail": detalhe}
    # horario da sugestao com choque: 409 com prefixo e nada muda
    db.salvar_ocupacoes(m["prof_a"]["id"], [
        {"dia_semana": 2, "hora_inicio": "08:00", "hora_fim": "09:00", "motivo": "Outra escola"},
    ])
    choque = sugerir(cliente, m["escola"], pedido["id"])
    assert choque.status_code == 409
    assert choque.json() == {"detail": "Esse horário também tem choque. "
                                       "Choca com um horário ocupado de Professor A (terça, 08:00–09:00: Outra escola)."}
    assert db.buscar_pedido(pedido["id"])["status"] == "pendente"
    resposta = sugerir(cliente, m["escola"], pedido["id"], TERCA, "09:00", "10:40", m["outra_sala"]["id"])
    assert resposta.status_code == 200
    assert resposta.json() == {
        **pedido, "status": "sugestao",
        "sugestao": {"data": TERCA.isoformat(), "hora_inicio": "09:00", "hora_fim": "10:40", "sala_id": m["outra_sala"]["id"]},
    }
    # o pedido original continua igual
    assert resposta.json()["data"] == SEGUNDA.isoformat() and resposta.json()["sala_id"] == m["sala"]["id"]
    segunda_vez = sugerir(cliente, m["escola"], pedido["id"], TERCA, "11:00", "12:00")
    assert segunda_vez.status_code == 409 and segunda_vez.json() == {"detail": "Este pedido já foi respondido."}
    assert sugerir(cliente, m["escola"], 999).status_code == 404


def test_sugerir_com_sala_inexistente_da_422(cliente, mundo):
    pedido = pedir(cliente, mundo["a"], mundo["da"]).json()
    resposta = sugerir(cliente, mundo["escola"], pedido["id"], sala_id=999)
    assert resposta.status_code == 422 and resposta.json() == {"detail": "sala_id não encontrada"}
    assert sugerir(cliente, mundo["escola"], pedido["id"]).status_code == 200


def test_aceitar_sugestao_troca_o_pedido_cria_a_aula_e_aprova(cliente, mundo):
    m = mundo
    pedido = pedir(cliente, m["a"], m["da"]).json()
    caminho = f"/pedidos/{pedido['id']}/aceitar-sugestao"
    # sem sugestao ainda: 409
    antes = cliente.post(caminho, headers=m["a"])
    assert antes.status_code == 409 and antes.json() == {"detail": "Este pedido não tem sugestão da escola."}
    sugerir(cliente, m["escola"], pedido["id"], TERCA, "09:00", "10:40", m["outra_sala"]["id"])
    for headers, codigo, detalhe in (
        ({}, 401, "Não autenticado"), (m["escola"], 403, "Sem permissão"), (m["aluno"], 403, "Sem permissão"),
        (m["b"], 403, "Sem permissão"),
    ):
        resposta = cliente.post(caminho, headers=headers)
        assert resposta.status_code == codigo and resposta.json() == {"detail": detalhe}
    assert db.consultar("SELECT * FROM aulas") == []
    resposta = cliente.post(caminho, headers=m["a"])
    assert resposta.status_code == 200
    aula = db.buscar_aula_do_dia(m["da"], TERCA)
    assert aula["origem"] == "extra" and aula["hora_inicio"].strftime("%H:%M") == "09:00"
    assert resposta.json() == {
        **pedido, "status": "aprovada", "data": TERCA.isoformat(), "hora_inicio": "09:00", "hora_fim": "10:40",
        "sala_id": m["outra_sala"]["id"], "sugestao": None, "aula_id": aula["id"],
    }
    assert db.buscar_aula_do_dia(m["da"], SEGUNDA) is None
    de_novo = cliente.post(caminho, headers=m["a"])
    assert de_novo.status_code == 409 and de_novo.json() == {"detail": "Este pedido não tem sugestão da escola."}
    assert cliente.post("/pedidos/999/aceitar-sugestao", headers=m["a"]).status_code == 404


def test_aceitar_sugestao_que_deixou_de_estar_livre_da_409_e_nada_muda(cliente, mundo):
    m = mundo
    pedido = pedir(cliente, m["a"], m["da"]).json()
    sugerir(cliente, m["escola"], pedido["id"], TERCA, "09:00", "10:40")
    db.atualizar_disciplina(m["db"], turma_id=m["turma"]["id"])
    db.inserir_aula(m["db"], TERCA, "10:00", "11:00")
    sugestao = db.buscar_pedido(pedido["id"])["sugestao"]
    resposta = cliente.post(f"/pedidos/{pedido['id']}/aceitar-sugestao", headers=m["a"])
    assert resposta.status_code == 409
    assert resposta.json() == {
        "detail": f"A sugestão deixou de estar livre: 1º A já tem Disciplina B neste horário ({quando(TERCA, '10:00', '11:00')})."}
    atual = db.buscar_pedido(pedido["id"])
    assert atual["status"] == "sugestao" and atual["sugestao"] == sugestao
    assert db.buscar_aula_do_dia(m["da"], TERCA) is None
    db.executar("DELETE FROM aulas WHERE disciplina_id = %s", (m["db"],))
    assert cliente.post(f"/pedidos/{pedido['id']}/aceitar-sugestao", headers=m["a"]).status_code == 200


def test_recusar_sugestao_limpa_a_sugestao_e_grava_a_resposta(cliente, mundo):
    m = mundo
    pedido = pedir(cliente, m["a"], m["da"]).json()
    caminho = f"/pedidos/{pedido['id']}/recusar-sugestao"
    antes = cliente.post(caminho, headers=m["a"])
    assert antes.status_code == 409 and antes.json() == {"detail": "Este pedido não tem sugestão da escola."}
    sugerir(cliente, m["escola"], pedido["id"])
    for headers, codigo, detalhe in (
        ({}, 401, "Não autenticado"), (m["escola"], 403, "Sem permissão"), (m["aluno"], 403, "Sem permissão"),
        (m["b"], 403, "Sem permissão"),
    ):
        resposta = cliente.post(caminho, headers=headers)
        assert resposta.status_code == codigo and resposta.json() == {"detail": detalhe}
    assert db.buscar_pedido(pedido["id"])["status"] == "sugestao"
    resposta = cliente.post(caminho, headers=m["a"])
    assert resposta.status_code == 200
    assert resposta.json() == {**pedido, "status": "recusada", "resposta": "Você recusou a sugestão da escola.",
                               "sugestao": None}
    assert db.consultar("SELECT sug_data, sug_hora_inicio, sug_hora_fim, sug_sala_id FROM pedidos_aula") == [
        {"sug_data": None, "sug_hora_inicio": None, "sug_hora_fim": None, "sug_sala_id": None}]
    assert db.consultar("SELECT * FROM aulas") == []
    assert cliente.post("/pedidos/999/recusar-sugestao", headers=m["a"]).status_code == 404


# ------------------------------------------------------------------ listagem

def test_listagem_de_pedidos_por_perfil(cliente, mundo, criar_aluno_logado):
    m = mundo
    pendente = pedir(cliente, m["a"], m["da"], SEGUNDA).json()
    aprovado = pedir(cliente, m["a"], m["da"], TERCA).json()
    cliente.post(f"/pedidos/{aprovado['id']}/aprovar", headers=m["escola"])
    recusado = pedir(cliente, m["a"], m["da"], TERCA + timedelta(days=1)).json()
    cliente.post(f"/pedidos/{recusado['id']}/recusar", json={"motivo": "Sem sala."}, headers=m["escola"])
    do_b = pedir(cliente, m["b"], m["db"], SEGUNDA, "08:00", "09:40").json()
    cliente.post(f"/pedidos/{do_b['id']}/aprovar", headers=m["escola"])
    assert cliente.get("/pedidos").status_code == 401

    def ids(headers):
        resposta = cliente.get("/pedidos", headers=headers)
        assert resposta.status_code == 200
        return [p["id"] for p in resposta.json()]

    # escola: todos, os mais recentes primeiro
    assert ids(m["escola"]) == [do_b["id"], recusado["id"], aprovado["id"], pendente["id"]]
    # professor: só os seus
    assert ids(m["a"]) == [recusado["id"], aprovado["id"], pendente["id"]]
    assert ids(m["b"]) == [do_b["id"]]
    # aluno: só os aprovados das disciplinas dele, sem motivo nem resposta
    como_aluno = cliente.get("/pedidos", headers=m["aluno"]).json()
    assert [p["id"] for p in como_aluno] == [aprovado["id"]]
    assert como_aluno[0]["motivo"] == "" and como_aluno[0]["resposta"] == "" and como_aluno[0]["status"] == "aprovada"
    assert como_aluno[0]["aula_id"] is not None
    # a escola e o professor continuam vendo o motivo
    assert cliente.get("/pedidos", headers=m["a"]).json()[1]["motivo"] == "Reposição da aula do feriado."
    # aluno de outra disciplina nao ve nada; aluno sem login de matricula tambem nao
    outro, outro_headers = criar_aluno_logado(nome="Bia", matricula="2", email="bia@escola.com")
    assert ids(outro_headers) == []
    db.matricular(outro["id"], m["db"])
    assert ids(outro_headers) == [do_b["id"]]


# ------------------------------------------------------------------ PATCH /aulas/{id}: conferencia de data

def test_remarcar_aula_com_choque_da_409_sem_gravar_e_livre_da_200(cliente, mundo):
    m = mundo
    db.atualizar_disciplina(m["db"], turma_id=m["turma"]["id"])
    db.inserir_aula(m["db"], TERCA, "08:00", "09:40")
    aula = db.inserir_aula(m["da"], SEGUNDA, "08:00", "09:40")
    caminho = f"/aulas/{aula['id']}"
    resposta = cliente.patch(caminho, json={"data": TERCA.isoformat()}, headers=m["a"])
    assert resposta.status_code == 409 and resposta.json() == {
        "detail": f"1º A já tem Disciplina B neste horário ({quando(TERCA, '08:00', '09:40')})."}
    assert db.buscar_aula(aula["id"])["data"] == SEGUNDA
    resposta = cliente.patch(caminho, json={"data": TERCA.isoformat(), "hora_inicio": "09:40", "hora_fim": "10:40"}, headers=m["a"])
    assert resposta.status_code == 200
    assert resposta.json()["data"] == TERCA.isoformat() and resposta.json()["remarcada_de"] == SEGUNDA.isoformat()
    assert resposta.json()["hora_inicio"] == "09:40"


def test_remarcar_aula_confere_semestre_feriado_janela_e_ocupacao(cliente, mundo, semestre):
    m = mundo
    aula = db.inserir_aula(m["da"], SEGUNDA, "08:00", "09:40")
    caminho = f"/aulas/{aula['id']}"
    fora = semestre["fim"] + timedelta(days=1)
    intervalo = f"{semestre['inicio']:%d/%m} a {semestre['fim']:%d/%m}"
    casos = [
        ({"data": fora.isoformat()}, f"Fora do semestre ({intervalo})."),
        ({"hora_inicio": "08:00", "hora_fim": "17:20"}, "Fora da janela da escola (08:00 às 17:10)."),
        ({"hora_inicio": "09:40", "hora_fim": "09:00"}, "O fim precisa ser depois do início."),
        ({"data": SABADO.isoformat()}, "Escolha um dia de segunda a sexta."),
    ]
    for dados, mensagem in casos:
        resposta = cliente.patch(caminho, json=dados, headers=m["a"])
        assert resposta.status_code == 409 and resposta.json() == {"detail": mensagem}
    feriado("Recesso", TERCA)
    resposta = cliente.patch(caminho, json={"data": TERCA.isoformat()}, headers=m["a"])
    assert resposta.status_code == 409 and resposta.json() == {"detail": "Dia sem aula: Recesso."}
    db.salvar_ocupacoes(m["prof_a"]["id"], [
        {"dia_semana": 3, "hora_inicio": "08:00", "hora_fim": "09:00", "motivo": "Reunião"},
    ])
    quarta = SEGUNDA + timedelta(days=2)
    resposta = cliente.patch(caminho, json={"data": quarta.isoformat()}, headers=m["a"])
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Choca com um horário ocupado de Professor A (quarta, 08:00–09:00: Reunião)."}
    assert db.buscar_aula(aula["id"])["data"] == SEGUNDA and db.buscar_aula(aula["id"])["hora_fim"].strftime("%H:%M") == "09:40"
    # ancora positiva: quinta, sem feriado nem ocupacao
    quinta = SEGUNDA + timedelta(days=3)
    assert cliente.patch(caminho, json={"data": quinta.isoformat()}, headers=m["a"]).status_code == 200


def test_remarcar_ignora_a_propria_aula_e_nao_confere_sem_mudanca_de_data_ou_horario(cliente, mundo):
    m = mundo
    aula = db.inserir_aula(m["da"], SEGUNDA, "08:00", "09:40")
    caminho = f"/aulas/{aula['id']}"
    # muda so o horario dentro do proprio horario: a propria aula nao conta como choque
    resposta = cliente.patch(caminho, json={"hora_inicio": "08:30", "hora_fim": "09:30"}, headers=m["a"])
    assert resposta.status_code == 200 and resposta.json()["hora_inicio"] == "08:30"
    # extra sem mudanca de data nem horario: status passa mesmo com choque na base (feriado depois da aula)
    feriado("Recesso", SEGUNDA)
    cancelada = cliente.patch(caminho, json={"status": "cancelada"}, headers=m["a"])
    assert cancelada.status_code == 200 and cancelada.json()["status"] == "cancelada"
    igual = cliente.patch(caminho, json={"data": SEGUNDA.isoformat(), "hora_inicio": "08:30", "hora_fim": "09:30"}, headers=m["a"])
    assert igual.status_code == 200
    # mudando de fato, a conferencia roda
    mudou = cliente.patch(caminho, json={"hora_inicio": "08:00", "hora_fim": "09:30"}, headers=m["a"])
    assert mudou.status_code == 409 and mudou.json() == {"detail": "Dia sem aula: Recesso."}


def test_remarcar_aula_sem_horario_so_confere_a_data(cliente, mundo):
    m = mundo
    db.atualizar_disciplina(m["db"], turma_id=m["turma"]["id"])
    db.inserir_aula(m["db"], TERCA, "08:00", "09:40")
    aula = db.inserir_aula(m["da"], SEGUNDA)  # sem horario
    caminho = f"/aulas/{aula['id']}"
    feriado("Recesso", TERCA)
    resposta = cliente.patch(caminho, json={"data": TERCA.isoformat()}, headers=m["a"])
    assert resposta.status_code == 409 and resposta.json() == {"detail": "Dia sem aula: Recesso."}
    quarta = SEGUNDA + timedelta(days=2)
    assert cliente.patch(caminho, json={"data": quarta.isoformat()}, headers=m["a"]).status_code == 200


# ------------------------------------------------------------------ regra pura

def test_regra_pura_ordem_da_conferencia_de_data():
    semestre = {"inicio": date(2026, 8, 3), "fim": date(2026, 12, 11)}
    disciplina = {"id": 1, "professor_id": 7, "turma_id": 3}
    professor = {"id": 7, "nome": "Marta", "email": "marta@escola.com"}
    feriados = [{"titulo": "Finados", "data": date(2026, 11, 2), "fim": None}]
    outra = {"id": 50, "disciplina_id": 2, "status": "agendada", "hora_inicio": "13:30", "hora_fim": "15:10",
             "disciplina_nome": "Redes", "professor_id": 7, "turma_id": 3, "turma_nome": "1º A",
             "sala_id": 9, "sala_nome": "Sala 101"}

    def conferir(dia, inicio="13:30", fim="15:10", aulas=(outra,), **extra):
        return regras.conferir_data_extra(
            dia, inicio, fim, disciplina, 9, professor, semestre, feriados, [], list(aulas), **extra)

    assert conferir(date(2026, 12, 14)) == "Fora do semestre (03/08 a 11/12)."
    assert conferir(date(2026, 11, 2), "07:00", "08:00") == "Dia sem aula: Finados."
    assert conferir(date(2026, 11, 3)) == "Marta já dá Redes neste horário (terça 03/11, 13:30–15:10)."
    assert conferir(date(2026, 11, 3), aulas=[{**outra, "professor_id": 8}]) == (
        "1º A já tem Redes neste horário (terça 03/11, 13:30–15:10).")
    assert conferir(date(2026, 11, 3), aulas=[{**outra, "professor_id": 8, "turma_id": 4}]) == (
        "Sala 101 já está com Redes · 1º A neste horário (terça 03/11, 13:30–15:10).")
    assert conferir(date(2026, 11, 3), aulas=[{**outra, "professor_id": 8, "turma_id": 4, "sala_id": 10}]) is None
    assert conferir(date(2026, 11, 3), "15:10", "16:00") is None  # encostar
    assert conferir(date(2026, 11, 3), aulas=[outra], ignorar_aula_id=50) is None
    assert conferir(date(2026, 11, 3), None, None, aulas=[outra]) is None
    assert conferir(date(2026, 11, 3), aulas=[{**outra, "disciplina_id": 1, "professor_id": 8, "turma_id": 4,
                                                "sala_id": 10}]) == "Já existe aula nessa data"
