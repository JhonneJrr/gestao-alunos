"""
Furos de logica ja MAPEADOS (docs/mapa-furos-logica-escolar.md) viram testes que FALHAM DE PROPOSITO.

Cada teste descreve o comportamento CORRETO esperado e roda o cenario real pela API.
Hoje a ultima assercao de cada um falha, por isso a marca xfail(strict=True):
  - enquanto o furo existir, o teste aparece como "xfailed" e a suite fica verde;
  - quando alguem consertar o furo, o teste vira XPASS e, como e "strict", FALHA de proposito,
    avisando que e hora de tirar a marca xfail daquele teste.

Regra de cada teste: primeiro vem a ancora positiva (a parte do cenario que ja funciona hoje,
afirmada ANTES), depois a asserção que falha. Assim a falha e do furo, nao de teste mal montado.
O id do furo (6.1, M1, ...) e o do mapa.
"""

from datetime import date, timedelta

import pytest

import db


# ------------------------------------------------------------------ datas e helpers

def proxima_segunda():
    # Uma segunda-feira dentro do semestre de teste (de hoje-30 a hoje+365), a pelo menos 14 dias.
    dia = date.today() + timedelta(days=14)
    return dia + timedelta(days=(0 - dia.weekday()) % 7)


SEGUNDA = proxima_segunda()
TERCA = SEGUNDA + timedelta(days=1)
QUARTA = SEGUNDA + timedelta(days=2)
SABADO = SEGUNDA + timedelta(days=5)
DOMINGO = SEGUNDA + timedelta(days=6)


def faixa(dia_semana, inicio, fim):
    return {"dia_semana": dia_semana, "hora_inicio": inicio, "hora_fim": fim, "sala_id": None}


def salvar_grade(cliente, escola, disciplina_id, itens):
    return cliente.put(f"/disciplinas/{disciplina_id}/grade", json={"itens": itens}, headers=escola)


def pedir_aula_extra(cliente, headers, disciplina_id, dia=SEGUNDA, inicio="13:30", fim="15:10"):
    return cliente.post("/pedidos", headers=headers, json={
        "disciplina_id": disciplina_id, "data": dia.isoformat(), "hora_inicio": inicio, "hora_fim": fim,
        "motivo": "Reposição da aula do feriado.",
    })


def criar_aula_extra_aprovada(cliente, c, dia=SEGUNDA, inicio="13:30", fim="15:10"):
    # Pedido do professor A + aprovacao da escola: devolve a aula extra criada.
    pedido = pedir_aula_extra(cliente, c["a"], c["disc_a"], dia, inicio, fim)
    assert pedido.status_code == 201
    aprovado = cliente.post(f"/pedidos/{pedido.json()['id']}/aprovar", headers=c["escola"])
    assert aprovado.status_code == 200
    aula = db.buscar_aula_do_dia(c["disc_a"], dia)
    assert aula is not None and aula["origem"] == "extra" and aula["status"] == "agendada"
    return aula


def chamada(cliente, headers, disciplina_id, dia, aluno_ids, presente=True):
    return cliente.put(f"/disciplinas/{disciplina_id}/chamada", headers=headers, json={
        "data": dia.isoformat(), "presencas": [{"aluno_id": aluno_id, "presente": presente} for aluno_id in aluno_ids],
    })


def lancar_nota_pela_api(cliente, c, aluno_id, valor=6, nome="P1", peso=100):
    # Avaliacao + nota na disciplina A, feitas pelo professor dono. Devolve a avaliacao criada.
    avaliacao = cliente.post(f"/disciplinas/{c['disc_a']}/avaliacoes", json={"nome": nome, "peso": peso}, headers=c["a"])
    assert avaliacao.status_code == 201
    nota = cliente.put(f"/avaliacoes/{avaliacao.json()['id']}/notas/{aluno_id}", json={"valor": valor}, headers=c["a"])
    assert nota.status_code == 204
    return avaliacao.json()


