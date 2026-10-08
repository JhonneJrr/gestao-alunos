from datetime import date, timedelta

import pytest
from psycopg2.errors import CheckViolation, UniqueViolation

import auth
import db


@pytest.fixture
def turmas():
    return [db.inserir_turma(nome) for nome in ("1º A", "2º A", "3º A")]


def test_r1_criar_aluno_matricula_so_na_turma_e_no_semestre_ativo(cliente, escola, semestre, turmas):
    a, b, _ = turmas
    antiga = db.inserir_disciplina("Antiga", 40, turma_id=a["id"])
    db.encerrar_semestre(semestre["id"])
    db.inserir_semestre("Atual", date.today(), date.today() + timedelta(days=180))
    primeira = db.inserir_disciplina("Python", 40, turma_id=a["id"])
    segunda = db.inserir_disciplina("Banco", 40, turma_id=a["id"])
    outra = db.inserir_disciplina("Redes", 40, turma_id=b["id"])
    livre = db.inserir_disciplina("Livre", 40)
    r = cliente.post("/alunos", headers=escola, json={
        "nome": "Ana", "idade": 20, "matricula": "1", "turma_id": a["id"],
    })
    assert r.status_code == 201
    aluno = r.json()
    assert (aluno["turma_id"], aluno["turma_nome"]) == (a["id"], "1º A")
    assert [d["id"] for d in db.disciplinas_do_aluno(aluno["id"])] == [primeira["id"], segunda["id"]]
    for disciplina in (antiga, outra, livre):
        assert not db.aluno_matriculado(aluno["id"], disciplina["id"])
    sem = cliente.post("/alunos", headers=escola, json={"nome": "Bia", "idade": 20, "matricula": "2"})
    assert sem.status_code == 201
    assert (sem.json()["turma_id"], sem.json()["turma_nome"]) == (None, None)
    assert db.disciplinas_do_aluno(sem.json()["id"]) == []
    de_b = db.inserir_aluno("Caio", 20, "3", turma_id=b["id"])
    assert [d["id"] for d in db.disciplinas_do_aluno(de_b["id"])] == [outra["id"]]
    assert not db.aluno_matriculado(de_b["id"], primeira["id"])


def test_r1_sem_semestre_ativo_cria_aluno_sem_matricula(semestre, turmas):
    a = turmas[0]
    disciplina = db.inserir_disciplina("Python", 40, turma_id=a["id"])
    antes = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    assert db.aluno_matriculado(antes["id"], disciplina["id"])
    db.encerrar_semestre(semestre["id"])
    depois = db.inserir_aluno("Bia", 20, "2", turma_id=a["id"])
    assert depois["turma_id"] == a["id"]
    assert db.disciplinas_do_aluno(depois["id"]) == []


@pytest.mark.parametrize("limpar", [False, True])
def test_r2_troca_ou_limpa_turma_preserva_historico_e_excecoes(cliente, escola, semestre, turmas, limpar):
    a, b, c = turmas
    antiga = db.inserir_disciplina("Encerrada", 40, turma_id=a["id"])
    aluno = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    db.encerrar_semestre(semestre["id"])
    db.inserir_semestre("Atual", date.today(), date.today() + timedelta(days=180))
    nota = db.inserir_disciplina("Com nota", 40, turma_id=a["id"])
    presenca = db.inserir_disciplina("Com falta", 40, turma_id=a["id"])
    sem_historico = db.inserir_disciplina("Sem historico", 40, turma_id=a["id"])
    nova = db.inserir_disciplina("Nova", 40, turma_id=b["id"])
    individual = db.inserir_disciplina("Individual", 40, turma_id=c["id"])
    livre = db.inserir_disciplina("Livre", 40)
    db.matricular(aluno["id"], individual["id"])
    db.matricular(aluno["id"], livre["id"])
    avaliacao = db.inserir_avaliacao(nota["id"], "P1", 100)
    db.lancar_nota(avaliacao["id"], aluno["id"], 0)
    aula = db.inserir_aula(presenca["id"], date.today())
    db.registrar_chamada(presenca["id"], aula["data"], [{"aluno_id": aluno["id"], "presente": False}])
    assert db.aluno_matriculado(aluno["id"], sem_historico["id"])
    if not limpar:
        db.matricular(aluno["id"], nova["id"])  # R2 tambem aceita matricula que ja existia.
    destino = None if limpar else b["id"]
    resposta = cliente.patch(f"/alunos/{aluno['id']}", headers=escola, json={"turma_id": destino})
    assert resposta.status_code == 200
    assert (resposta.json()["turma_id"], resposta.json()["turma_nome"]) == (destino, None if limpar else "2º A")
    assert resposta.json()["matriculas_mantidas"] == [
        {"disciplina_id": nota["id"], "disciplina_nome": "Com nota"},
        {"disciplina_id": presenca["id"], "disciplina_nome": "Com falta"},
    ]
    esperadas = [antiga, nota, presenca, individual, livre] if limpar else [antiga, nota, presenca, nova, individual, livre]
    assert [d["id"] for d in db.disciplinas_do_aluno(aluno["id"])] == [d["id"] for d in esperadas]
    assert not db.aluno_matriculado(aluno["id"], sem_historico["id"])
    assert db.buscar_aluno(aluno["id"])["media"] == 0
    assert db.consultar("SELECT valor FROM notas WHERE aluno_id = %s", (aluno["id"],)) == [{"valor": 0}]
    assert db.consultar("SELECT presente FROM presencas WHERE aluno_id = %s", (aluno["id"],)) == [{"presente": False}]


