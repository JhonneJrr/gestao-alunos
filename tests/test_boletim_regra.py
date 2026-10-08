import csv
import io
from datetime import date, timedelta

import pytest

import db


@pytest.fixture
def cenario_regra(professor_a, criar_aluno_logado):
    aluno, headers = criar_aluno_logado()
    disciplina_id = professor_a["disciplina"]["id"]
    db.matricular(aluno["id"], disciplina_id)
    db.sincronizar_avaliacoes(disciplina_id)
    avaliacoes = {
        (a["periodo_id"], a["tipo"], a["item_id"]): a
        for a in db.listar_avaliacoes(disciplina_id)
    }
    return aluno, headers, disciplina_id, avaliacoes


def boletim(cliente, aluno, headers):
    resposta = cliente.get(f"/alunos/{aluno['id']}/boletim", headers=headers)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()[0]


def estado(cliente, headers):
    resposta = cliente.get("/portal/estado", headers=headers)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def test_media_por_periodo_com_recuperacao_e_csv_igual_ao_json(cliente, escola, cenario_regra):
    aluno, _, disciplina_id, avaliacoes = cenario_regra
    for chave, valor in (
        (("p1", "obrigatoria", "i1"), 4), (("p1", "obrigatoria", "i2"), 8),
        (("p1", "recuperacao", None), 6),
        (("p2", "obrigatoria", "i1"), 10), (("p2", "obrigatoria", "i2"), 10),
    ):
        db.lancar_nota(avaliacoes[chave]["id"], aluno["id"], valor)
    materia = boletim(cliente, aluno, escola)
    assert materia["disciplina"]["id"] == disciplina_id
    assert materia["media"] == 8.5  # p1: (6 + 8)/2 = 7; p2: 10; ano: 8,5.
    assert materia["situacao"] == "Na média" and materia["parcial"] is False
    resposta = cliente.get(f"/alunos/{aluno['id']}/boletim.csv", headers=escola)
    assert resposta.status_code == 200
    linhas = list(csv.DictReader(io.StringIO(resposta.content.decode("utf-8-sig")), delimiter=";"))
    assert len(linhas) == 7
    assert {float(linha["Média"]) for linha in linhas} == {8.5}
    assert {linha["Situação"] for linha in linhas} == {"Na média"}


def test_aluno_nao_ve_rascunho_nas_notas_nem_na_media_do_boletim_e_estado(cliente, escola, professor_a, cenario_regra):
    aluno, headers, disciplina_id, avaliacoes = cenario_regra
    publicada = avaliacoes[("p1", "obrigatoria", "i1")]
    rascunho = avaliacoes[("p2", "obrigatoria", "i2")]
    db.lancar_nota(publicada["id"], aluno["id"], 4)
    db.lancar_nota(rascunho["id"], aluno["id"], 10)
    db.atualizar_avaliacao_extra(publicada["id"], publicada=True)
    db.atualizar_avaliacao_extra(rascunho["id"], prazo=date.today() + timedelta(days=7))
    equipe = boletim(cliente, aluno, professor_a["headers"])
    proprio = boletim(cliente, aluno, headers)
    assert equipe["media"] == 7 and proprio["media"] == 4
    assert equipe["situacao"] == "Na média" and proprio["situacao"] == "Prova final"
    assert {n["avaliacao"]["id"] for n in equipe["notas"]} == {a["id"] for a in avaliacoes.values()}
    automaticas = [a for a in avaliacoes.values() if a["tipo"] in ("recuperacao", "final")]
    assert {n["avaliacao"]["id"] for n in proprio["notas"]} == {publicada["id"]} | {a["id"] for a in automaticas}
    assert proprio["notas"][0]["valor"] == 4 and proprio["parcial"] is True
    todos = estado(cliente, escola)
    portal = estado(cliente, headers)
    assert portal["regra"] == todos["regra"]
    assert {a["id"] for a in todos["avaliacoes"]} == {a["id"] for a in avaliacoes.values()}
    assert portal["avaliacoes"] == [
        a for a in todos["avaliacoes"] if a["id"] == publicada["id"] or a["tipo"] in ("recuperacao", "final")
    ]
    assert next(a for a in todos["avaliacoes"] if a["id"] == rascunho["id"])["prazo"] == (
        date.today() + timedelta(days=7)
    ).isoformat()
    assert portal["notas"] == [{"aluno_id": aluno["id"], "avaliacao_id": publicada["id"], "valor": 4}]
    assert len(todos["notas"]) == 2
    assert portal["metricas"][0]["disciplinas"][0]["media"] == 4
    assert portal["alunos"][0]["media"] == 4
    assert todos["metricas"][0]["disciplinas"][0]["media"] == 7
    csv_aluno = cliente.get(f"/alunos/{aluno['id']}/boletim.csv", headers=headers)
    assert csv_aluno.status_code == 200
    linhas = list(csv.DictReader(io.StringIO(csv_aluno.content.decode("utf-8-sig")), delimiter=";"))
    assert len(linhas) == 4 and {float(linha["Média"]) for linha in linhas} == {proprio["media"]}
    assert linhas[0]["Avaliação"] == publicada["nome"]