@pytest.fixture
def cenario(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    # Duas disciplinas (professores, turmas e salas diferentes, para nao cair em outra regra) e um aluno.
    turma_a = db.inserir_turma("1º A")
    turma_b = db.inserir_turma("2º A")
    sala_a = db.inserir_sala("Sala 101")
    sala_b = db.inserir_sala("Sala 102")
    disc_a = professor_a["disciplina"]["id"]
    disc_b = professor_b["disciplina"]["id"]
    db.atualizar_disciplina(disc_a, turma_id=turma_a["id"], sala_id=sala_a["id"])
    db.atualizar_disciplina(disc_b, turma_id=turma_b["id"], sala_id=sala_b["id"])
    aluno, aluno_headers = criar_aluno_logado()
    return {
        "escola": escola, "a": professor_a["headers"], "b": professor_b["headers"], "aluno_headers": aluno_headers,
        "disc_a": disc_a, "disc_b": disc_b, "prof_a_id": professor_a["usuario"]["id"], "aluno": aluno,
    }


# ------------------------------------------------------------------ 6.x: diario de classe e agenda

@pytest.mark.xfail(strict=True, reason="furo 6.1 do mapa: salvar a mesma grade de novo desfaz o cancelamento de aula futura")
def test_furo_6_1_salvar_a_mesma_grade_nao_desfaz_cancelamento(cliente, cenario):
    c = cenario
    itens = [faixa(1, "13:30", "15:10")]
    primeira = salvar_grade(cliente, c["escola"], c["disc_a"], itens)
    assert primeira.status_code == 200
    aula = db.buscar_aula_do_dia(c["disc_a"], SEGUNDA)
    assert aula is not None and aula["status"] == "agendada"
    cancelamento = cliente.patch(f"/aulas/{aula['id']}", json={"status": "cancelada"}, headers=c["escola"])
    assert cancelamento.status_code == 200
    assert db.buscar_aula_do_dia(c["disc_a"], SEGUNDA)["status"] == "cancelada"
    # salva exatamente a mesma grade outra vez
    repetida = salvar_grade(cliente, c["escola"], c["disc_a"], itens)
    assert repetida.status_code == 200
    depois = db.buscar_aula_do_dia(c["disc_a"], SEGUNDA)
    assert depois is not None  # a aula da data continua existindo
    # correto: o cancelamento continua valendo (hoje a aula volta como agendada, com outro id)
    assert depois["status"] == "cancelada"


@pytest.mark.xfail(strict=True, reason="furo 6.3 do mapa: aula avulsa direta num sabado nao passa pelas regras do pedido")
def test_furo_6_3_aula_avulsa_num_sabado_e_recusada(cliente, cenario):
    c = cenario
    corpo_util = {"data": TERCA.isoformat(), "hora_inicio": "13:30", "hora_fim": "15:10"}
    util = cliente.post(f"/disciplinas/{c['disc_a']}/aulas", json=corpo_util, headers=c["a"])
    assert util.status_code == 201  # ancora: o professor dono consegue criar aula em dia de semana
    sabado = cliente.post(f"/disciplinas/{c['disc_a']}/aulas", headers=c["a"], json={
        "data": SABADO.isoformat(), "hora_inicio": "13:30", "hora_fim": "15:10",
    })
    # correto: sabado nao tem aula (o pedido de aula extra recusa com 409); hoje devolve 201
    assert sabado.status_code in (409, 422)


@pytest.mark.xfail(strict=True, reason="furo 6.3 do mapa: aula avulsa direta em dia de feriado nao passa pelas regras do pedido")
def test_furo_6_3_aula_avulsa_em_feriado_e_recusada(cliente, cenario):
    c = cenario
    db.salvar_evento({
        "tipo": "feriado", "titulo": "Recesso", "data": QUARTA, "fim": None, "hora_inicio": None, "hora_fim": None,
        "todas_turmas": True, "turma_ids": [], "disciplina_id": None, "descricao": "",
    })
    util = cliente.post(f"/disciplinas/{c['disc_a']}/aulas", headers=c["a"], json={
        "data": TERCA.isoformat(), "hora_inicio": "13:30", "hora_fim": "15:10",
    })
    assert util.status_code == 201  # ancora: dia sem feriado aceita
    # a mesma regra do pedido confirma que a quarta e mesmo dia sem aula
    pedido = pedir_aula_extra(cliente, c["a"], c["disc_a"], QUARTA)
    assert pedido.status_code == 409 and pedido.json() == {"detail": "Dia sem aula: Recesso."}
    feriado = cliente.post(f"/disciplinas/{c['disc_a']}/aulas", headers=c["a"], json={
        "data": QUARTA.isoformat(), "hora_inicio": "13:30", "hora_fim": "15:10",
    })
    # correto: recusado como o pedido; hoje devolve 201
    assert feriado.status_code in (409, 422)


@pytest.mark.xfail(strict=True, reason="furo 6.4 do mapa: chamada numa data sem aula prevista (domingo) e aceita e cria aula")
def test_furo_6_4a_chamada_em_data_sem_aula_prevista_e_recusada(cliente, cenario):
    c = cenario
    db.matricular(c["aluno"]["id"], c["disc_a"])
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(1, "13:30", "15:10")]).status_code == 200
    # ancora: a chamada numa data com aula da grade funciona
    assert chamada(cliente, c["a"], c["disc_a"], SEGUNDA, [c["aluno"]["id"]]).status_code == 204
    domingo = chamada(cliente, c["a"], c["disc_a"], DOMINGO, [c["aluno"]["id"]])
    # correto: nao existe aula prevista no domingo, entao a chamada e recusada (hoje 204 e cria aula)
    assert domingo.status_code in (404, 409, 422)


