from datetime import date, timedelta

import pytest
from psycopg2.extras import RealDictCursor

import auth
import db


@pytest.mark.parametrize("perfil", ["escola", "professor"])
def test_email_de_equipe_vinculada_nao_aparece_como_email_de_aluno(cliente, escola, professor_a, professor_b, perfil):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    normal = db.inserir_aluno("Bia", 21, "2", 0)
    if perfil == "professor":
        equipe = professor_b["usuario"]
        db.executar("UPDATE usuarios SET aluno_id = %s WHERE id = %s", (aluno["id"], equipe["id"]))
    else:
        equipe = db.inserir_usuario("equipe@escola.com", professor_a["usuario"]["senha_hash"], perfil, aluno["id"])
    db.inserir_usuario("bia@escola.com", professor_a["usuario"]["senha_hash"], "aluno", normal["id"])
    for item in (aluno, normal):
        db.matricular(item["id"], professor_a["disciplina"]["id"])
    assert db.buscar_usuario(equipe["id"])["aluno_id"] == aluno["id"]
    assert cliente.post("/auth/login", json={"email": equipe["email"], "senha": "senha123"}).status_code == 200
    for headers in (escola, professor_a["headers"]):
        corpo = estado(cliente, headers)
        alunos = {a["id"]: a for a in corpo["alunos"]}
        assert alunos[aluno["id"]]["email"] is None
        assert alunos[normal["id"]]["email"] == "bia@escola.com"


@pytest.fixture
def cenario(professor_a, professor_b, criar_aluno_logado):
    compartilhado, headers = criar_aluno_logado()
    colega, _ = criar_aluno_logado("Bia", "2", "bia@escola.com")
    exclusivo_b, _ = criar_aluno_logado("Caio", "3", "caio@escola.com")
    db.executar("UPDATE usuarios SET senha_provisoria = TRUE WHERE aluno_id = %s", (compartilhado["id"],))
    sem_login = db.inserir_aluno("Davi", 21, "4", 0)
    da = professor_a["disciplina"]["id"]
    db_id = professor_b["disciplina"]["id"]
    for aluno_id, disciplina_id in (
        (compartilhado["id"], da), (compartilhado["id"], db_id),
        (colega["id"], da), (exclusivo_b["id"], db_id),
    ):
        db.matricular(aluno_id, disciplina_id)
    av_a = db.inserir_avaliacao(da, "Prova A", 60, periodo_id="p1", publicada=True)
    pendente = db.inserir_avaliacao(da, "Pendente", 40, periodo_id="p1")
    av_b = db.inserir_avaliacao(db_id, "Prova B", 100, periodo_id="p1", publicada=True)
    db.lancar_nota(av_a["id"], compartilhado["id"], 8)
    db.lancar_nota(av_a["id"], colega["id"], 0)
    db.lancar_nota(av_b["id"], compartilhado["id"], 2)
    db.lancar_nota(av_b["id"], exclusivo_b["id"], 9)
    # Grade inserida fora de ordem, sem gerar centenas de aulas no fixture.
    for dia, inicio, fim in ((5, "10:00", "11:00"), (2, "09:00", "10:00"), (2, "08:00", "09:00")):
        db.executar(
            "INSERT INTO grade (disciplina_id, dia_semana, hora_inicio, hora_fim) VALUES (%s, %s, %s, %s)",
            (da, dia, inicio, fim),
        )
    sem_chamada = db.inserir_aula(da, "2026-10-08", "11:00", "12:00")
    aula_b = db.inserir_aula(db_id, "2026-10-06")
    aula_a = db.inserir_aula(da, "2026-10-06", "08:00", "09:00")
    cancelada = db.inserir_aula(da, "2026-10-07", "08:00", "09:00")
    db.atualizar_aula(cancelada["id"], status="cancelada")
    db.registrar_chamada(da, "2026-10-06", [
        {"aluno_id": compartilhado["id"], "presente": True},
        {"aluno_id": colega["id"], "presente": False},
    ])
    db.registrar_chamada(db_id, "2026-10-06", [
        {"aluno_id": compartilhado["id"], "presente": False},
        {"aluno_id": exclusivo_b["id"], "presente": True},
    ])
    geral = db.inserir_aviso("Geral", "Todos", "2026-10-06")
    aviso_a = db.inserir_aviso("Aviso A", "Turma A", "2026-10-06", da, professor_a["usuario"]["id"])
    aviso_b = db.inserir_aviso("Aviso B", "Turma B", "2026-10-06", db_id, professor_b["usuario"]["id"])
    return {
        "aluno": compartilhado, "headers": headers, "colega": colega,
        "exclusivo_b": exclusivo_b, "sem_login": sem_login,
        "da": da, "db": db_id, "av_a": av_a, "av_b": av_b, "pendente": pendente,
        "aula_a": aula_a, "aula_b": aula_b, "sem_chamada": sem_chamada, "cancelada": cancelada,
        "geral": geral, "aviso_a": aviso_a, "aviso_b": aviso_b,
    }