@pytest.mark.parametrize("informar_turma", [False, True])
def test_r2_turma_igual_ou_omitida_nao_refaz_matriculas(cliente, escola, turmas, informar_turma):
    a = turmas[0]
    d = db.inserir_disciplina("Python", 40, turma_id=a["id"])
    aluno = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    assert db.aluno_matriculado(aluno["id"], d["id"])
    db.desmatricular(aluno["id"], d["id"])
    dados = {"idade": 22}
    if informar_turma:
        dados["turma_id"] = a["id"]
    resposta = cliente.patch(f"/alunos/{aluno['id']}", headers=escola, json=dados)
    assert resposta.status_code == 200 and resposta.json()["idade"] == 22
    assert resposta.json()["turma_id"] == a["id"]
    assert resposta.json()["matriculas_mantidas"] == []
    assert not db.aluno_matriculado(aluno["id"], d["id"])


def test_r3_criar_disciplina_matricula_so_alunos_da_turma(cliente, escola, turmas):
    a, b, _ = turmas
    ana = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    bia = db.inserir_aluno("Bia", 20, "2", turma_id=a["id"])
    db.inserir_aluno("Caio", 20, "3", turma_id=b["id"])
    db.inserir_aluno("Davi", 20, "4")
    criada = cliente.post("/disciplinas", headers=escola, json={"nome": "Python", "carga_horaria": 40, "turma_id": a["id"]})
    assert criada.status_code == 201
    assert [al["id"] for al in db.alunos_da_disciplina(criada.json()["id"])] == [ana["id"], bia["id"]]
    livre = cliente.post("/disciplinas", headers=escola, json={"nome": "Livre", "carga_horaria": 40})
    assert livre.status_code == 201
    assert db.alunos_da_disciplina(livre.json()["id"]) == []


def test_r4_trocar_turma_preserva_historico_so_na_disciplina(cliente, escola, turmas):
    a, b, c = turmas
    nota = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    falta = db.inserir_aluno("Bia", 20, "2", turma_id=a["id"])
    sem = db.inserir_aluno("Caio", 20, "3", turma_id=a["id"])
    novo = db.inserir_aluno("Davi", 20, "4", turma_id=b["id"])
    novo_2 = db.inserir_aluno("Eva", 20, "5", turma_id=b["id"])
    individual = db.inserir_aluno("Fabio", 20, "6", turma_id=c["id"])
    fora = db.inserir_aluno("Gabi", 20, "7")
    d = db.inserir_disciplina("Python", 40, turma_id=a["id"])
    outra = db.inserir_disciplina("Outra", 40, turma_id=a["id"])
    av = db.inserir_avaliacao(d["id"], "P1", 100)
    db.lancar_nota(av["id"], nota["id"], 0)
    av_outra = db.inserir_avaliacao(outra["id"], "P1", 100)
    db.lancar_nota(av_outra["id"], sem["id"], 8)
    db.registrar_chamada(d["id"], date.today(), [{"aluno_id": falta["id"], "presente": False}])
    db.matricular(individual["id"], d["id"])
    db.matricular(novo["id"], d["id"])
    assert [al["id"] for al in db.alunos_da_disciplina(d["id"])] == [nota["id"], falta["id"], sem["id"], novo["id"], individual["id"]]
    resposta = cliente.patch(f"/disciplinas/{d['id']}", headers=escola, json={"turma_id": b["id"]})
    assert resposta.status_code == 200 and resposta.json()["turma_nome"] == "2º A"
    assert [al["id"] for al in db.alunos_da_disciplina(d["id"])] == [nota["id"], falta["id"], novo["id"], novo_2["id"], individual["id"]]
    assert not db.aluno_matriculado(sem["id"], d["id"])
    assert not db.aluno_matriculado(fora["id"], d["id"])
    assert [al["id"] for al in db.alunos_da_disciplina(outra["id"])] == [nota["id"], falta["id"], sem["id"]]
    assert db.buscar_aluno(sem["id"])["turma_id"] == a["id"]