@pytest.mark.xfail(strict=True, reason="furo 6.4 do mapa: chamada aceita aluno que nao esta matriculado na disciplina")
def test_furo_6_4b_chamada_com_aluno_nao_matriculado_e_recusada(cliente, cenario):
    c = cenario
    estranho = db.inserir_aluno("Beto", 20, "2026002", 0)
    db.matricular(c["aluno"]["id"], c["disc_a"])
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(1, "13:30", "15:10")]).status_code == 200
    # ancora: com so o aluno matriculado a chamada funciona
    assert chamada(cliente, c["a"], c["disc_a"], SEGUNDA, [c["aluno"]["id"]]).status_code == 204
    resposta = chamada(cliente, c["a"], c["disc_a"], SEGUNDA, [c["aluno"]["id"], estranho["id"]])
    # correto: aluno de fora da disciplina e recusado (hoje 204)
    assert resposta.status_code in (404, 409, 422)


@pytest.mark.xfail(strict=True, reason="furo 6.4 do mapa: chamada aceita data fora do semestre e cria aula fantasma")
def test_furo_6_4c_chamada_fora_do_semestre_e_recusada(cliente, cenario, semestre):
    c = cenario
    db.matricular(c["aluno"]["id"], c["disc_a"])
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(1, "13:30", "15:10")]).status_code == 200
    # ancora: dentro do semestre funciona
    assert chamada(cliente, c["a"], c["disc_a"], SEGUNDA, [c["aluno"]["id"]]).status_code == 204
    fora = semestre["fim"] + timedelta(days=10)
    resposta = chamada(cliente, c["a"], c["disc_a"], fora, [c["aluno"]["id"]])
    # correto: data depois do fim do semestre e recusada (hoje 204)
    assert resposta.status_code in (404, 409, 422)


