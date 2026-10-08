from datetime import date, timedelta
import json

import pytest

import db
import gemini
from test_furos_mapeados import (
    cenario, SEGUNDA, TERCA, QUARTA, SABADO, faixa, salvar_grade,
    pedir_aula_extra, criar_aula_extra_aprovada, chamada,
)


def aula_direta(cliente, c, dia, inicio="13:30", fim="15:10"):
    return cliente.post(f"/disciplinas/{c['disc_a']}/aulas", headers=c["a"], json={
        "data": dia.isoformat(), "hora_inicio": inicio, "hora_fim": fim,
    })


def feriado(dia):
    return db.salvar_evento({
        "tipo": "feriado", "titulo": "Recesso", "data": dia, "fim": None,
        "hora_inicio": None, "hora_fim": None, "todas_turmas": True,
        "turma_ids": [], "disciplina_id": None, "descricao": "",
    })


def test_grade_preserva_remarcada_e_nao_recria_data_original(cliente, cenario):
    c = cenario
    itens = [faixa(1, "13:30", "15:10")]
    assert salvar_grade(cliente, c["escola"], c["disc_a"], itens).status_code == 200
    original = db.buscar_aula_do_dia(c["disc_a"], SEGUNDA)
    movida = cliente.patch(f"/aulas/{original['id']}", headers=c["a"], json={"data": TERCA.isoformat()})
    assert movida.status_code == 200 and movida.json()["remarcada_de"] == SEGUNDA.isoformat()
    antes = db.buscar_aula(original["id"])
    assert salvar_grade(cliente, c["escola"], c["disc_a"], itens).status_code == 200
    assert db.buscar_aula(original["id"]) == antes
    assert db.buscar_aula_do_dia(c["disc_a"], SEGUNDA) is None
    assert db.buscar_aula_do_dia(c["disc_a"], SEGUNDA + timedelta(days=7)) is not None


def test_grade_preserva_aula_com_presenca_e_extra(cliente, cenario):
    c = cenario
    db.matricular(c["aluno"]["id"], c["disc_a"])
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(1, "13:30", "15:10")]).status_code == 200
    assert chamada(cliente, c["a"], c["disc_a"], SEGUNDA, [c["aluno"]["id"]]).status_code == 204
    extra = aula_direta(cliente, c, TERCA)
    assert extra.status_code == 201
    antes = db.buscar_aula_do_dia(c["disc_a"], SEGUNDA)
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(1, "15:30", "17:10")]).status_code == 200
    assert db.buscar_aula_do_dia(c["disc_a"], SEGUNDA) == antes
    assert db.buscar_aula(extra.json()["id"]) is not None
    assert db.buscar_aula_do_dia(c["disc_a"], SEGUNDA + timedelta(days=7))["hora_inicio"].strftime("%H:%M") == "15:30"


def test_grade_nao_confunde_data_cancelada_com_ocorrencia_nova(cliente, cenario):
    c = cenario
    sala = db.buscar_disciplina(c["disc_a"])["sala_id"]
    db.atualizar_disciplina(c["disc_b"], sala_id=sala)
    itens = [faixa(1, "13:30", "15:10")]
    assert salvar_grade(cliente, c["escola"], c["disc_a"], itens).status_code == 200
    aula = db.buscar_aula_do_dia(c["disc_a"], SEGUNDA)
    assert cliente.patch(f"/aulas/{aula['id']}", headers=c["a"], json={"status": "cancelada"}).status_code == 200
    extra = cliente.post(f"/disciplinas/{c['disc_b']}/aulas", headers=c["b"], json={"data": SEGUNDA.isoformat(), "hora_inicio": "13:30", "hora_fim": "15:10"})
    assert extra.status_code == 201
    assert salvar_grade(cliente, c["escola"], c["disc_a"], itens).status_code == 200
    assert db.buscar_aula(aula["id"])["status"] == "cancelada"
    reativada = cliente.patch(f"/aulas/{aula['id']}", headers=c["a"], json={"status": "agendada"})
    assert reativada.status_code == 409 and "Sala 101 já está" in reativada.json()["detail"]


