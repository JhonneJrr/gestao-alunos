import csv
import io
from datetime import date, timedelta

import pytest

import db


def _cenario():
    d = db.inserir_disciplina("Python", 40)
    ana = db.inserir_aluno("Ana", 20, "1", 0)
    bia = db.inserir_aluno("Bia", 21, "2", 0)
    db.matricular(ana["id"], d["id"])
    db.matricular(bia["id"], d["id"])
    return d, ana, bia


def _chamada(cliente, prof, d, data, presencas):
    return cliente.put(f"/disciplinas/{d['id']}/chamada", json={"data": data, "presencas": presencas}, headers=prof)


def test_chamada_em_aula_existente_e_repetir_atualiza_sem_duplicar(cliente, prof):
    d, ana, bia = _cenario()
    db.inserir_aula(d["id"], "2026-10-01")
    assert _chamada(cliente, prof, d, "2026-10-01", [
        {"aluno_id": ana["id"], "presente": True}, {"aluno_id": bia["id"], "presente": False}]).status_code == 204
    assert _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": bia["id"], "presente": True}]).status_code == 204
    aulas = cliente.get(f"/disciplinas/{d['id']}/aulas", headers=prof).json()
    assert len(aulas) == 1 and aulas[0]["data"] == "2026-10-01"
    dia = cliente.get(f"/disciplinas/{d['id']}/chamada?data=2026-10-01", headers=prof).json()
    assert {p["aluno_id"]: p["presente"] for p in dia} == {ana["id"]: True, bia["id"]: True}
    assert cliente.get(f"/disciplinas/{d['id']}/chamada?data=2026-10-02", headers=prof).json() == []


def test_aluno_inexistente_na_chamada_409_e_nada_gravado(cliente, prof):
    d, ana, _ = _cenario()
    aula = db.inserir_aula(d["id"], "2026-10-01")
    assert _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": ana["id"], "presente": True}]).status_code == 204
    r = _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": ana["id"], "presente": True}, {"aluno_id": 999, "presente": True}])
    assert r.status_code == 409 and r.json() == {"detail": "O aluno 999 não está matriculado nessa disciplina."}
    assert cliente.get(f"/disciplinas/{d['id']}/aulas", headers=prof).json() == [{
        "id": aula["id"], "disciplina_id": d["id"], "data": "2026-10-01",
    }]
    assert db.presencas_do_dia(d["id"], "2026-10-01") == [{"aluno_id": ana["id"], "presente": True}]


def test_disciplina_inexistente_404(cliente, prof):
    d, _, _ = _cenario()
    db.inserir_aula(d["id"], "2026-10-01")
    assert cliente.put("/disciplinas/999/chamada", json={"data": "2026-10-01", "presencas": []}, headers=prof).status_code == 404
    assert _chamada(cliente, prof, d, "2026-10-01", []).status_code == 204
    assert cliente.get("/disciplinas/999/aulas", headers=prof).status_code == 404
    assert cliente.get(f"/disciplinas/{d['id']}/aulas", headers=prof).status_code == 200
    assert cliente.get("/disciplinas/999/frequencia", headers=prof).status_code == 404
    assert cliente.get(f"/disciplinas/{d['id']}/frequencia", headers=prof).status_code == 200


def test_frequencia_da_turma_e_do_aluno(cliente, prof):
    d, ana, bia = _cenario()
    turma = cliente.get(f"/disciplinas/{d['id']}/frequencia", headers=prof).json()
    assert [a["percentual"] for a in turma] == [None, None]  # sem aulas
    for data in ("2026-10-01", "2026-10-02"):
        db.inserir_aula(d["id"], data)
    _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": ana["id"], "presente": True}, {"aluno_id": bia["id"], "presente": True}])
    _chamada(cliente, prof, d, "2026-10-02", [{"aluno_id": ana["id"], "presente": True}, {"aluno_id": bia["id"], "presente": False}])
    turma = {a["nome"]: a["percentual"] for a in cliente.get(f"/disciplinas/{d['id']}/frequencia", headers=prof).json()}
    assert turma == {"Ana": 100, "Bia": 50}
    freq = cliente.get(f"/alunos/{bia['id']}/frequencia", headers=prof).json()
    assert freq[0]["disciplina"]["nome"] == "Python" and freq[0]["percentual"] == 50
    assert cliente.get("/alunos/999/frequencia", headers=prof).status_code == 404