@pytest.mark.xfail(strict=True, reason="furo M1 do mapa: duas faixas da mesma disciplina no mesmo dia geram uma aula so, em silencio")
def test_furo_m1_duas_faixas_no_mesmo_dia_geram_duas_aulas_ou_a_grade_e_recusada(cliente, cenario):
    c = cenario
    primeira = faixa(3, "13:30", "15:10")
    segunda = faixa(3, "15:30", "17:10")

    def aulas_na_quarta():
        return db.consultar(
            "SELECT * FROM aulas WHERE disciplina_id = %s AND data = %s", (c["disc_a"], QUARTA),
        )

    # ancora: cada faixa sozinha e valida e gera uma aula na quarta
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [primeira]).status_code == 200
    assert len(aulas_na_quarta()) == 1
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [segunda]).status_code == 200
    assert len(aulas_na_quarta()) == 1
    # as duas juntas, no mesmo dia
    resposta = salvar_grade(cliente, c["escola"], c["disc_a"], [primeira, segunda])
    recusada = resposta.status_code in (409, 422)
    # correto: ou a grade e recusada, ou cada faixa gera a sua aula (2 aulas na quarta);
    # hoje responde 200 e so uma faixa vira aula
    assert recusada or len(aulas_na_quarta()) == 2


# ------------------------------------------------------------------ 3.x: matriculas

@pytest.mark.xfail(strict=True, reason="furo 3.1 do mapa: nao existe choque de horario do aluno entre disciplinas")
def test_furo_3_1_matricula_em_horario_sobreposto_do_aluno_da_409(cliente, cenario):
    c = cenario
    aluno_id = c["aluno"]["id"]
    # turmas, professores e salas diferentes; so o horario se sobrepoe (sexta)
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(5, "13:30", "15:10")]).status_code == 200
    assert salvar_grade(cliente, c["escola"], c["disc_b"], [faixa(5, "14:00", "15:40")]).status_code == 200
    primeira = cliente.post(f"/alunos/{aluno_id}/matricular/{c['disc_a']}", headers=c["escola"])
    assert primeira.status_code == 201  # ancora
    assert db.aluno_matriculado(aluno_id, c["disc_a"])
    segunda = cliente.post(f"/alunos/{aluno_id}/matricular/{c['disc_b']}", headers=c["escola"])
    # correto: o aluno nao pode estar em duas aulas ao mesmo tempo (hoje 201)
    assert segunda.status_code == 409


@pytest.mark.xfail(strict=True, reason="furo 3.5 do mapa: matricular de novo devolve 201 'Matricula realizada'")
def test_furo_3_5_matricular_de_novo_nao_devolve_matricula_realizada(cliente, cenario):
    c = cenario
    aluno_id = c["aluno"]["id"]
    caminho = f"/alunos/{aluno_id}/matricular/{c['disc_a']}"
    primeira = cliente.post(caminho, headers=c["escola"])
    assert primeira.status_code == 201 and primeira.json() == {"mensagem": "Matrícula realizada"}  # ancora
    assert len(db.consultar("SELECT * FROM matriculas WHERE aluno_id = %s", (aluno_id,))) == 1
    de_novo = cliente.post(caminho, headers=c["escola"])
    texto = str(de_novo.json()).lower()
    # correto: 409 (ou 200) dizendo que ja esta matriculado; hoje 201 "Matrícula realizada"
    assert de_novo.status_code in (200, 409)
    assert "já" in texto and "matricul" in texto and "realizada" not in texto


# ------------------------------------------------------------------ 4.1 e 6.5: ocupacao do professor

@pytest.mark.xfail(strict=True, reason="furo 4.1 do mapa: ocupacao nova do professor contradiz aula extra ja aprovada")
def test_furo_4_1_ocupacao_sobre_aula_extra_aprovada_da_409(cliente, cenario):
    c = cenario
    criar_aula_extra_aprovada(cliente, c)  # segunda, 13:30-15:10
    caminho = f"/professores/{c['prof_a_id']}/ocupacoes"
    # ancora: ocupacao em outro horario da mesma segunda e aceita
    longe = [{"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:00", "motivo": "Outra escola"}]
    assert cliente.put(caminho, json={"itens": longe}, headers=c["escola"]).status_code == 200
    cobrindo = [{"dia_semana": 1, "hora_inicio": "13:00", "hora_fim": "14:00", "motivo": "Outra escola"}]
    resposta = cliente.put(caminho, json={"itens": cobrindo}, headers=c["escola"])
    # correto: choca com a aula extra confirmada (hoje 200)
    assert resposta.status_code == 409