@pytest.mark.parametrize("origem", ["extra", "remarcada", "chamada"])
@pytest.mark.parametrize("recurso", ["professor_id", "turma_id", "sala_id"])
def test_grade_confere_aulas_concretas(cliente, cenario, origem, recurso):
    c = cenario
    a = db.buscar_disciplina(c["disc_a"])
    db.atualizar_disciplina(c["disc_b"], **{recurso: a[recurso]})
    if origem == "extra":
        outra = db.inserir_aula(c["disc_b"], SEGUNDA, "13:30", "15:10")
    else:
        db.salvar_grade(c["disc_b"], [faixa(2 if origem == "remarcada" else 1, "13:30", "15:10")])
        outra = db.buscar_aula_do_dia(c["disc_b"], TERCA if origem == "remarcada" else SEGUNDA)
        if origem == "remarcada":
            db.atualizar_aula(outra["id"], data=SEGUNDA)
        else:
            db.matricular(c["aluno"]["id"], c["disc_b"])
            db.registrar_chamada(c["disc_b"], SEGUNDA, [{"aluno_id": c["aluno"]["id"], "presente": True}])
        db.salvar_grade(c["disc_b"], [])
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(1, "08:00", "09:40")]).status_code == 200
    recusada = salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(1, "13:30", "15:10")])
    assert recusada.status_code == 409
    motivos = {
        "professor_id": "Professor A já dá Disciplina B neste horário (segunda, 13:30–15:10).",
        "turma_id": "1º A já tem Disciplina B neste horário (segunda, 13:30–15:10).",
        "sala_id": "Sala 101 já está com Disciplina B · 2º A neste horário (segunda, 13:30–15:10).",
    }
    assert recusada.json() == {"detail": motivos[recurso]}
    assert db.buscar_aula(outra["id"]) is not None
    assert db.listar_grade(c["disc_a"])[0]["hora_inicio"] == "08:00"


@pytest.mark.parametrize("caso", ["semestre", "feriado", "janela", "dia_util", "ocupacao", "professor", "turma", "sala", "duplicada"])
def test_aula_direta_usa_conferencia_do_pedido(cliente, cenario, semestre, caso):
    c = cenario
    assert aula_direta(cliente, c, TERCA, "08:00", "09:40").status_code == 201
    dia, inicio, fim = SEGUNDA, "13:30", "15:10"
    if caso == "semestre":
        dia = semestre["fim"] + timedelta(days=1)
    elif caso == "feriado":
        feriado(dia)
    elif caso == "janela":
        inicio = "07:00"
    elif caso == "dia_util":
        dia = SABADO
    elif caso == "ocupacao":
        db.salvar_ocupacoes(c["prof_a_id"], [{"dia_semana": 1, "hora_inicio": "13:00", "hora_fim": "14:00", "motivo": "Outra escola"}])
    elif caso == "duplicada":
        assert aula_direta(cliente, c, dia, "08:00", "09:40").status_code == 201
    else:
        campo = {"professor": "professor_id", "turma": "turma_id", "sala": "sala_id"}[caso]
        db.atualizar_disciplina(c["disc_b"], **{campo: db.buscar_disciplina(c["disc_a"])[campo]})
        db.inserir_aula(c["disc_b"], dia, inicio, fim)
    pedido = pedir_aula_extra(cliente, c["a"], c["disc_a"], dia, inicio, fim)
    direta = aula_direta(cliente, c, dia, inicio, fim)
    assert pedido.status_code == direta.status_code == 409
    assert direta.json() == pedido.json()
    motivos = {
        "semestre": f"Fora do semestre ({semestre['inicio']:%d/%m} a {semestre['fim']:%d/%m}).",
        "feriado": "Dia sem aula: Recesso.",
        "janela": "Fora da janela da escola (08:00 às 17:10).",
        "dia_util": "Escolha um dia de segunda a sexta.",
        "ocupacao": "Choca com um horário ocupado de Professor A (segunda, 13:00–14:00: Outra escola).",
        "professor": f"Professor A já dá Disciplina B neste horário (segunda {SEGUNDA:%d/%m}, 13:30–15:10).",
        "turma": f"1º A já tem Disciplina B neste horário (segunda {SEGUNDA:%d/%m}, 13:30–15:10).",
        "sala": f"Sala 101 já está com Disciplina B · 2º A neste horário (segunda {SEGUNDA:%d/%m}, 13:30–15:10).",
        "duplicada": "Já existe aula nessa data",
    }
    assert direta.json() == {"detail": motivos[caso]}
    if caso != "duplicada":
        assert db.buscar_aula_do_dia(c["disc_a"], dia) is None