@pytest.mark.parametrize("mudanca", ["igual", "ausente", "nulo"])
def test_r4_turma_igual_omitida_ou_nula_preserva_matriculas(cliente, escola, turmas, mudanca):
    a, b, _ = turmas
    ana = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    bia = db.inserir_aluno("Bia", 20, "2", turma_id=a["id"])
    fora = db.inserir_aluno("Caio", 20, "3", turma_id=b["id"])
    d = db.inserir_disciplina("Python", 40, turma_id=a["id"])
    assert db.aluno_matriculado(ana["id"], d["id"])
    db.desmatricular(ana["id"], d["id"])
    db.matricular(fora["id"], d["id"])
    campos = {"nome": "Python 2"}
    if mudanca != "ausente":
        campos["turma_id"] = None if mudanca == "nulo" else a["id"]
    r = cliente.patch(f"/disciplinas/{d['id']}", headers=escola, json=campos)
    assert r.status_code == 200 and r.json()["nome"] == "Python 2"
    assert r.json()["turma_id"] == (None if mudanca == "nulo" else a["id"])
    assert [al["id"] for al in db.alunos_da_disciplina(d["id"])] == [bia["id"], fora["id"]]
    assert not db.aluno_matriculado(ana["id"], d["id"])


def test_r4_disciplina_sem_turma_passando_a_ter_turma_matricula_alunos(cliente, escola, turmas):
    a, b, _ = turmas
    ana = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    db.inserir_aluno("Bia", 20, "2", turma_id=b["id"])
    d = db.inserir_disciplina("Python", 40)
    assert db.alunos_da_disciplina(d["id"]) == []
    resposta = cliente.patch(f"/disciplinas/{d['id']}", headers=escola, json={"turma_id": a["id"]})
    assert resposta.status_code == 200
    assert [al["id"] for al in db.alunos_da_disciplina(d["id"])] == [ana["id"]]


def test_r4_banco_nao_altera_matriculas_de_semestre_encerrado(semestre, turmas):
    a, b, _ = turmas
    ana = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    bia = db.inserir_aluno("Bia", 20, "2", turma_id=b["id"])
    antiga = db.inserir_disciplina("Antiga", 40, turma_id=a["id"])
    assert db.aluno_matriculado(ana["id"], antiga["id"])
    db.encerrar_semestre(semestre["id"])
    db.inserir_semestre("Atual", date.today(), date.today() + timedelta(days=180))
    atual = db.inserir_disciplina("Atual", 40, turma_id=a["id"])
    db.atualizar_disciplina(antiga["id"], turma_id=b["id"])
    db.atualizar_disciplina(atual["id"], turma_id=b["id"])
    assert [al["id"] for al in db.alunos_da_disciplina(antiga["id"])] == [ana["id"]]
    assert not db.aluno_matriculado(bia["id"], antiga["id"])
    assert [al["id"] for al in db.alunos_da_disciplina(atual["id"])] == [bia["id"]]
    assert not db.aluno_matriculado(ana["id"], atual["id"])


def test_r5_excecao_individual_independe_da_turma_e_e_idempotente(cliente, escola, turmas):
    a, b, _ = turmas
    aluno = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    d = db.inserir_disciplina("Redes", 40, turma_id=b["id"])
    url = f"/alunos/{aluno['id']}/matricular/{d['id']}"
    assert not db.aluno_matriculado(aluno["id"], d["id"])
    for tentativa in range(2):
        assert cliente.post(url, headers=escola).status_code == 201
        if tentativa == 0:
            # A segunda criação só é permitida após remover a matrícula anterior.
            assert cliente.delete(url, headers=escola).status_code == 204
    assert [al["id"] for al in db.alunos_da_disciplina(d["id"])] == [aluno["id"]]
    assert db.buscar_aluno(aluno["id"])["turma_id"] == a["id"]
    assert cliente.delete(url, headers=escola).status_code == 204
    assert not db.aluno_matriculado(aluno["id"], d["id"])
    assert cliente.delete(url, headers=escola).status_code == 404