@pytest.mark.xfail(strict=True, reason="furo 6.5 do mapa: reativar aula cancelada nao revalida a ocupacao que o professor ganhou")
def test_furo_6_5_reativar_aula_sobre_ocupacao_nova_da_409(cliente, cenario):
    c = cenario
    aula = criar_aula_extra_aprovada(cliente, c)  # segunda, 13:30-15:10
    cancelada = cliente.patch(f"/aulas/{aula['id']}", json={"status": "cancelada"}, headers=c["escola"])
    assert cancelada.status_code == 200 and cancelada.json()["status"] == "cancelada"
    # enquanto a aula esta cancelada, o professor ganha uma ocupacao no mesmo dia e horario
    ocupacao = [{"dia_semana": 1, "hora_inicio": "13:00", "hora_fim": "14:00", "motivo": "Outra escola"}]
    db.salvar_ocupacoes(c["prof_a_id"], ocupacao)
    assert db.listar_ocupacoes(c["prof_a_id"]) == ocupacao  # ancora
    reativada = cliente.patch(f"/aulas/{aula['id']}", json={"status": "agendada"}, headers=c["escola"])
    # correto: reativar choca com a ocupacao (hoje 200)
    assert reativada.status_code == 409


# ------------------------------------------------------------------ 5.x: semestre e calendario

@pytest.mark.xfail(strict=True, reason="furo 5.3 do mapa: evento so aceita datas de 2026 (422), calendario trava em 2027")
def test_furo_5_3_evento_de_2027_dentro_do_semestre_e_aceito(cliente, cenario):
    c = cenario
    semestre_atual = cliente.get("/semestres/atual", headers=c["escola"]).json()
    assert cliente.post(f"/semestres/{semestre_atual['id']}/encerrar", headers=c["escola"]).status_code == 200
    novo = cliente.post("/semestres", headers=c["escola"], json={
        "nome": "2027.1", "inicio": "2027-02-01", "fim": "2027-07-31",
    })
    assert novo.status_code == 201  # ancora: semestre de 2027 existe e esta ativo
    assert cliente.get("/semestres/atual", headers=c["escola"]).json()["id"] == novo.json()["id"]
    em_2026 = cliente.post("/eventos", headers=c["escola"], json={"tipo": "evento", "titulo": "Feira", "data": "2026-11-20"})
    assert em_2026.status_code == 201  # ancora: o corpo do evento esta certo
    em_2027 = cliente.post("/eventos", headers=c["escola"], json={"tipo": "evento", "titulo": "Feira", "data": "2027-03-10"})
    # correto: data de 2027 dentro do semestre ativo e aceita (hoje 422 "ano letivo de 2026")
    assert em_2027.status_code == 201


@pytest.mark.xfail(strict=True, reason="furo 5.8 do mapa: recusar pedido pendente continua permitido depois do encerramento")
def test_furo_5_8_recusar_pedido_com_semestre_encerrado_da_409(cliente, cenario):
    c = cenario
    pedido = pedir_aula_extra(cliente, c["a"], c["disc_a"]).json()
    semestre_atual = cliente.get("/semestres/atual", headers=c["escola"]).json()
    assert cliente.post(f"/semestres/{semestre_atual['id']}/encerrar", headers=c["escola"]).status_code == 200
    # ancora: aprovar e sugerir ja dizem "Semestre encerrado"
    aprovar = cliente.post(f"/pedidos/{pedido['id']}/aprovar", headers=c["escola"])
    assert aprovar.status_code == 409 and aprovar.json() == {"detail": "Semestre encerrado"}
    sugerir = cliente.post(f"/pedidos/{pedido['id']}/sugerir", headers=c["escola"], json={
        "data": TERCA.isoformat(), "hora_inicio": "08:00", "hora_fim": "09:40", "sala_id": None,
    })
    assert sugerir.status_code == 409 and sugerir.json() == {"detail": "Semestre encerrado"}
    recusar = cliente.post(f"/pedidos/{pedido['id']}/recusar", json={"motivo": "Sem sala."}, headers=c["escola"])
    # correto: tambem 409 "Semestre encerrado" (hoje 200)
    assert recusar.status_code == 409 and recusar.json() == {"detail": "Semestre encerrado"}