def estado(cliente, headers):
    resposta = cliente.get("/portal/estado", headers=headers)
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    me = cliente.get("/auth/me", headers=headers)
    assert me.status_code == 200
    assert corpo["usuario"] == me.json()
    assert "senha_provisoria" in corpo["usuario"]
    assert "senha_provisoria_texto" not in resposta.text
    assert "senha_hash" not in resposta.text
    return corpo


def conferir_metricas(cliente, corpo, headers):
    assert {m["aluno_id"] for m in corpo["metricas"]} == {a["id"] for a in corpo["alunos"]}
    for metrica in corpo["metricas"]:
        aluno_id = metrica["aluno_id"]
        situacao = cliente.get(f"/alunos/{aluno_id}/situacao", headers=headers)
        boletim = cliente.get(f"/alunos/{aluno_id}/boletim", headers=headers)
        frequencia = cliente.get(f"/alunos/{aluno_id}/frequencia", headers=headers)
        assert (situacao.status_code, boletim.status_code, frequencia.status_code) == (200, 200, 200)
        assert {k: metrica[k] for k in ("media_geral", "frequencia_geral", "aprovado")} == situacao.json()
        percentuais = {f["disciplina"]["id"]: f["percentual"] for f in frequencia.json()}
        assert metrica["disciplinas"] == [
            {"disciplina_id": m["disciplina"]["id"], "media": m["media"],
             "parcial": m["parcial"], "frequencia": percentuais[m["disciplina"]["id"]]}
            for m in boletim.json()
        ]


def test_escola_recebe_todos_os_dados_e_metricas(cliente, escola, professor_a, professor_b, semestre, cenario):
    c = cenario
    corpo = estado(cliente, escola)
    assert corpo["semestre"]["id"] == semestre["id"]
    assert corpo["semestres_encerrados"] == []
    assert {p["id"] for p in corpo["professores"]} == {professor_a["usuario"]["id"], professor_b["usuario"]["id"]}
    assert {a["id"] for a in corpo["alunos"]} == {c[k]["id"] for k in ("aluno", "colega", "exclusivo_b", "sem_login")}
    alunos = {a["id"]: a for a in corpo["alunos"]}
    assert alunos[c["aluno"]["id"]]["email"] == "ana@escola.com"
    assert alunos[c["exclusivo_b"]["id"]]["email"] == "caio@escola.com"
    assert alunos[c["sem_login"]["id"]]["email"] is None
    assert all(a["semestre_historico"] is None for a in corpo["alunos"])
    assert {d["id"] for d in corpo["disciplinas"]} == {c["da"], c["db"]}
    assert corpo["disciplinas"][0]["grade"] == [
        {"dia_semana": 2, "hora_inicio": "08:00", "hora_fim": "09:00", "sala_id": None},
        {"dia_semana": 2, "hora_inicio": "09:00", "hora_fim": "10:00", "sala_id": None},
        {"dia_semana": 5, "hora_inicio": "10:00", "hora_fim": "11:00", "sala_id": None},
    ]
    assert len(corpo["matriculas"]) == 4
    assert {a["id"] for a in corpo["avaliacoes"] if a["tipo"] == "extra"} == {c[k]["id"] for k in ("av_a", "av_b", "pendente")}
    assert len(corpo["avaliacoes"]) == 17
    assert corpo["notas"] == [
        {"aluno_id": c["aluno"]["id"], "avaliacao_id": c["av_a"]["id"], "valor": 8},
        {"aluno_id": c["aluno"]["id"], "avaliacao_id": c["av_b"]["id"], "valor": 2},
        {"aluno_id": c["colega"]["id"], "avaliacao_id": c["av_a"]["id"], "valor": 0},
        {"aluno_id": c["exclusivo_b"]["id"], "avaliacao_id": c["av_b"]["id"], "valor": 9},
    ]
    assert [a["id"] for a in corpo["aulas"]] == [c[k]["id"] for k in ("aula_a", "aula_b", "cancelada", "sem_chamada")]
    assert corpo["aulas"][0]["chamada"] == [
        {"aluno_id": c["aluno"]["id"], "presente": True},
        {"aluno_id": c["colega"]["id"], "presente": False},
    ]
    assert corpo["aulas"][-1]["chamada"] is None
    assert corpo["aulas"][-1]["chamada_feita"] is False
    assert all(a["remarcada_de"] is None for a in corpo["aulas"])
    for aula in corpo["aulas"]:
        agenda = cliente.get("/agenda", params={"data": aula["data"]}, headers=escola)
        assert agenda.status_code == 200
        item = next(i for i in agenda.json() if i["aula_id"] == aula["id"])
        assert aula["chamada_feita"] == item["chamada_feita"]
    assert {a["id"] for a in corpo["avisos"]} == {c[k]["id"] for k in ("geral", "aviso_a", "aviso_b")}
    assert next(a for a in corpo["avisos"] if a["id"] == c["aviso_a"]["id"])["autor_id"] == professor_a["usuario"]["id"]
    conferir_metricas(cliente, corpo, escola)
    assert corpo["metricas"][0]["media_geral"] == 5
    assert corpo["metricas"][0]["frequencia_geral"] == 50
    assert corpo["metricas"][0]["aprovado"] is False