@pytest.mark.parametrize("horarios", [
    {"hora_inicio": "13:30"}, {"hora_fim": "15:10"},
    {"hora_inicio": "16:00", "hora_fim": "15:00"},
    {"hora_inicio": "15:00", "hora_fim": "15:00"},
])
def test_post_intervalo_invalido_da_422(cliente, cenario, horarios):
    c = cenario
    assert aula_direta(cliente, c, TERCA).status_code == 201
    resposta = cliente.post(f"/disciplinas/{c['disc_a']}/aulas", headers=c["a"], json={"data": SEGUNDA.isoformat(), **horarios})
    assert resposta.status_code == 422
    assert db.buscar_aula_do_dia(c["disc_a"], SEGUNDA) is None


def test_sem_horario_confere_dia_util_e_patch_exige_par(cliente, cenario):
    c = cenario
    criada = aula_direta(cliente, c, SEGUNDA, None, None)
    assert criada.status_code == 201
    recusada = aula_direta(cliente, c, SABADO, None, None)
    assert recusada.status_code == 409 and recusada.json() == {"detail": "Escolha um dia de segunda a sexta."}
    caminho = f"/aulas/{criada.json()['id']}"
    assert cliente.patch(caminho, headers=c["a"], json={"hora_inicio": "13:30", "hora_fim": "15:10"}).status_code == 200
    for corpo in ({"hora_fim": "16:00"}, {"hora_inicio": None}, {"hora_inicio": None, "hora_fim": "15:10"}):
        assert cliente.patch(caminho, headers=c["a"], json=corpo).status_code == 422
    assert cliente.patch(caminho, headers=c["a"], json={"hora_inicio": None, "hora_fim": None}).status_code == 200
    recusada = cliente.patch(caminho, headers=c["a"], json={"data": SABADO.isoformat()})
    assert recusada.status_code == 409 and recusada.json() == {"detail": "Escolha um dia de segunda a sexta."}


@pytest.mark.parametrize("caso", ["feriado", "professor", "turma", "sala", "semestre"])
def test_reativacao_reconfere_data_e_recursos(cliente, cenario, semestre, caso):
    c = cenario
    criada = aula_direta(cliente, c, SEGUNDA)
    assert criada.status_code == 201
    caminho = f"/aulas/{criada.json()['id']}"
    assert cliente.patch(caminho, headers=c["a"], json={"status": "cancelada"}).status_code == 200
    assert cliente.patch(caminho, headers=c["a"], json={"status": "agendada"}).status_code == 200
    assert cliente.patch(caminho, headers=c["a"], json={"status": "cancelada"}).status_code == 200
    if caso == "feriado":
        feriado(SEGUNDA)
    elif caso == "semestre":
        db.executar("UPDATE aulas SET data = %s WHERE id = %s", (semestre["fim"] + timedelta(days=1), criada.json()["id"]))
    else:
        campo = {"professor": "professor_id", "turma": "turma_id", "sala": "sala_id"}[caso]
        db.atualizar_disciplina(c["disc_b"], **{campo: db.buscar_disciplina(c["disc_a"])[campo]})
        db.inserir_aula(c["disc_b"], SEGUNDA, "13:30", "15:10")
    resposta = cliente.patch(caminho, headers=c["a"], json={"status": "agendada"})
    assert resposta.status_code == 409
    assert db.buscar_aula(criada.json()["id"])["status"] == "cancelada"