@pytest.mark.parametrize("historico", ["nota", "presenca"])
def test_r5_historico_impede_desmatricula_individual(cliente, escola, turmas, historico):
    a = turmas[0]
    aluno = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    com = db.inserir_disciplina("Com historico", 40, turma_id=a["id"])
    sem = db.inserir_disciplina("Sem historico", 40, turma_id=a["id"])
    if historico == "nota":
        av = db.inserir_avaliacao(com["id"], "P1", 100)
        db.lancar_nota(av["id"], aluno["id"], 0)
    else:
        db.registrar_chamada(com["id"], date.today(), [{"aluno_id": aluno["id"], "presente": False}])
    r = cliente.delete(f"/alunos/{aluno['id']}/matricular/{com['id']}", headers=escola)
    assert r.status_code == 409 and r.json() == {"detail": "aluno já tem notas ou frequência"}
    assert db.aluno_matriculado(aluno["id"], com["id"])
    assert cliente.delete(f"/alunos/{aluno['id']}/matricular/{sem['id']}", headers=escola).status_code == 204
    assert not db.aluno_matriculado(aluno["id"], sem["id"])


def test_r5_semestre_encerrado_recusa_matricular_e_desmatricular(cliente, escola, semestre, turmas):
    a = turmas[0]
    d = db.inserir_disciplina("Python", 40, turma_id=a["id"])
    aluno = db.inserir_aluno("Ana", 20, "1")
    fora = db.inserir_aluno("Bia", 20, "2")
    url = f"/alunos/{aluno['id']}/matricular/{d['id']}"
    assert cliente.post(url, headers=escola).status_code == 201
    assert cliente.delete(url, headers=escola).status_code == 204
    assert cliente.post(url, headers=escola).status_code == 201
    db.encerrar_semestre(semestre["id"])
    assert cliente.delete(url, headers=escola).status_code == 409
    assert cliente.post(f"/alunos/{fora['id']}/matricular/{d['id']}", headers=escola).status_code == 409
    assert db.aluno_matriculado(aluno["id"], d["id"])
    assert not db.aluno_matriculado(fora["id"], d["id"])


def test_aluno_turma_inexistente_422_sem_alteracoes(cliente, escola, turmas):
    a = turmas[0]
    dados = {"nome": "Ana", "idade": 20, "matricula": "1", "turma_id": 999}
    resposta = cliente.post("/alunos", headers=escola, json=dados)
    assert resposta.status_code == 422 and resposta.json() == {"detail": "turma_id não encontrada"}
    assert db.listar_alunos()["total"] == 0
    dados["turma_id"] = a["id"]
    criada = cliente.post("/alunos", headers=escola, json=dados)
    assert criada.status_code == 201 and criada.json()["turma_id"] == a["id"]
    aluno = db.buscar_aluno(criada.json()["id"])
    url = f"/alunos/{aluno['id']}"
    invalida = cliente.patch(url, headers=escola, json={"nome": "Mudou", "turma_id": 999})
    assert invalida.status_code == 422 and invalida.json() == {"detail": "turma_id não encontrada"}
    assert db.buscar_aluno(aluno["id"]) == aluno
    valida = cliente.patch(url, headers=escola, json={"nome": "Mudou", "turma_id": None})
    assert valida.status_code == 200 and valida.json()["nome"] == "Mudou"
    assert (valida.json()["turma_id"], valida.json()["turma_nome"]) == (None, None)