# ------------------------------------------------------------------ 6.7 e M2: horario e data de aula

@pytest.mark.xfail(strict=True, reason="furo 6.7 do mapa: PATCH de aula aceita hora_inicio depois de hora_fim")
def test_furo_6_7_patch_de_aula_com_intervalo_invertido_da_422(cliente, cenario):
    c = cenario
    # aula sem horario definido (so a data)
    criada = cliente.post(f"/disciplinas/{c['disc_a']}/aulas", json={"data": TERCA.isoformat()}, headers=c["escola"])
    assert criada.status_code == 201
    aula_id = criada.json()["id"]
    # ancora: um horario valido e aceito
    valido = cliente.patch(f"/aulas/{aula_id}", json={"hora_inicio": "13:30", "hora_fim": "15:10"}, headers=c["escola"])
    assert valido.status_code == 200 and valido.json()["hora_inicio"] == "13:30"
    invertido = cliente.patch(f"/aulas/{aula_id}", json={"hora_inicio": "16:00", "hora_fim": "15:00"}, headers=c["escola"])
    # correto: 422 do contrato. Hoje responde 409 (a conferencia de data pega o intervalo invertido
    # so quando os dois horarios chegam juntos), entao o furo real e a falta de validacao no contrato.
    assert invertido.status_code == 422


@pytest.mark.xfail(strict=True, reason="furo 6.7 do mapa (variante): PATCH de aula aceita intervalo incompleto, so com hora_inicio")
def test_furo_6_7b_patch_de_aula_com_intervalo_incompleto_e_recusado(cliente, cenario):
    # Extra ao pedido: o caso do mapa "intervalo incompleto". Sem hora_fim, a aula fica com inicio e sem fim.
    c = cenario
    criada = cliente.post(f"/disciplinas/{c['disc_a']}/aulas", json={"data": TERCA.isoformat()}, headers=c["escola"])
    assert criada.status_code == 201
    aula_id = criada.json()["id"]
    assert criada.json()["hora_inicio"] is None and criada.json()["hora_fim"] is None  # ancora: aula sem horario
    incompleto = cliente.patch(f"/aulas/{aula_id}", json={"hora_inicio": "13:30"}, headers=c["escola"])
    # correto: um horario so com inicio e recusado (hoje 200 e grava a aula com hora_inicio e sem hora_fim)
    assert incompleto.status_code in (409, 422)


@pytest.mark.xfail(strict=True, reason="furo M2 do mapa: pedido de aula extra e aceito em data anterior a hoje")
def test_furo_m2_pedido_em_data_passada_e_recusado(cliente, cenario):
    c = cenario
    futuro = pedir_aula_extra(cliente, c["a"], c["disc_a"], SEGUNDA)
    assert futuro.status_code == 201  # ancora
    passado = date.today() - timedelta(days=3)
    while passado.weekday() > 4:  # recua ate um dia util (o pedido so aceita segunda a sexta)
        passado -= timedelta(days=1)
    assert passado < date.today()
    resposta = pedir_aula_extra(cliente, c["a"], c["disc_a"], passado)
    # correto: 409 ou 422, nao se pede aula extra para ontem (hoje 201)
    assert resposta.status_code in (409, 422)


# ------------------------------------------------------------------ 7.x: avaliacoes e alunos