def test_estado_expoe_remarcada_de_real(cliente, escola, professor_a, cenario):
    aula_id = cenario["sem_chamada"]["id"]
    for data in ("2026-10-09", "2026-10-13"):
        resposta = cliente.patch(f"/aulas/{aula_id}", json={"data": data}, headers=escola)
        assert resposta.status_code == 200
        for headers in (escola, professor_a["headers"], cenario["headers"]):
            corpo = estado(cliente, headers)
            aula = next(a for a in corpo["aulas"] if a["id"] == aula_id)
            assert aula["data"] == data
            assert aula["remarcada_de"] == "2026-10-08"
            original = next(a for a in corpo["aulas"] if a["id"] == cenario["aula_a"]["id"])
            assert original["data"] == "2026-10-06" and original["remarcada_de"] is None


@pytest.mark.parametrize("professor", ["a", "b"])
def test_professor_nao_recebe_dados_do_outro_nem_do_aluno_compartilhado(cliente, escola, professor_a, professor_b, cenario, professor):
    c = cenario
    dono = professor_a if professor == "a" else professor_b
    outro = professor_b if professor == "a" else professor_a
    corpo = estado(cliente, dono["headers"])
    todos = estado(cliente, escola)
    disciplina_id = dono["disciplina"]["id"]
    outro_id = outro["disciplina"]["id"]
    assert {d["id"] for d in todos["disciplinas"]} == {disciplina_id, outro_id}
    assert [d["id"] for d in corpo["disciplinas"]] == [disciplina_id]
    assert corpo["professores"] == [{**{k: dono["usuario"][k] for k in ("id", "nome", "email")}, "ocupacoes": []}]
    assert corpo["semestres_encerrados"] == []
    esperado = c["colega"] if professor == "a" else c["exclusivo_b"]
    assert {a["id"] for a in corpo["alunos"]} == {c["aluno"]["id"], esperado["id"]}
    assert {a["email"] for a in todos["alunos"]} >= {"bia@escola.com", "caio@escola.com"}
    assert {a["email"] for a in corpo["alunos"]} == {"ana@escola.com", "bia@escola.com" if professor == "a" else "caio@escola.com"}
    for chave in ("matriculas", "avaliacoes", "aulas"):
        assert {i["disciplina_id"] for i in todos[chave]} == {disciplina_id, outro_id}
        assert {i["disciplina_id"] for i in corpo[chave]} == {disciplina_id}
    av = c["av_a"] if professor == "a" else c["av_b"]
    assert {n["avaliacao_id"] for n in todos["notas"]} == {c["av_a"]["id"], c["av_b"]["id"]}
    assert {n["avaliacao_id"] for n in corpo["notas"]} == {av["id"]}
    assert {a["id"] for a in corpo["avisos"]} == {c["geral"]["id"], c[f"aviso_{professor}"]["id"]}
    for aula in corpo["aulas"]:
        if aula["chamada_feita"]:
            assert {p["aluno_id"] for p in aula["chamada"]} == {c["aluno"]["id"], esperado["id"]}
    conferir_metricas(cliente, corpo, dono["headers"])
    metrica = corpo["metricas"][0]
    assert metrica["media_geral"] == (8 if professor == "a" else 2)
    assert corpo["alunos"][0]["media"] == metrica["media_geral"]
    assert metrica["frequencia_geral"] == (100 if professor == "a" else 0)
    assert metrica["aprovado"] is (professor == "a")
    assert metrica["disciplinas"] == [{
        "disciplina_id": disciplina_id, "media": 8 if professor == "a" else 2,
        "parcial": True, "frequencia": 100 if professor == "a" else 0,
    }]