def test_situacao_com_periodos_fechados_frequencia_e_conselho(cliente, escola, cenario_regra):
    aluno, _, disciplina_id, avaliacoes = cenario_regra
    db.lancar_nota(avaliacoes[("p1", "obrigatoria", "i1")]["id"], aluno["id"], 8)
    assert boletim(cliente, aluno, escola)["situacao"] == "Na média"
    regra = db.buscar_regra_avaliacao()
    for periodo in regra["periodos"]:
        periodo["fechado"] = True
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    assert boletim(cliente, aluno, escola)["situacao"] == "Aprovado"
    db.registrar_chamada(disciplina_id, date.today(), [{"aluno_id": aluno["id"], "presente": False}])
    assert boletim(cliente, aluno, escola)["situacao"] == "Abaixo da frequência"
    assert cliente.post(f"/disciplinas/{disciplina_id}/conselho/{aluno['id']}", headers=escola).status_code == 204
    assert boletim(cliente, aluno, escola)["situacao"] == "Aprovado pelo conselho"


def test_conselho_no_estado_respeita_aluno_e_disciplinas_do_professor(cliente, escola, professor_a, professor_b,
                                                                  criar_aluno_logado, cenario_regra):
    aluno, headers, disciplina_id, _ = cenario_regra
    colega, _ = criar_aluno_logado("Bia", "2", "bia@escola.com")
    outra = professor_b["disciplina"]["id"]
    for aluno_id, disc_id in ((colega["id"], disciplina_id), (aluno["id"], outra)):
        db.matricular(aluno_id, disc_id)
    conselhos = [
        {"aluno_id": aluno["id"], "disciplina_id": disciplina_id},
        {"aluno_id": aluno["id"], "disciplina_id": outra},
        {"aluno_id": colega["id"], "disciplina_id": disciplina_id},
    ]
    for conselho in conselhos:
        db.inserir_conselho(**conselho)
    assert estado(cliente, escola)["conselho"] == conselhos
    assert estado(cliente, headers)["conselho"] == conselhos[:2]
    assert estado(cliente, professor_a["headers"])["conselho"] == [conselhos[0], conselhos[2]]
    assert estado(cliente, professor_b["headers"])["conselho"] == [conselhos[1]]


def test_dashboard_e_risco_usam_media_min_e_freq_min_gravadas(cliente, escola, cenario_regra):
    aluno, _, disciplina_id, avaliacoes = cenario_regra
    db.lancar_nota(avaliacoes[("p1", "obrigatoria", "i1")]["id"], aluno["id"], 7)
    for i in range(4):
        db.registrar_chamada(disciplina_id, date.today() - timedelta(days=i), [
            {"aluno_id": aluno["id"], "presente": i < 3},
        ])
    regra = db.buscar_regra_avaliacao()
    regra["mediaMin"] = 8
    db.gravar_regra_avaliacao(regra)
    resposta = cliente.get("/dashboard", headers=escola)
    assert resposta.status_code == 200
    painel = resposta.json()
    assert painel["media_turma"] == 7 and painel["frequencia_media"] == 75
    assert [a["id"] for a in painel["ranking"]] == [aluno["id"]]
    assert [a["id"] for a in painel["alunos_em_risco"]] == [aluno["id"]]
    regra["mediaMin"] = 6
    db.gravar_regra_avaliacao(regra)
    painel = cliente.get("/dashboard", headers=escola).json()
    assert painel["ranking"][0]["media_geral"] == 7 and painel["alunos_em_risco"] == []
    regra["freqMin"] = 80
    db.gravar_regra_avaliacao(regra)
    assert [a["id"] for a in cliente.get("/dashboard", headers=escola).json()["alunos_em_risco"]] == [aluno["id"]]
    assert boletim(cliente, aluno, escola)["situacao"] == "Abaixo da frequência"


