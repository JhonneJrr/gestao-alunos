from copy import deepcopy
from datetime import timedelta
from pathlib import Path

import pytest

import db


def test_migracao_idempotente_com_dados(semestre):
    disciplina = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1")
    db.matricular(aluno["id"], disciplina["id"])
    avaliacao = db.inserir_avaliacao(disciplina["id"], "Antiga", 40)
    db.lancar_nota(avaliacao["id"], aluno["id"], 8)
    sql = Path(__file__).resolve().parents[1].joinpath("esquema.sql").read_text(encoding="utf-8")
    for _ in range(2):
        db.executar(sql)
        db.criar_tabelas()
    assert db.buscar_avaliacao(avaliacao["id"]) == {
        **avaliacao, "periodo_id": None, "tipo": "extra", "item_id": None, "publicada": False, "prazo": None,
    }
    assert db.consultar("SELECT valor FROM notas WHERE avaliacao_id = %s", (avaliacao["id"],), um=True)["valor"] == 8
    nova = db.executar_retornando("INSERT INTO avaliacoes (disciplina_id, nome, peso) VALUES (%s, %s, %s) RETURNING *", (disciplina["id"], "Zero", 0))
    assert nova["peso"] == 0
    fracao = db.inserir_avaliacao(disciplina["id"], "Fracionada", 1.25)
    assert fracao["peso"] == 1.25


def test_padrao_e_permissoes(cliente, escola, professor_a, criar_aluno_logado, semestre):
    _, aluno = criar_aluno_logado()
    for headers in (escola, professor_a["headers"], aluno):
        resposta = cliente.get("/regra-avaliacao", headers=headers)
        assert resposta.status_code == 200
        regra = resposta.json()
        meio = semestre["inicio"] + (semestre["fim"] - semestre["inicio"]) // 2
        assert regra["periodos"] == [
            {"id": "p1", "nome": "1º semestre", "inicio": semestre["inicio"].isoformat(), "fim": meio.isoformat(), "fechado": False},
            {"id": "p2", "nome": "2º semestre", "inicio": (meio + timedelta(days=1)).isoformat(), "fim": semestre["fim"].isoformat(), "fechado": False},
        ]
        assert regra["itens"] == [{"id": "i1", "nome": "P1", "tipo": "Prova", "peso": 1}, {"id": "i2", "nome": "P2", "tipo": "Prova", "peso": 1}]
        assert regra["extras"] == {"permitido": True, "max": 2, "peso": 1}
        assert regra["participacao"] == {"ativo": False, "peso": 1}
        assert regra["recuperacao"] == {"ativo": True, "modo": "menor"}
        assert regra["final"] == {"ativo": True}
        assert (regra["tipo"], regra["arred"], regra["mediaMin"], regra["freqMin"], regra["conselho"]) == ("Semestre", "0,1", 6, 75, True)
    for headers in (professor_a["headers"], aluno):
        assert cliente.put("/regra-avaliacao", json=regra, headers=headers).status_code == 403
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).json() == regra
    assert cliente.get("/regra-avaliacao").status_code == 401


@pytest.mark.parametrize("caso", [
    "sem_periodo", "cinco_periodos", "periodo_repetido", "datas", "data_invalida", "sobreposicao", "ordem",
    "sem_item", "item_repetido", "nome_vazio", "nome_repetido", "tipo", "peso",
    "max_negativo", "max_alto", "max_fracao", "peso_extra", "peso_participacao",
    "modo", "arred", "media_negativa", "media_alta", "freq_negativa", "freq_alta",
])
def test_validacoes_do_put(cliente, escola, caso):
    regra = cliente.get("/regra-avaliacao", headers=escola).json()
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    invalida = deepcopy(regra)
    if caso == "sem_periodo":
        invalida["periodos"] = []
    elif caso == "cinco_periodos":
        invalida["periodos"] *= 3
    elif caso == "periodo_repetido":
        invalida["periodos"][1]["id"] = "p1"
    elif caso == "datas":
        invalida["periodos"][0]["fim"] = invalida["periodos"][0]["inicio"]
    elif caso == "data_invalida":
        invalida["periodos"][0]["inicio"] = "data inválida"
    elif caso == "sobreposicao":
        invalida["periodos"][1]["inicio"] = invalida["periodos"][0]["fim"]
    elif caso == "ordem":
        invalida["periodos"].reverse()
    elif caso == "sem_item":
        invalida["itens"] = []
    elif caso == "item_repetido":
        invalida["itens"][1]["id"] = "i1"
    elif caso == "nome_vazio":
        invalida["itens"][0]["nome"] = "  "
    elif caso == "nome_repetido":
        invalida["itens"][1]["nome"] = "p1"
    elif caso == "tipo":
        invalida["itens"][0]["tipo"] = "Extra"
    elif caso == "peso":
        invalida["itens"][0]["peso"] = 0
    elif caso.startswith("max_"):
        invalida["extras"]["max"] = {"max_negativo": -1, "max_alto": 6, "max_fracao": 1.5}[caso]
    elif caso == "peso_extra":
        invalida["extras"]["peso"] = 0
    elif caso == "peso_participacao":
        invalida["participacao"]["peso"] = 0
    elif caso == "modo":
        invalida["recuperacao"]["modo"] = "outro"
    elif caso == "arred":
        invalida["arred"] = "0,2"
    elif caso.startswith("media_"):
        invalida["mediaMin"] = -1 if caso == "media_negativa" else 11
    else:
        invalida["freqMin"] = -1 if caso == "freq_negativa" else 101
    resposta = cliente.put("/regra-avaliacao", json=invalida, headers=escola)
    assert resposta.status_code == 422
    assert resposta.json()["detail"][0]["type"] == "regra_invalida"
    if caso == "data_invalida":
        assert resposta.json()["detail"][0]["msg"] == "Regra de avaliação inválida: confira os campos obrigatórios, tipos e datas."
    assert cliente.get("/regra-avaliacao", headers=escola).json() == regra