def test_chamada_recusa_feriado_e_cancelada(cliente, cenario):
    c = cenario
    db.matricular(c["aluno"]["id"], c["disc_a"])
    criada = aula_direta(cliente, c, SEGUNDA)
    assert criada.status_code == 201
    assert chamada(cliente, c["a"], c["disc_a"], SEGUNDA, [c["aluno"]["id"]]).status_code == 204
    feriado(SEGUNDA)
    resposta = chamada(cliente, c["a"], c["disc_a"], SEGUNDA, [c["aluno"]["id"]], False)
    assert resposta.status_code == 409 and resposta.json() == {"detail": "Dia sem aula: Recesso."}
    assert db.presencas_do_dia(c["disc_a"], SEGUNDA)[0]["presente"] is True
    extra = aula_direta(cliente, c, TERCA)
    assert extra.status_code == 201
    assert cliente.patch(f"/aulas/{extra.json()['id']}", headers=c["a"], json={"status": "cancelada"}).status_code == 200
    resposta = chamada(cliente, c["a"], c["disc_a"], TERCA, [c["aluno"]["id"]])
    assert resposta.status_code == 409 and resposta.json() == {"detail": "Aula cancelada"}


@pytest.mark.parametrize("origem", ["gerada", "remarcada"])
def test_ocupacoes_conferem_aulas_concretas_futuras(cliente, cenario, origem):
    c = cenario
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(1, "13:30", "15:10")]).status_code == 200
    dia = 1
    if origem == "remarcada":
        aula = db.buscar_aula_do_dia(c["disc_a"], SEGUNDA)
        assert cliente.patch(f"/aulas/{aula['id']}", headers=c["a"], json={"data": TERCA.isoformat()}).status_code == 200
        assert salvar_grade(cliente, c["escola"], c["disc_a"], []).status_code == 200
        dia = 2
    caminho = f"/professores/{c['prof_a_id']}/ocupacoes"
    assert cliente.put(caminho, headers=c["escola"], json={"itens": [{**faixa(dia, "08:00", "09:40"), "motivo": "Outra escola"}]}).status_code == 200
    resposta = cliente.put(caminho, headers=c["escola"], json={"itens": [{**faixa(dia, "13:30", "15:10"), "motivo": "Outra escola"}]})
    assert resposta.status_code == 409 and "Disciplina A" in resposta.json()["detail"]
    assert db.listar_ocupacoes(c["prof_a_id"])[0]["hora_inicio"] == "08:00"


@pytest.mark.parametrize("recurso", ["professor_id", "turma_id", "sala_id"])
@pytest.mark.parametrize("origem", ["extra", "remarcada", "aprovada"])
def test_trocar_recurso_revalida_aulas_futuras(cliente, cenario, recurso, origem):
    c = cenario
    a, b = db.buscar_disciplina(c["disc_a"]), db.buscar_disciplina(c["disc_b"])
    if origem == "aprovada":
        aula = criar_aula_extra_aprovada(cliente, c)
    else:
        criada = aula_direta(cliente, c, TERCA if origem == "remarcada" else SEGUNDA)
        assert criada.status_code == 201
        aula = criada.json()
    if origem == "remarcada":
        assert cliente.patch(f"/aulas/{aula['id']}", headers=c["a"], json={"data": SEGUNDA.isoformat()}).status_code == 200
    caminho = f"/disciplinas/{c['disc_a']}"
    assert cliente.patch(caminho, headers=c["escola"], json={recurso: b[recurso]}).status_code == 200
    assert cliente.patch(caminho, headers=c["escola"], json={recurso: a[recurso]}).status_code == 200
    db.inserir_aula(c["disc_b"], SEGUNDA, "13:30", "15:10")
    resposta = cliente.patch(caminho, headers=c["escola"], json={recurso: b[recurso]})
    assert resposta.status_code == 409 and "Disciplina B" in resposta.json()["detail"]
    assert db.buscar_disciplina(c["disc_a"])[recurso] == a[recurso]