def test_aluno_recebe_so_suas_notas_matriculas_e_presencas(cliente, escola, cenario):
    c = cenario
    corpo = estado(cliente, c["headers"])
    todos = estado(cliente, escola)
    assert {a["id"] for a in todos["alunos"]} >= {c["aluno"]["id"], c["colega"]["id"]}
    assert [a["id"] for a in corpo["alunos"]] == [c["aluno"]["id"]]
    assert corpo["alunos"][0]["email"] == "ana@escola.com"
    assert corpo["usuario"]["senha_provisoria"] is True
    assert corpo["professores"] == []
    assert corpo["semestres_encerrados"] == []
    assert {d["id"] for d in corpo["disciplinas"]} == {c["da"], c["db"]}
    for chave in ("matriculas", "notas"):
        assert {i["aluno_id"] for i in todos[chave]} >= {c["aluno"]["id"], c["colega"]["id"]}
        assert {i["aluno_id"] for i in corpo[chave]} == {c["aluno"]["id"]}
        assert len(corpo[chave]) == 2
    for aula in corpo["aulas"]:
        if aula["chamada_feita"]:
            original = next(a for a in todos["aulas"] if a["id"] == aula["id"])
            assert len(original["chamada"]) == 2
            assert aula["chamada"] == [{"aluno_id": c["aluno"]["id"], "presente": aula["disciplina_id"] == c["da"]}]
        else:
            assert aula["chamada"] is None
    assert {a["id"] for a in corpo["avisos"]} == {c[k]["id"] for k in ("geral", "aviso_a", "aviso_b")}
    conferir_metricas(cliente, corpo, c["headers"])
    usuario_b = db.buscar_usuario_por_email("caio@escola.com")
    headers_b = {"Authorization": f"Bearer {auth.criar_token(usuario_b)}"}
    so_b = estado(cliente, headers_b)
    assert [a["id"] for a in so_b["alunos"]] == [c["exclusivo_b"]["id"]]
    assert [d["id"] for d in so_b["disciplinas"]] == [c["db"]]
    assert so_b["matriculas"] == [{"aluno_id": c["exclusivo_b"]["id"], "disciplina_id": c["db"]}]
    assert so_b["avaliacoes"] == [
        a for a in todos["avaliacoes"] if a["disciplina_id"] == c["db"]
        and (a["id"] == c["av_b"]["id"] or a["tipo"] in ("recuperacao", "final"))
    ]
    assert so_b["notas"] == [{"aluno_id": c["exclusivo_b"]["id"], "avaliacao_id": c["av_b"]["id"], "valor": 9}]
    assert [a["id"] for a in so_b["aulas"]] == [c["aula_b"]["id"]]
    assert so_b["aulas"][0]["chamada"] == [{"aluno_id": c["exclusivo_b"]["id"], "presente": True}]
    assert {a["id"] for a in so_b["avisos"]} == {c["geral"]["id"], c["aviso_b"]["id"]}
    conferir_metricas(cliente, so_b, headers_b)


def test_chamada_feita_sem_linha_do_aluno_nao_expoe_colega(cliente, escola, cenario):
    c = cenario
    db.registrar_chamada(c["da"], "2026-10-08", [{"aluno_id": c["colega"]["id"], "presente": True}])
    todos = estado(cliente, escola)
    corpo = estado(cliente, c["headers"])
    aula_escola = next(a for a in todos["aulas"] if a["id"] == c["sem_chamada"]["id"])
    assert aula_escola["chamada"] == [{"aluno_id": c["colega"]["id"], "presente": True}]
    aula_aluno = next(a for a in corpo["aulas"] if a["id"] == c["sem_chamada"]["id"])
    assert aula_aluno["chamada_feita"] is True
    assert aula_aluno["chamada"] == []