@pytest.mark.xfail(strict=True, reason="furo 7.9 do mapa: nao existe PATCH /avaliacoes/{id} para corrigir nome e peso")
def test_furo_7_9_corrigir_nome_e_peso_da_avaliacao_preserva_as_notas(cliente, cenario):
    c = cenario
    aluno_id = c["aluno"]["id"]
    db.matricular(aluno_id, c["disc_a"])
    avaliacao = lancar_nota_pela_api(cliente, c, aluno_id, valor=6, nome="P1", peso=40)
    boletim = cliente.get(f"/alunos/{aluno_id}/boletim", headers=c["escola"]).json()
    assert boletim[0]["notas"][0]["valor"] == 6  # ancora: a nota existe
    resposta = cliente.patch(f"/avaliacoes/{avaliacao['id']}", json={"nome": "Prova 1", "peso": 50}, headers=c["a"])
    # correto: 200 com os dados corrigidos (hoje a rota nao existe: 405)
    assert resposta.status_code == 200
    assert resposta.json()["nome"] == "Prova 1" and resposta.json()["peso"] == 50
    depois = cliente.get(f"/alunos/{aluno_id}/boletim", headers=c["escola"]).json()
    assert depois[0]["notas"][0]["valor"] == 6  # a nota continua


@pytest.mark.xfail(strict=True, reason="furo 7.10 do mapa: PATCH /alunos aceita media manual e grava, divergindo do boletim")
def test_furo_7_10_media_manual_do_aluno_nao_e_gravada(cliente, cenario):
    c = cenario
    aluno_id = c["aluno"]["id"]
    db.matricular(aluno_id, c["disc_a"])
    lancar_nota_pela_api(cliente, c, aluno_id, valor=6)
    boletim = cliente.get(f"/alunos/{aluno_id}/boletim", headers=c["escola"]).json()
    assert boletim[0]["media"] == 6  # ancora: a media calculada pelas notas e 6
    gravada_antes = db.consultar("SELECT media FROM alunos WHERE id = %s", (aluno_id,), um=True)["media"]
    assert float(gravada_antes) == 6.0
    resposta = cliente.patch(f"/alunos/{aluno_id}", json={"media": 10}, headers=c["escola"])
    gravada = db.consultar("SELECT media FROM alunos WHERE id = %s", (aluno_id,), um=True)["media"]
    recusado = resposta.status_code == 422
    ignorado = resposta.status_code == 200 and float(gravada) == 6.0
    # correto: ou recusa (422) ou ignora o campo e a media continua 6 (hoje grava 10.0)
    assert recusado or ignorado


# ------------------------------------------------------------------ 9.x: exclusao que apaga historico

@pytest.mark.xfail(strict=True, reason="furo 9.1 do mapa: excluir disciplina com aluno e nota apaga tudo em cascata (204)")
def test_furo_9_1_excluir_disciplina_com_nota_lancada_nao_apaga_tudo(cliente, cenario):
    c = cenario
    aluno_id = c["aluno"]["id"]
    db.matricular(aluno_id, c["disc_a"])
    lancar_nota_pela_api(cliente, c, aluno_id, valor=6)
    assert db.aluno_matriculado(aluno_id, c["disc_a"])  # ancora
    assert len(db.consultar("SELECT * FROM notas")) == 1
    resposta = cliente.delete(f"/disciplinas/{c['disc_a']}", headers=c["escola"])
    # correto: recusa com 409 (a decisao de produto, arquivar ou confirmar, esta pendente); hoje 204
    assert resposta.status_code == 409


@pytest.mark.xfail(strict=True, reason="furo 9.2 do mapa: excluir aluno com nota no semestre aberto apaga notas e presencas (204)")
def test_furo_9_2_excluir_aluno_com_nota_lancada_nao_apaga_tudo(cliente, cenario):
    c = cenario
    aluno_id = c["aluno"]["id"]
    db.matricular(aluno_id, c["disc_a"])
    lancar_nota_pela_api(cliente, c, aluno_id, valor=6)
    assert len(db.consultar("SELECT * FROM notas WHERE aluno_id = %s", (aluno_id,))) == 1  # ancora
    resposta = cliente.delete(f"/alunos/{aluno_id}", headers=c["escola"])
    # correto: recusa com 409 (hoje 204 e a nota some junto)
    assert resposta.status_code == 409