def test_trocar_professor_ignora_aula_da_grade_em_feriado(cliente, cenario, professor_b):
    c = cenario
    assert salvar_grade(cliente, c["escola"], c["disc_a"], [faixa(1, "13:30", "15:10")]).status_code == 200
    feriado(SEGUNDA)
    caminho = f"/disciplinas/{c['disc_a']}"
    # a aula gerada pela grade cai no feriado, mas isso nao impede trocar o professor
    assert cliente.patch(caminho, headers=c["escola"], json={"professor_id": professor_b["usuario"]["id"]}).status_code == 200
    assert db.buscar_disciplina(c["disc_a"])["professor_id"] == professor_b["usuario"]["id"]


def test_trocar_professor_confere_ocupacao_na_extra(cliente, cenario, professor_b):
    c = cenario
    assert aula_direta(cliente, c, SEGUNDA).status_code == 201
    caminho = f"/disciplinas/{c['disc_a']}"
    assert cliente.patch(caminho, headers=c["escola"], json={"professor_id": professor_b["usuario"]["id"]}).status_code == 200
    assert cliente.patch(caminho, headers=c["escola"], json={"professor_id": c["prof_a_id"]}).status_code == 200
    db.salvar_ocupacoes(professor_b["usuario"]["id"], [{"dia_semana": 1, "hora_inicio": "13:30", "hora_fim": "15:10", "motivo": "Outra escola"}])
    resposta = cliente.patch(caminho, headers=c["escola"], json={"professor_id": professor_b["usuario"]["id"]})
    assert resposta.status_code == 409 and "horário ocupado de Professor B" in resposta.json()["detail"]


def test_recusar_sugestao_exige_semestre_aberto(cliente, cenario, semestre):
    c = cenario
    ids = []
    for dia in (SEGUNDA, QUARTA):
        pedido = pedir_aula_extra(cliente, c["a"], c["disc_a"], dia)
        assert pedido.status_code == 201
        pid = pedido.json()["id"]
        assert cliente.post(f"/pedidos/{pid}/sugerir", headers=c["escola"], json={"data": TERCA.isoformat(), "hora_inicio": "08:00", "hora_fim": "09:40"}).status_code == 200
        ids.append(pid)
    assert cliente.post(f"/pedidos/{ids[0]}/recusar-sugestao", headers=c["a"]).status_code == 200
    db.encerrar_semestre(semestre["id"])
    resposta = cliente.post(f"/pedidos/{ids[1]}/recusar-sugestao", headers=c["a"])
    assert resposta.status_code == 409 and resposta.json() == {"detail": "Semestre encerrado"}
    assert db.buscar_pedido(ids[1])["status"] == "sugestao"


def test_eventos_do_aluno_unem_turma_propria_e_matriculas(cliente, cenario):
    c = cenario
    propria = db.inserir_turma("Turma própria")
    outra = db.inserir_turma("Sem vínculo")
    db.atualizar_aluno(c["aluno"]["id"], turma_id=propria["id"])
    turma_disc = db.buscar_disciplina(c["disc_a"])["turma_id"]
    eventos = []
    for titulo, turmas in (("Geral", []), ("Própria", [propria["id"]]), ("Matriculada", [turma_disc]), ("Outra", [outra["id"]])):
        criado = cliente.post("/eventos", headers=c["escola"], json={"tipo": "evento", "titulo": titulo, "data": TERCA.isoformat(), "todas_turmas": not turmas, "turma_ids": turmas})
        assert criado.status_code == 201
        eventos.append(criado.json()["id"])
    for caminho in ("/eventos", "/portal/estado"):
        resposta = cliente.get(caminho, headers=c["aluno_headers"])
        assert resposta.status_code == 200
        vistos = resposta.json() if caminho == "/eventos" else resposta.json()["eventos"]
        assert {e["id"] for e in vistos} == set(eventos[:2])
    db.matricular(c["aluno"]["id"], c["disc_a"])
    for caminho in ("/eventos", "/portal/estado"):
        resposta = cliente.get(caminho, headers=c["aluno_headers"])
        assert resposta.status_code == 200
        vistos = resposta.json() if caminho == "/eventos" else resposta.json()["eventos"]
        assert {e["id"] for e in vistos} == set(eventos[:3])
    assert {e["id"] for e in cliente.get("/eventos", headers=c["a"]).json()} == {eventos[0], eventos[2]}