def test_campos_de_turma_nas_leituras_e_portal_por_perfil(cliente, escola, professor_a, professor_b, turmas):
    a, b, _ = turmas
    db.atualizar_disciplina(professor_a["disciplina"]["id"], turma_id=a["id"])
    db.atualizar_disciplina(professor_b["disciplina"]["id"], turma_id=b["id"])
    ana = db.inserir_aluno("Ana", 20, "1", email="ana@escola.com", senha_hash=auth.gerar_hash("senha123"), turma_id=a["id"])
    bia = db.inserir_aluno("Bia", 20, "2", turma_id=b["id"])
    livre = db.inserir_aluno("Livre", 20, "3")
    usuario = db.buscar_usuario_por_email("ana@escola.com")
    headers_aluno = {"Authorization": f"Bearer {auth.criar_token(usuario)}"}
    esperados = {
        ana["id"]: (a["id"], "1º A"), bia["id"]: (b["id"], "2º A"), livre["id"]: (None, None),
    }
    for headers, ids in ((escola, [ana["id"], bia["id"], livre["id"]]),
                         (professor_a["headers"], [ana["id"]]), (professor_b["headers"], [bia["id"]])):
        lista = cliente.get("/alunos", headers=headers)
        assert lista.status_code == 200 and lista.json()["total"] == len(ids)
        assert [(al["id"], al["turma_id"], al["turma_nome"]) for al in lista.json()["itens"]] == [
            (aluno_id, *esperados[aluno_id]) for aluno_id in ids
        ]
    for headers, ids in ((escola, [ana["id"], bia["id"], livre["id"]]),
                         (professor_a["headers"], [ana["id"]]), (professor_b["headers"], [bia["id"]]),
                         (headers_aluno, [ana["id"]])):
        portal = cliente.get("/portal/estado", headers=headers)
        assert portal.status_code == 200
        assert [(al["id"], al["turma_id"], al["turma_nome"]) for al in portal.json()["alunos"]] == [
            (aluno_id, *esperados[aluno_id]) for aluno_id in ids
        ]
    for headers in (escola, professor_a["headers"], headers_aluno):
        resposta = cliente.get(f"/alunos/{ana['id']}", headers=headers)
        assert resposta.status_code == 200
        assert (resposta.json()["turma_id"], resposta.json()["turma_nome"]) == (a["id"], "1º A")
    for headers in (escola, professor_a["headers"]):
        resposta = cliente.get(f"/disciplinas/{professor_a['disciplina']['id']}/alunos", headers=headers)
        assert resposta.status_code == 200
        assert [(al["id"], al["turma_id"], al["turma_nome"]) for al in resposta.json()] == [(ana["id"], a["id"], "1º A")]
    assert cliente.get(f"/alunos/{bia['id']}", headers=headers_aluno).status_code == 403


def test_migracao_idempotente_nao_atribui_turma_nem_matricula_a_legados(turmas):
    a = turmas[0]
    disciplina = db.inserir_disciplina("Python", 40, turma_id=a["id"])
    db.executar("ALTER TABLE alunos DROP COLUMN turma_id")
    legado = db.executar_retornando("INSERT INTO alunos (nome, matricula) VALUES ('Legado', '1') RETURNING id")
    db.criar_tabelas()
    assert (db.buscar_aluno(legado["id"])["turma_id"], db.buscar_aluno(legado["id"])["turma_nome"]) == (None, None)
    assert db.disciplinas_do_aluno(legado["id"]) == []
    novo = db.inserir_aluno("Novo", 20, "2", turma_id=a["id"])
    db.criar_tabelas()
    db.criar_tabelas()
    assert db.buscar_aluno(novo["id"]) == novo
    assert [al["id"] for al in db.alunos_da_disciplina(disciplina["id"])] == [novo["id"]]
    assert db.disciplinas_do_aluno(legado["id"]) == []
    db.executar("DELETE FROM turmas WHERE id = %s", (a["id"],))
    assert (db.buscar_aluno(novo["id"])["turma_id"], db.buscar_aluno(novo["id"])["turma_nome"]) == (None, None)


def test_media_recebida_e_ignorada_e_notas_continuam_calculando(cliente, escola, turmas):
    a = turmas[0]
    disciplina = db.inserir_disciplina("Python", 40, turma_id=a["id"])
    r = cliente.post("/alunos", headers=escola, json={"nome": "Ana", "idade": 20, "matricula": "1", "media": 10, "turma_id": a["id"]})
    assert r.status_code == 201 and r.json()["media"] == 0
    aluno_id = r.json()["id"]
    av = db.inserir_avaliacao(disciplina["id"], "P1", 100, periodo_id="p1")
    db.lancar_nota(av["id"], aluno_id, 6)
    assert db.buscar_aluno(aluno_id)["media"] == 6
    url = f"/alunos/{aluno_id}"
    so_media = cliente.patch(url, headers=escola, json={"media": 10})
    assert so_media.status_code == 422 and so_media.json() == {"detail": "Informe ao menos um campo"}
    resposta = cliente.patch(url, headers=escola, json={"idade": 22, "media": 10})
    assert resposta.status_code == 200 and resposta.json()["idade"] == 22
    assert resposta.json()["media"] == 6
    db.atualizar_aluno(aluno_id, media=9, nome="Ana Silva")
    assert db.buscar_aluno(aluno_id)["media"] == 6 and db.buscar_aluno(aluno_id)["nome"] == "Ana Silva"
    db.lancar_nota(av["id"], aluno_id, 8)
    assert cliente.get(url, headers=escola).json()["media"] == 8