@pytest.mark.parametrize("leitura", ["turma", "aluno", "csv", "dashboard", "situacao", "resumo"])
def test_frequencia_ignora_aulas_sem_chamada_e_canceladas(cliente, prof, semestre, leitura):
    disciplina = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], disciplina["id"])
    avaliacao = db.inserir_avaliacao(disciplina["id"], "P1", 100, periodo_id="p1")
    db.lancar_nota(avaliacao["id"], aluno["id"], 8)
    hoje = date.today()
    db.registrar_chamada(disciplina["id"], hoje, [{"aluno_id": aluno["id"], "presente": True}])
    for dias in (1, 2):
        db.inserir_aula(disciplina["id"], hoje + timedelta(days=dias))
    cancelada = db.inserir_aula(disciplina["id"], hoje + timedelta(days=3))
    db.registrar_chamada(disciplina["id"], cancelada["data"], [{"aluno_id": aluno["id"], "presente": False}])
    db.atualizar_aula(cancelada["id"], status="cancelada")
    rotas = {
        "turma": f"/disciplinas/{disciplina['id']}/frequencia",
        "aluno": f"/alunos/{aluno['id']}/frequencia",
        "csv": f"/disciplinas/{disciplina['id']}/frequencia.csv",
        "dashboard": "/dashboard",
        "situacao": f"/alunos/{aluno['id']}/situacao",
        "resumo": f"/semestres/{semestre['id']}/resumo",
    }
    for aulas, percentual, aprovado in ((1, 100, True), (2, 50, False)):
        if aulas == 2:
            assert _chamada(cliente, prof, disciplina, (hoje + timedelta(days=1)).isoformat(), [
                {"aluno_id": aluno["id"], "presente": False},
            ]).status_code == 204
        resposta = cliente.get(rotas[leitura], headers=prof)
        assert resposta.status_code == 200
        if leitura == "csv":
            linhas = list(csv.reader(io.StringIO(resposta.content.decode("utf-8-sig")), delimiter=";"))
            assert linhas == [
                ["Matrícula", "Nome", "Presenças", "Aulas", "Frequência (%)"],
                ["1", "Ana", "1", str(aulas), f"{percentual}.0"],
            ]
        elif leitura in ("turma", "aluno"):
            assert len(resposta.json()) == 1
            assert resposta.json()[0]["percentual"] == percentual
        elif leitura == "dashboard":
            painel = resposta.json()
            assert painel["frequencia_media"] == percentual
            assert painel["ranking"][0]["frequencia_geral"] == percentual
            assert [a["id"] for a in painel["alunos_em_risco"]] == ([] if aprovado else [aluno["id"]])
        elif leitura == "situacao":
            assert resposta.json() == {"media_geral": 8, "frequencia_geral": percentual, "aprovado": aprovado}
        else:
            assert resposta.json()[0]["frequencia_media"] == percentual
            assert resposta.json()[0]["aprovados"] == (1 if aprovado else 0)
            assert resposta.json()[0]["reprovados"] == (0 if aprovado else 1)


def test_ausencia_sem_registro_conta_como_falta(cliente, prof):
    d, ana, bia = _cenario()
    db.inserir_aula(d["id"], "2026-10-01")
    _chamada(cliente, prof, d, "2026-10-01", [{"aluno_id": ana["id"], "presente": True}])  # Bia nao entrou na chamada
    turma = {a["nome"]: a["percentual"] for a in cliente.get(f"/disciplinas/{d['id']}/frequencia", headers=prof).json()}
    assert turma == {"Ana": 100, "Bia": 0}


def test_permissoes_da_frequencia(cliente, prof, criar_aluno_logado):
    ana, headers_ana = criar_aluno_logado()
    bia = db.inserir_aluno("Bia", 21, "2", 0)
    d = db.inserir_disciplina("Python", 40)
    assert cliente.get(f"/alunos/{ana['id']}/frequencia", headers=headers_ana).status_code == 200
    assert cliente.get(f"/alunos/{bia['id']}/frequencia", headers=headers_ana).status_code == 403
    assert _chamada(cliente, headers_ana, d, "2026-10-01", []).status_code == 403
    db.inserir_aula(d["id"], "2026-10-01")
    assert _chamada(cliente, prof, d, "2026-10-01", []).status_code == 204