@pytest.mark.parametrize("anos", [(2027, 2027), (2027, 2028)])
def test_eventos_ano_do_semestre_no_post_e_patch(cliente, cenario, semestre, anos):
    c = cenario
    db.encerrar_semestre(semestre["id"])
    inicio, fim = anos
    db.inserir_semestre("Novo", date(inicio, 2, 1), date(fim, 11, 30))
    corpo = {"tipo": "evento", "titulo": "Feira", "data": f"{inicio}-01-01", "fim": f"{fim}-12-31"}
    criado = cliente.post("/eventos", headers=c["escola"], json=corpo)
    assert criado.status_code == 201
    texto = str(inicio) if inicio == fim else f"{inicio} a {fim}"
    for campo, valor in (("data", f"{inicio - 1}-12-31"), ("fim", f"{fim + 1}-01-01")):
        resposta = cliente.post("/eventos", headers=c["escola"], json={**corpo, campo: valor})
        assert resposta.status_code == 422 and resposta.json() == {"detail": f"A data precisa estar no ano letivo de {texto}."}
        resposta = cliente.patch(f"/eventos/{criado.json()['id']}", headers=c["escola"], json={campo: valor})
        assert resposta.status_code == 422 and resposta.json() == {"detail": f"A data precisa estar no ano letivo de {texto}."}
    assert cliente.patch(f"/eventos/{criado.json()['id']}", headers=c["escola"], json={"data": f"{inicio}-03-01"}).status_code == 200


def test_eventos_sem_ativo_usam_ano_corrente(cliente, cenario, semestre):
    c = cenario
    db.encerrar_semestre(semestre["id"])
    ano = date.today().year
    corpo = {"tipo": "evento", "titulo": "Feira", "data": f"{ano}-01-01"}
    assert cliente.post("/eventos", headers=c["escola"], json=corpo).status_code == 201
    resposta = cliente.post("/eventos", headers=c["escola"], json={**corpo, "data": f"{ano + 1}-01-01"})
    assert resposta.status_code == 422 and resposta.json() == {"detail": f"A data precisa estar no ano letivo de {ano}."}