@pytest.mark.parametrize("perfil", ["escola", "professor", "aluno"])
def test_consultas_do_estado_nao_crescem_com_aulas_com_chamada(cliente, escola, professor_a, cenario, monkeypatch, perfil):
    headers = {"escola": escola, "professor": professor_a["headers"], "aluno": cenario["headers"]}[perfil]
    contagem = {"conexoes": 0, "consultas": 0}
    getconn = db._pool.getconn

    class CursorContador(RealDictCursor):
        def execute(self, *args, **kwargs):
            contagem["consultas"] += 1
            return super().execute(*args, **kwargs)

    def contar_conexao(*args, **kwargs):
        contagem["conexoes"] += 1
        conexao = getconn(*args, **kwargs)
        monkeypatch.setattr(conexao, "cursor_factory", CursorContador)
        return conexao

    monkeypatch.setattr(db._pool, "getconn", contar_conexao)
    esperada = [{"aluno_id": cenario["aluno"]["id"], "presente": True}]
    if perfil != "aluno":
        esperada.append({"aluno_id": cenario["colega"]["id"], "presente": False})
    poucas = cliente.get("/portal/estado", headers=headers)
    assert poucas.status_code == 200
    contagem_poucas = contagem.copy()
    assert contagem_poucas["conexoes"] > 0
    assert contagem_poucas["consultas"] > contagem_poucas["conexoes"]
    aula = next(a for a in poucas.json()["aulas"] if a["id"] == cenario["aula_a"]["id"])
    assert aula["chamada_feita"] is True and aula["chamada"] == esperada
    novas = []
    for dias in range(20):
        data = date(2026, 10, 11) + timedelta(days=dias)
        nova = db.inserir_aula(cenario["da"], data)
        db.registrar_chamada(cenario["da"], data, [
            {"aluno_id": cenario["aluno"]["id"], "presente": True},
            {"aluno_id": cenario["colega"]["id"], "presente": False},
        ])
        novas.append(nova["id"])
    contagem.update(conexoes=0, consultas=0)
    muitas = cliente.get("/portal/estado", headers=headers)
    assert muitas.status_code == 200
    assert len(muitas.json()["aulas"]) == len(poucas.json()["aulas"]) + 20
    aulas = {a["id"]: a for a in muitas.json()["aulas"]}
    for aula_id in [cenario["aula_a"]["id"], *novas]:
        assert aulas[aula_id]["chamada_feita"] is True
        assert aulas[aula_id]["chamada"] == esperada
    assert contagem == contagem_poucas


def test_sem_ativo_usa_maior_encerrado_em_e_reutiliza_resumo(cliente, escola, professor_a, semestre, cenario):
    db.encerrar_semestre(semestre["id"])
    novo = db.inserir_semestre("Mais antigo", date(2025, 1, 1), date(2025, 6, 1))
    db.encerrar_semestre(novo["id"])
    db.executar("UPDATE semestres SET encerrado_em = %s WHERE id = %s", ("2026-10-05", novo["id"]))
    db.executar("UPDATE semestres SET encerrado_em = %s WHERE id = %s", ("2026-10-06", semestre["id"]))
    for headers in (escola, professor_a["headers"], cenario["headers"]):
        corpo = estado(cliente, headers)
        assert corpo["semestre"]["id"] == semestre["id"]
        if headers == escola:
            assert {s["id"] for s in corpo["semestres_encerrados"]} == {semestre["id"], novo["id"]}
            for s in corpo["semestres_encerrados"]:
                resumo = cliente.get(f"/semestres/{s['id']}/resumo", headers=escola)
                assert resumo.status_code == 200
                assert s["resumo"] == resumo.json()
        else:
            assert corpo["semestres_encerrados"] == []
        assert next(a for a in corpo["alunos"] if a["id"] == cenario["aluno"]["id"])["semestre_historico"] == semestre["nome"]
    atual = db.inserir_semestre("Atual", date(2026, 10, 7), date(2027, 1, 1))
    assert estado(cliente, escola)["semestre"]["id"] == atual["id"]