def test_notas_so_em_recuperacao_e_final_nao_dividem_por_zero(cliente, escola, cenario_regra):
    aluno, _, _, avaliacoes = cenario_regra
    normal = avaliacoes[("p1", "obrigatoria", "i1")]
    db.lancar_nota(normal["id"], aluno["id"], 4)
    db.lancar_nota(avaliacoes[("p1", "recuperacao", None)]["id"], aluno["id"], 8)
    db.lancar_nota(avaliacoes[("final", "final", None)]["id"], aluno["id"], 10)
    assert boletim(cliente, aluno, escola)["media"] == 8
    db.apagar_nota(normal["id"], aluno["id"])
    materia = boletim(cliente, aluno, escola)
    assert materia["media"] is None and materia["situacao"] == "Sem nota"
    assert cliente.get(f"/alunos/{aluno['id']}", headers=escola).json()["media"] == 0
    painel = cliente.get("/dashboard", headers=escola).json()
    assert painel["total_alunos"] == 1 and painel["ranking"] == []
    assert estado(cliente, escola)["metricas"][0]["media_geral"] is None


def test_boletim_usa_recuperacao_media_e_final_conforme_regra_gravada(cliente, escola, cenario_regra):
    aluno, _, _, avaliacoes = cenario_regra
    db.lancar_nota(avaliacoes[("p1", "obrigatoria", "i1")]["id"], aluno["id"], 4)
    db.lancar_nota(avaliacoes[("p1", "obrigatoria", "i2")]["id"], aluno["id"], 8)
    db.lancar_nota(avaliacoes[("p1", "recuperacao", None)]["id"], aluno["id"], 7)
    assert boletim(cliente, aluno, escola)["media"] == 7.5
    regra = db.buscar_regra_avaliacao()
    regra["recuperacao"]["modo"] = "media"
    regra["mediaMin"] = 8
    db.gravar_regra_avaliacao(regra)
    assert boletim(cliente, aluno, escola)["media"] == 7
    db.lancar_nota(avaliacoes[("final", "final", None)]["id"], aluno["id"], 9)
    materia = boletim(cliente, aluno, escola)
    assert materia["media"] == 8 and materia["situacao"] == "Na média"
    assert estado(cliente, escola)["metricas"][0]["media_geral"] == 8


def test_pendentes_incluem_nota_faltante_e_excluem_periodo_e_semestre_fechados(cliente, escola, cenario_regra):
    aluno, _, disciplina_id, avaliacoes = cenario_regra
    colega = db.inserir_aluno("Bia", 20, "2")
    db.matricular(colega["id"], disciplina_id)
    p1 = avaliacoes[("p1", "obrigatoria", "i1")]
    db.lancar_nota(p1["id"], aluno["id"], 8)
    resposta = cliente.get("/avaliacoes/pendentes", headers=escola)
    assert resposta.status_code == 200
    ids = {p["avaliacao"]["id"] for p in resposta.json()}
    assert p1["id"] in ids and len(ids) == 6
    db.lancar_nota(p1["id"], colega["id"], 6)
    ids = {p["avaliacao"]["id"] for p in cliente.get("/avaliacoes/pendentes", headers=escola).json()}
    assert p1["id"] not in ids and avaliacoes[("p2", "obrigatoria", "i1")]["id"] in ids
    regra = db.buscar_regra_avaliacao()
    regra["periodos"][0]["fechado"] = True
    db.gravar_regra_avaliacao(regra)
    ids = {p["avaliacao"]["id"] for p in cliente.get("/avaliacoes/pendentes", headers=escola).json()}
    assert ids == {a["id"] for a in avaliacoes.values() if a["periodo_id"] == "p2"}
    db.encerrar_semestre(db.semestre_ativo()["id"])
    assert cliente.get("/avaliacoes/pendentes", headers=escola).json() == []


def test_estado_sincroniza_so_semestre_aberto(cliente, escola, cenario_regra):
    _, _, disciplina_id, avaliacoes = cenario_regra
    faltante = avaliacoes[("p2", "obrigatoria", "i2")]
    db.executar("DELETE FROM avaliacoes WHERE id = %s", (faltante["id"],))
    portal = estado(cliente, escola)
    assert len(portal["avaliacoes"]) == 7
    recriada = next(a for a in portal["avaliacoes"] if a["periodo_id"] == "p2" and a["item_id"] == "i2")
    assert recriada["disciplina_id"] == disciplina_id
    db.encerrar_semestre(db.semestre_ativo()["id"])
    db.executar("DELETE FROM avaliacoes WHERE id = %s", (recriada["id"],))
    portal = estado(cliente, escola)
    assert len(portal["avaliacoes"]) == 6 and len(db.listar_avaliacoes(disciplina_id)) == 6