@pytest.mark.parametrize("perfil", ["escola", "a", "aluno_headers"])
def test_portal_disciplinas_e_derivados_so_do_semestre_mostrado(cliente, cenario, semestre, perfil):
    c = cenario
    aluno_id = c["aluno"]["id"]
    db.matricular(aluno_id, c["disc_a"])
    antiga_av = db.inserir_avaliacao(c["disc_a"], "P1", 100)
    db.lancar_nota(antiga_av["id"], aluno_id, 2)
    antiga_aula = criar_aula_extra_aprovada(cliente, c)
    db.registrar_chamada(c["disc_a"], SEGUNDA, [{"aluno_id": aluno_id, "presente": False}])
    antes = cliente.get("/portal/estado", headers=c[perfil])
    assert antes.status_code == 200 and c["disc_a"] in {d["id"] for d in antes.json()["disciplinas"]}
    db.encerrar_semestre(semestre["id"])
    novo = db.inserir_semestre("Novo", date.today(), date.today() + timedelta(days=120))
    nova = db.inserir_disciplina("Nova", 40, c["prof_a_id"])
    db.matricular(aluno_id, nova["id"])
    nova_av = db.inserir_avaliacao(nova["id"], "P1", 100, publicada=True)
    db.lancar_nota(nova_av["id"], aluno_id, 9)
    nova_aula = db.inserir_aula(nova["id"], TERCA)
    db.registrar_chamada(nova["id"], TERCA, [{"aluno_id": aluno_id, "presente": True}])
    for encerrado in (False, True):
        if encerrado:
            db.encerrar_semestre(novo["id"])
        resposta = cliente.get("/portal/estado", headers=c[perfil])
        assert resposta.status_code == 200
        corpo = resposta.json()
        assert corpo["semestre"]["id"] == novo["id"]
        assert {d["id"] for d in corpo["disciplinas"]} == {nova["id"]}
        assert corpo["matriculas"] == [{"aluno_id": aluno_id, "disciplina_id": nova["id"]}]
        assert {a["disciplina_id"] for a in corpo["avaliacoes"]} == {nova["id"]}
        assert nova_av["id"] in {a["id"] for a in corpo["avaliacoes"]}
        assert len(corpo["avaliacoes"]) == (4 if perfil == "aluno_headers" else 8)
        if perfil == "aluno_headers":
            assert all(a["publicada"] for a in corpo["avaliacoes"])
        assert corpo["notas"] == [{"aluno_id": aluno_id, "avaliacao_id": nova_av["id"], "valor": 9}]
        assert {a["id"] for a in corpo["aulas"]} == {nova_aula["id"]}
        metrica = next(m for m in corpo["metricas"] if m["aluno_id"] == aluno_id)
        assert metrica["media_geral"] == 9 and metrica["frequencia_geral"] == 100
        assert {d["disciplina_id"] for d in metrica["disciplinas"]} == {nova["id"]}
    assert db.buscar_aula(antiga_aula["id"]) is not None


@pytest.mark.parametrize("acao", ["aceitar-sugestao", "recusar-sugestao"])
def test_pedido_exige_autor_e_professor_atual(cliente, cenario, professor_b, acao):
    c = cenario
    pedido = pedir_aula_extra(cliente, c["a"], c["disc_a"])
    assert pedido.status_code == 201
    pid = pedido.json()["id"]
    assert cliente.post(f"/pedidos/{pid}/sugerir", headers=c["escola"], json={"data": TERCA.isoformat(), "hora_inicio": "08:00", "hora_fim": "09:40"}).status_code == 200
    assert cliente.get("/pedidos", headers=c["a"]).json()[0]["id"] == pid
    assert cliente.get("/portal/estado", headers=c["a"]).json()["pedidos"][0]["id"] == pid
    assert cliente.patch(f"/disciplinas/{c['disc_a']}", headers=c["escola"], json={"professor_id": professor_b["usuario"]["id"]}).status_code == 200
    for headers in (c["a"], c["b"]):
        assert cliente.get("/pedidos", headers=headers).json() == []
        assert cliente.get("/portal/estado", headers=headers).json()["pedidos"] == []
        resposta = cliente.post(f"/pedidos/{pid}/{acao}", headers=headers)
        assert resposta.status_code == 403 and resposta.json() == {"detail": "Sem permissão"}
    assert db.buscar_pedido(pid)["status"] == "sugestao"
    assert cliente.patch(f"/disciplinas/{c['disc_a']}", headers=c["escola"], json={"professor_id": c["prof_a_id"]}).status_code == 200
    assert cliente.post(f"/pedidos/{pid}/{acao}", headers=c["a"]).status_code == 200