def test_professor_sem_disciplina_tem_listas_vazias_com_200(cliente, escola, professor_a):
    usuario = db.inserir_usuario("vazio@escola.com", professor_a["usuario"]["senha_hash"], "professor", None, nome="Sem turma")
    headers = {"Authorization": f"Bearer {auth.criar_token(usuario)}"}
    assert [d["id"] for d in estado(cliente, escola)["disciplinas"]] == [professor_a["disciplina"]["id"]]
    corpo = estado(cliente, headers)
    assert corpo["professores"] == [{**{k: usuario[k] for k in ("id", "nome", "email")}, "ocupacoes": []}]
    for chave in ("alunos", "disciplinas", "matriculas", "avaliacoes", "notas", "aulas", "avisos", "metricas", "semestres_encerrados"):
        assert corpo[chave] == []


def test_aluno_sem_vinculo_tem_listas_vazias_com_200(cliente, cenario, semestre):
    normal = estado(cliente, cenario["headers"])
    assert normal["alunos"][0]["id"] == cenario["aluno"]["id"]
    for chave in ("disciplinas", "matriculas", "avaliacoes", "notas", "aulas", "avisos", "metricas"):
        assert normal[chave]
    usuario = db.inserir_usuario("semvinculo@escola.com", "hash", "aluno", None)
    headers = {"Authorization": f"Bearer {auth.criar_token(usuario)}"}
    corpo = estado(cliente, headers)
    assert corpo["usuario"]["aluno_id"] is None
    assert corpo["semestre"]["id"] == semestre["id"]
    for chave in ("alunos", "disciplinas", "matriculas", "avaliacoes", "notas", "aulas", "avisos", "metricas", "professores", "semestres_encerrados"):
        assert corpo[chave] == []


def test_matricula_sem_semestre_nao_derruba_estado(cliente, escola, professor_a, criar_aluno_logado, semestre):
    normal, _ = criar_aluno_logado()
    sem_semestre, headers_aluno = criar_aluno_logado("Bia", "2", "bia@escola.com")
    disciplina = professor_a["disciplina"]["id"]
    legada = db.inserir_disciplina("Legada", 40, professor_a["usuario"]["id"])
    db.executar("UPDATE disciplinas SET semestre_id = NULL WHERE id = %s", (legada["id"],))
    assert db.buscar_disciplina(legada["id"])["semestre_id"] is None
    assert db.buscar_disciplina(disciplina)["semestre_id"] == semestre["id"]
    db.matricular(normal["id"], disciplina)
    db.matricular(sem_semestre["id"], legada["id"])
    db.encerrar_semestre(semestre["id"])
    for headers in (escola, professor_a["headers"]):
        corpo = estado(cliente, headers)
        alunos = {a["id"]: a for a in corpo["alunos"]}
        disciplinas = {d["id"]: d for d in corpo["disciplinas"]}
        # O estado mostra so as disciplinas do semestre exibido; a legada (sem semestre) fica de fora.
        assert disciplinas[disciplina]["nome"] == "Disciplina A"
        assert legada["id"] not in disciplinas
        assert alunos[normal["id"]]["semestre_historico"] == semestre["nome"]
        assert alunos[sem_semestre["id"]]["semestre_historico"] is None
        assert {m["disciplina_id"] for m in corpo["matriculas"]} == {disciplina}
    proprio = estado(cliente, headers_aluno)
    assert proprio["alunos"][0]["semestre_historico"] is None
    assert proprio["matriculas"] == []
    assert proprio["disciplinas"] == []


def test_sem_nenhum_semestre_devolve_null(cliente, escola, semestre):
    assert estado(cliente, escola)["semestre"]["id"] == semestre["id"]
    db.executar("DELETE FROM semestres")
    corpo = estado(cliente, escola)
    assert corpo["semestre"] is None
    assert corpo["semestres_encerrados"] == []


def test_estado_nao_trunca_listas_na_paginacao(cliente, escola):
    for i in range(11):
        db.inserir_aluno(f"Aluno {i}", 20, str(i), 0)
        db.inserir_disciplina(f"Disciplina {i}", 40)
        db.inserir_aviso(f"Aviso {i}", "Mensagem", "2026-10-06")
    corpo = estado(cliente, escola)
    for chave in ("alunos", "disciplinas", "avisos", "metricas"):
        assert len(corpo[chave]) == 11
    assert corpo["metricas"][0] == {
        "aluno_id": corpo["alunos"][0]["id"], "media_geral": None,
        "frequencia_geral": None, "aprovado": None, "disciplinas": [],
    }