@pytest.mark.parametrize("maximo,media,frequencia,arred,modo", [
    (0, 0, 0, "0,5", "media"), (5, 10, 100, "inteiro", "menor"),
])
def test_put_aceita_limites_e_pesos_fracionados(cliente, escola, maximo, media, frequencia, arred, modo):
    regra = cliente.get("/regra-avaliacao", headers=escola).json()
    regra["extras"].update(max=maximo, peso=0.25)
    regra["participacao"]["peso"] = 1.5
    regra["itens"][0].update(tipo="Trabalho", peso=150)
    regra.update(mediaMin=media, freqMin=frequencia, arred=arred)
    regra["recuperacao"]["modo"] = modo
    resposta = cliente.put("/regra-avaliacao", json=regra, headers=escola)
    assert resposta.status_code == 200 and resposta.json() == regra
    assert db.consultar("SELECT COUNT(*) AS n FROM regra_avaliacao", um=True)["n"] == 1


@pytest.mark.parametrize("remover,mensagem", [
    ("periodo", "Período já tem notas: não dá para reduzir a quantidade de períodos."),
    ("item", "Item já tem notas: não dá para remover."),
    ("final", None),
])
def test_remocao_com_nota_409_sem_nota_permitida(cliente, escola, professor_a, remover, mensagem):
    disciplina = professor_a["disciplina"]["id"]
    aluno = db.inserir_aluno("Ana", 20, "1")
    db.matricular(aluno["id"], disciplina)
    avaliacoes = cliente.get(f"/disciplinas/{disciplina}/avaliacoes", headers=escola).json()
    obrigatoria = next(a for a in avaliacoes if a["tipo"] == "obrigatoria" and a["periodo_id"] == "p1")
    assert cliente.put(f"/avaliacoes/{obrigatoria['id']}/notas/{aluno['id']}", json={"valor": 6}, headers=escola).status_code == 204
    alvo = next(a for a in avaliacoes if a["tipo"] == "final") if remover == "final" else obrigatoria
    assert cliente.put(f"/avaliacoes/{alvo['id']}/notas/{aluno['id']}", json={"valor": 7}, headers=escola).status_code == 204
    regra = cliente.get("/regra-avaliacao", headers=escola).json()
    alterada = deepcopy(regra)
    if remover == "periodo":
        alterada["periodos"] = alterada["periodos"][1:]
    elif remover == "item":
        alterada["itens"] = alterada["itens"][1:]
    else:
        alterada["final"]["ativo"] = False
    resposta = cliente.put("/regra-avaliacao", json=alterada, headers=escola)
    assert resposta.status_code == 409
    if mensagem:
        assert resposta.json()["detail"] == mensagem
    assert cliente.get("/regra-avaliacao", headers=escola).json() == regra
    assert cliente.delete(f"/avaliacoes/{alvo['id']}/notas/{aluno['id']}", headers=escola).status_code == 204
    assert cliente.put("/regra-avaliacao", json=alterada, headers=escola).status_code == 200
    assert db.buscar_avaliacao(alvo["id"]) is None


def test_semestre_encerrado_preserva_historico(cliente, escola, professor_a, semestre):
    disciplina = professor_a["disciplina"]["id"]
    rota = f"/disciplinas/{disciplina}/avaliacoes"
    antes = cliente.get(rota, headers=escola).json()
    aluno = db.inserir_aluno("Ana", 20, "1")
    db.matricular(aluno["id"], disciplina)
    alvo = next(a for a in antes if a["tipo"] == "obrigatoria")
    assert cliente.put(f"/avaliacoes/{alvo['id']}/notas/{aluno['id']}", json={"valor": 8}, headers=escola).status_code == 204
    regra = cliente.get("/regra-avaliacao", headers=escola).json()
    assert cliente.post(f"/semestres/{semestre['id']}/encerrar", headers=escola).status_code == 200
    regra["itens"] = regra["itens"][1:]
    regra["periodos"] = regra["periodos"][1:]
    assert cliente.put("/regra-avaliacao", json=regra, headers=escola).status_code == 200
    assert cliente.get(rota, headers=escola).json() == antes
    for metodo, url, corpo in (
        ("POST", rota, {"nome": "Extra", "periodo_id": "p2"}),
        ("PATCH", f"/avaliacoes/{alvo['id']}", {"publicada": True}),
        ("DELETE", f"/avaliacoes/{alvo['id']}", None),
        ("POST", rota + "/publicar", None),
        ("PUT", f"/avaliacoes/{alvo['id']}/notas/{aluno['id']}", {"valor": 9}),
        ("DELETE", f"/avaliacoes/{alvo['id']}/notas/{aluno['id']}", None),
    ):
        resposta = cliente.request(metodo, url, headers=escola, **({"json": corpo} if corpo else {}))
        assert resposta.status_code == 409 and resposta.json()["detail"] == "Semestre encerrado"
    assert cliente.get(rota, headers=escola).json() == antes