@pytest.mark.parametrize("regra", ["R1", "R2"])
def test_r1_r2_falha_no_login_desfaz_aluno_e_matriculas(turmas, regra):
    a, b, _ = turmas
    antiga = db.inserir_disciplina("Antiga", 40, turma_id=a["id"])
    nova = db.inserir_disciplina("Nova", 40, turma_id=b["id"])
    db.inserir_usuario("ocupado@escola.com", "hash", "escola", None)
    aluno = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    matriculas = db.consultar("SELECT * FROM matriculas ORDER BY id")
    with pytest.raises(UniqueViolation):
        if regra == "R1":
            db.inserir_aluno("Bia", 22, "2", email="ocupado@escola.com", senha_hash="hash", turma_id=b["id"])
        else:
            db.atualizar_aluno(aluno["id"], turma_id=b["id"], nome="Mudou", email="ocupado@escola.com", senha_hash="hash")
    assert db.listar_alunos()["itens"] == [aluno]
    assert db.consultar("SELECT * FROM matriculas ORDER BY id") == matriculas
    assert db.aluno_matriculado(aluno["id"], antiga["id"])
    assert not db.aluno_matriculado(aluno["id"], nova["id"])
    if regra == "R1":
        positivo = db.inserir_aluno("Bia", 22, "2", email="livre@escola.com", senha_hash="hash", turma_id=b["id"])
    else:
        positivo = db.atualizar_aluno(aluno["id"], turma_id=b["id"], nome="Mudou", email="livre@escola.com", senha_hash="hash")
        assert not db.aluno_matriculado(aluno["id"], antiga["id"])
    assert db.aluno_matriculado(positivo["id"], nova["id"])
    assert db.buscar_usuario_por_email("livre@escola.com")["aluno_id"] == positivo["id"]


@pytest.mark.parametrize("regra", ["R3", "R4"])
def test_r3_r4_falha_na_matricula_desfaz_disciplina(turmas, regra):
    a, b, _ = turmas
    ana = db.inserir_aluno("Ana", 20, "1", turma_id=a["id"])
    bia = db.inserir_aluno("Bia", 20, "2", turma_id=b["id"])
    original = db.inserir_disciplina("Original", 40, turma_id=a["id"])
    antes = db.consultar("SELECT * FROM disciplinas ORDER BY id")
    matriculas = db.consultar("SELECT * FROM matriculas ORDER BY id")
    # Banco real: a falha ocorre na matricula, depois da escrita da disciplina.
    db.executar("ALTER TABLE matriculas ADD CONSTRAINT teste_matricula_falha CHECK (aluno_id <> %s)", (bia["id"],))
    try:
        with pytest.raises(CheckViolation):
            if regra == "R3":
                db.inserir_disciplina("Nova", 40, turma_id=b["id"])
            else:
                db.atualizar_disciplina(original["id"], nome="Mudou", turma_id=b["id"])
        assert db.consultar("SELECT * FROM disciplinas ORDER BY id") == antes
        assert db.consultar("SELECT * FROM matriculas ORDER BY id") == matriculas
        assert db.aluno_matriculado(ana["id"], original["id"])
        assert not db.aluno_matriculado(bia["id"], original["id"])
    finally:
        db.executar("ALTER TABLE matriculas DROP CONSTRAINT teste_matricula_falha")
    if regra == "R3":
        positivo = db.inserir_disciplina("Nova", 40, turma_id=b["id"])
        assert db.aluno_matriculado(ana["id"], original["id"])
    else:
        positivo = db.atualizar_disciplina(original["id"], nome="Mudou", turma_id=b["id"])
        assert not db.aluno_matriculado(ana["id"], original["id"])
    assert [al["id"] for al in db.alunos_da_disciplina(positivo["id"])] == [bia["id"]]