def test_estado_exige_token(cliente, escola):
    assert cliente.get("/portal/estado", headers=escola).status_code == 200
    resposta = cliente.get("/portal/estado")
    assert resposta.status_code == 401
    assert resposta.json() == {"detail": "Não autenticado"}


# ---------------------------------------------------------------------------
# turmas, salas, eventos e pedidos no estado do portal
# ---------------------------------------------------------------------------

def evento_do_portal(titulo, turma_ids=None, data="2026-10-13"):
    return {
        "tipo": "prova", "titulo": titulo, "data": date.fromisoformat(data), "fim": None, "hora_inicio": None,
        "hora_fim": None, "todas_turmas": turma_ids is None, "turma_ids": turma_ids or [],
        "disciplina_id": None, "descricao": "",
    }


@pytest.fixture
def agenda_escolar(professor_a, professor_b, criar_aluno_logado):
    turma_1, turma_2 = db.inserir_turma("1º A"), db.inserir_turma("2º A")
    sala_1, sala_2 = db.inserir_sala("Sala 101"), db.inserir_sala("Sala 102")
    da, db_id = professor_a["disciplina"]["id"], professor_b["disciplina"]["id"]
    db.atualizar_disciplina(da, turma_id=turma_1["id"], sala_id=sala_1["id"])
    db.atualizar_disciplina(db_id, turma_id=turma_2["id"], sala_id=sala_2["id"])
    db.salvar_grade(da, [{"dia_semana": 2, "hora_inicio": "08:00", "hora_fim": "09:40", "sala_id": sala_2["id"]}])
    aluno, aluno_headers = criar_aluno_logado()
    db.matricular(aluno["id"], da)
    eventos = {
        "geral": db.salvar_evento(evento_do_portal("Geral")),
        "t1": db.salvar_evento(evento_do_portal("Turma 1", [turma_1["id"]])),
        "t2": db.salvar_evento(evento_do_portal("Turma 2", [turma_2["id"]])),
    }
    # Dias úteis a partir de hoje + 10, exceto terça (a grade da disciplina A cai na terça e geraria aula no mesmo dia).
    dias, dia = [], date.today() + timedelta(days=10)
    while len(dias) < 3:
        if dia.isoweekday() in (1, 3, 4, 5):
            dias.append(dia)
        dia += timedelta(days=1)
    pedidos = {
        "pendente": db.inserir_pedido(professor_a["usuario"]["id"], da, dias[0], "13:30", "15:10", sala_1["id"], "Reposição."),
        "de_b": db.inserir_pedido(professor_b["usuario"]["id"], db_id, dias[1], "13:30", "15:10", sala_2["id"], "Revisão."),
    }
    aprovado = db.inserir_pedido(professor_a["usuario"]["id"], da, dias[2], "13:30", "15:10", sala_1["id"], "Extra.")
    pedidos["aprovado"] = db.aprovar_pedido(aprovado["id"], "pendente")
    return {
        "turmas": (turma_1, turma_2), "salas": (sala_1, sala_2), "eventos": eventos, "pedidos": pedidos,
        "a": professor_a["headers"], "b": professor_b["headers"], "aluno": aluno_headers,
    }


def test_estado_traz_turmas_salas_eventos_e_pedidos_por_perfil(cliente, escola, agenda_escolar):
    m = agenda_escolar
    turmas = [{"id": t["id"], "nome": t["nome"]} for t in m["turmas"]]
    salas = [{"id": s["id"], "nome": s["nome"]} for s in m["salas"]]
    esperado = {
        "escola": ({"geral", "t1", "t2"}, {"pendente", "de_b", "aprovado"}),
        "a": ({"geral", "t1"}, {"pendente", "aprovado"}),
        "b": ({"geral", "t2"}, {"de_b"}),
        "aluno": ({"geral", "t1"}, {"aprovado"}),
    }
    headers = {"escola": escola, "a": m["a"], "b": m["b"], "aluno": m["aluno"]}
    for perfil, (eventos, pedidos) in esperado.items():
        corpo = estado(cliente, headers[perfil])
        assert corpo["turmas"] == turmas and corpo["salas"] == salas
        assert {e["id"] for e in corpo["eventos"]} == {m["eventos"][c]["id"] for c in eventos}
        assert {p["id"] for p in corpo["pedidos"]} == {m["pedidos"][c]["id"] for c in pedidos}
        # exatamente o recorte das rotas proprias
        assert corpo["eventos"] == cliente.get("/eventos", headers=headers[perfil]).json()
        assert corpo["pedidos"] == cliente.get("/pedidos", headers=headers[perfil]).json()
    # o aluno nao ve motivo nem resposta; o professor e a escola veem
    assert estado(cliente, m["aluno"])["pedidos"][0]["motivo"] == ""
    assert estado(cliente, m["a"])["pedidos"][0]["motivo"] != ""