def test_sugestao_sem_sala_confere_sala_da_disciplina(cliente, cenario):
    c = cenario
    pid = pedir_aula_extra(cliente, c["a"], c["disc_a"]).json()["id"]
    sala = db.buscar_disciplina(c["disc_a"])["sala_id"]
    db.atualizar_disciplina(c["disc_b"], sala_id=sala)
    outra = db.inserir_aula(c["disc_b"], TERCA, "08:00", "09:40")
    caminho = f"/pedidos/{pid}/sugerir"
    corpo = {"data": TERCA.isoformat(), "hora_inicio": "08:00", "hora_fim": "09:40", "sala_id": None}
    assert cliente.post(caminho, headers=c["escola"], json={**corpo, "hora_inicio": "10:00", "hora_fim": "11:40"}).status_code == 200
    db.responder_pedido(pid, "sugestao", "pendente", sug_data=None, sug_hora_inicio=None, sug_hora_fim=None, sug_sala_id=None)
    resposta = cliente.post(caminho, headers=c["escola"], json=corpo)
    assert resposta.status_code == 409 and "Sala 101 já está" in resposta.json()["detail"]
    db.atualizar_aula(outra["id"], status="cancelada")
    assert cliente.post(caminho, headers=c["escola"], json=corpo).status_code == 200
    db.atualizar_aula(outra["id"], status="agendada")
    # Sugestao legada com sala nula tambem deve usar a sala efetiva ao aceitar.
    db.executar("UPDATE pedidos_aula SET sug_sala_id = NULL WHERE id = %s", (pid,))
    resposta = cliente.post(f"/pedidos/{pid}/aceitar-sugestao", headers=c["a"])
    assert resposta.status_code == 409 and "Sala 101 já está" in resposta.json()["detail"]
    db.atualizar_aula(outra["id"], status="cancelada")
    aceita = cliente.post(f"/pedidos/{pid}/aceitar-sugestao", headers=c["a"])
    assert aceita.status_code == 200 and aceita.json()["sala_id"] == sala
    assert db.sala_efetiva_da_aula(aceita.json()["aula_id"]) == sala


def test_disciplina_sem_semestre_da_409(cliente, cenario):
    c = cenario
    caminho = f"/disciplinas/{c['disc_a']}/grade"
    assert cliente.put(caminho, headers=c["escola"], json={"itens": []}).status_code == 200
    db.executar("UPDATE disciplinas SET semestre_id = NULL WHERE id = %s", (c["disc_a"],))
    resposta = cliente.put(caminho, headers=c["escola"], json={"itens": []})
    assert resposta.status_code == 409 and resposta.json() == {"detail": "A disciplina não tem semestre."}


def test_ia_nome_nulo_e_emails_nao_vazam_nas_duas_tentativas(cliente, cenario, professor_b, monkeypatch):
    c = cenario
    monkeypatch.setenv("GEMINI_API_KEY", "teste")
    db.executar("UPDATE usuarios SET nome = NULL WHERE id = %s", (c["prof_a_id"],))
    db.executar("UPDATE usuarios SET nome = 'Professor B b@escola.com' WHERE id = %s", (professor_b["usuario"]["id"],))
    db.salvar_ocupacoes(c["prof_a_id"], [{"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:40", "motivo": "Contato a@escola.com"}])
    enviados = []
    def gerar(sistema, mensagens, modelos=None):
        enviados.append(json.dumps([sistema, mensagens], ensure_ascii=False))
        return {"resposta": "Sugestão", "proposta": [{"disciplina_id": c["disc_a"], "itens": [faixa(1, "08:00", "09:40")]}, {"disciplina_id": c["disc_b"], "itens": [faixa(2, "10:00", "11:40")]}]}, "teste"
    monkeypatch.setattr(gemini, "gerar", gerar)
    resposta = cliente.post("/ia/grade", headers=c["escola"], json={"mensagens": [{"papel": "usuario", "texto": "Organize para ana@escola.com, ana@escola e a@escola.com"}]})
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["proposta"][0]["disciplina_id"] == c["disc_b"]
    assert corpo["proposta"][0]["professor_nome"] == "Professor B [e-mail omitido]"
    assert len(corpo["recusados"]) == 1 and "Professor " in corpo["recusados"][0]["motivo"]
    assert len(enviados) == 2
    assert all("@" not in texto for texto in enviados)
    assert "@" not in json.dumps(corpo["recusados"])
    db.salvar_ocupacoes(c["prof_a_id"], [])
    aceita = cliente.post("/ia/grade", headers=c["escola"], json={"mensagens": [{"papel": "usuario", "texto": "Organize"}]})
    assert aceita.status_code == 200
    assert aceita.json()["proposta"][0]["professor_nome"] == f"Professor {c['prof_a_id']}"