def test_estado_disciplinas_trazem_turma_sala_e_grade_com_sala(cliente, escola, agenda_escolar):
    m = agenda_escolar
    for perfil in (escola, m["a"], m["aluno"]):
        disciplina = next(d for d in estado(cliente, perfil)["disciplinas"] if d["nome"] == "Disciplina A")
        assert (disciplina["turma_id"], disciplina["turma_nome"]) == (m["turmas"][0]["id"], "1º A")
        assert (disciplina["sala_id"], disciplina["sala_nome"]) == (m["salas"][0]["id"], "Sala 101")
        assert disciplina["grade"] == [{
            "dia_semana": 2, "hora_inicio": "08:00", "hora_fim": "09:40", "sala_id": m["salas"][1]["id"],
        }]


def test_aluno_sem_matricula_recebe_turmas_e_salas_e_so_eventos_gerais(cliente, escola, agenda_escolar, criar_aluno_logado):
    m = agenda_escolar
    _, sozinho = criar_aluno_logado(nome="Bia", matricula="2", email="bia@escola.com")
    usuario = db.inserir_usuario("semvinculo@escola.com", "hash", "aluno", None)
    sem_vinculo = {"Authorization": f"Bearer {auth.criar_token(usuario)}"}
    for headers in (sozinho, sem_vinculo):
        corpo = estado(cliente, headers)
        assert len(corpo["turmas"]) == 2 and len(corpo["salas"]) == 2
        assert [e["id"] for e in corpo["eventos"]] == [m["eventos"]["geral"]["id"]]
        assert corpo["pedidos"] == []


def test_estado_sem_turmas_nem_eventos_devolve_listas_vazias(cliente, escola, professor_a):
    corpo = estado(cliente, escola)
    for chave in ("turmas", "salas", "eventos", "pedidos"):
        assert corpo[chave] == []


@pytest.mark.parametrize("perfil", ["escola", "professor", "aluno"])
def test_eventos_e_pedidos_do_estado_em_uma_consulta_cada(cliente, escola, agenda_escolar, professor_a, monkeypatch, perfil):
    m = agenda_escolar
    headers = {"escola": escola, "professor": m["a"], "aluno": m["aluno"]}[perfil]
    consultas = {"eventos": 0, "pedidos": 0}
    getconn = db._pool.getconn

    class CursorContador(RealDictCursor):
        def execute(self, sql, *args, **kwargs):
            if "FROM eventos e" in str(sql):
                consultas["eventos"] += 1
            if "FROM pedidos_aula p" in str(sql):
                consultas["pedidos"] += 1
            return super().execute(sql, *args, **kwargs)

    def contar_conexao(*args, **kwargs):
        conexao = getconn(*args, **kwargs)
        monkeypatch.setattr(conexao, "cursor_factory", CursorContador)
        return conexao

    monkeypatch.setattr(db._pool, "getconn", contar_conexao)
    antes = cliente.get("/portal/estado", headers=headers).json()
    assert consultas == {"eventos": 1, "pedidos": 1}
    for numero in range(10):
        db.salvar_evento(evento_do_portal(f"Extra {numero}", [m["turmas"][0]["id"]], "2026-11-10"))
        db.inserir_pedido(
            professor_a["usuario"]["id"], professor_a["disciplina"]["id"], date.today() + timedelta(days=20 + numero),
            "13:30", "15:10", None, "Mais um.",
        )
    consultas.update(eventos=0, pedidos=0)
    depois = cliente.get("/portal/estado", headers=headers).json()
    assert consultas == {"eventos": 1, "pedidos": 1}
    assert len(depois["eventos"]) == len(antes["eventos"]) + 10
    if perfil != "aluno":
        assert len(depois["pedidos"]) == len(antes["pedidos"]) + 10
