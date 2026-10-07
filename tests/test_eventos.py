from datetime import date

import pytest

import db


@pytest.fixture(autouse=True)
def ano_letivo_de_2026(semestre):
    # Estes cenarios usam datas literais de 2026, inclusive os limites do ano.
    db.executar("UPDATE semestres SET inicio = %s, fim = %s WHERE id = %s",
                (date(2026, 2, 1), date(2026, 11, 30), semestre["id"]))


def evento(**campos):
    base = {"tipo": "prova", "titulo": "P2 de Python", "data": "2026-10-13"}
    return {**base, **campos}


def criar(cliente, headers, **campos):
    return cliente.post("/eventos", json=evento(**campos), headers=headers)


@pytest.fixture
def turmas():
    return db.inserir_turma("1º A"), db.inserir_turma("2º A")


@pytest.fixture
def cenario(cliente, escola, professor_a, professor_b, criar_aluno_logado, turmas):
    # professor A e a Ana ficam na turma 1; professor B, na turma 2
    primeira, segunda = turmas
    db.atualizar_disciplina(professor_a["disciplina"]["id"], turma_id=primeira["id"])
    db.atualizar_disciplina(professor_b["disciplina"]["id"], turma_id=segunda["id"])
    aluno, aluno_headers = criar_aluno_logado()
    db.matricular(aluno["id"], professor_a["disciplina"]["id"])
    geral = criar(cliente, escola, tipo="feriado", titulo="Tiradentes", data="2026-04-21").json()
    da_turma_1 = criar(cliente, escola, titulo="Prova turma 1", todas_turmas=False, turma_ids=[primeira["id"]]).json()
    da_turma_2 = criar(cliente, escola, titulo="Prova turma 2", todas_turmas=False, turma_ids=[segunda["id"]]).json()
    nas_duas = criar(
        cliente, escola, titulo="Feira", data="2026-11-05", todas_turmas=False,
        turma_ids=[segunda["id"], primeira["id"]],
    ).json()
    return {
        "a": professor_a["headers"], "b": professor_b["headers"], "aluno": aluno_headers,
        "geral": geral, "t1": da_turma_1, "t2": da_turma_2, "duas": nas_duas,
    }


def ids(resposta):
    assert resposta.status_code == 200
    return [item["id"] for item in resposta.json()]


def test_eventos_permissoes_de_escrita_so_da_escola(cliente, escola, professor_a, criar_aluno_logado):
    _, aluno_headers = criar_aluno_logado()
    for headers, codigo in (({}, 401), (professor_a["headers"], 403), (aluno_headers, 403)):
        esperado = {"detail": "Não autenticado" if codigo == 401 else "Sem permissão"}
        resposta = criar(cliente, headers)
        assert resposta.status_code == codigo and resposta.json() == esperado
    assert cliente.get("/eventos", headers=escola).json() == []
    criado = criar(cliente, escola)
    assert criado.status_code == 201
    caminho = f"/eventos/{criado.json()['id']}"
    for headers, codigo in (({}, 401), (professor_a["headers"], 403), (aluno_headers, 403)):
        esperado = {"detail": "Não autenticado" if codigo == 401 else "Sem permissão"}
        resposta = cliente.patch(caminho, json={"titulo": "Novo"}, headers=headers)
        assert resposta.status_code == codigo and resposta.json() == esperado
        resposta = cliente.delete(caminho, headers=headers)
        assert resposta.status_code == codigo and resposta.json() == esperado
    assert cliente.get("/eventos", headers=escola).json()[0]["titulo"] == "P2 de Python"
    assert cliente.patch(caminho, json={"titulo": "Novo"}, headers=escola).json()["titulo"] == "Novo"
    assert cliente.delete(caminho, headers=escola).status_code == 204
    assert cliente.get("/eventos", headers=escola).json() == []


def test_eventos_leitura_exige_login_e_aceita_qualquer_perfil(cliente, escola, professor_a, criar_aluno_logado):
    _, aluno_headers = criar_aluno_logado()
    assert cliente.get("/eventos").status_code == 401
    for headers in (escola, professor_a["headers"], aluno_headers):
        assert cliente.get("/eventos", headers=headers).status_code == 200


def test_evento_formato_exato_da_saida(cliente, escola, turmas):
    disciplina = db.inserir_disciplina("Python", 40)
    resposta = criar(
        cliente, escola, hora_inicio="08:00", hora_fim="09:40", todas_turmas=False, turma_ids=[turmas[0]["id"]],
        disciplina_id=disciplina["id"], descricao="Conteúdo: funções, listas e dicionários.",
    )
    assert resposta.status_code == 201
    assert resposta.json() == {
        "id": 1, "tipo": "prova", "titulo": "P2 de Python", "data": "2026-10-13", "fim": None,
        "hora_inicio": "08:00", "hora_fim": "09:40", "todas_turmas": False, "turma_ids": [turmas[0]["id"]],
        "disciplina_id": disciplina["id"], "descricao": "Conteúdo: funções, listas e dicionários.",
    }
    simples = criar(cliente, escola, titulo="  Reunião  ", tipo="reuniao").json()
    assert simples["titulo"] == "Reunião" and simples["hora_inicio"] is None and simples["hora_fim"] is None
    assert simples["todas_turmas"] is True and simples["turma_ids"] == [] and simples["descricao"] == ""
    assert simples["disciplina_id"] is None and simples["fim"] is None
    assert cliente.get("/eventos", headers=escola).json()[0] == resposta.json()


@pytest.mark.parametrize("tipo", ["prova", "entrega", "evento", "gincana", "reuniao", "conselho", "feriado", "bimestre"])
def test_evento_aceita_todos_os_tipos(cliente, escola, tipo):
    assert criar(cliente, escola, tipo=tipo).status_code == 201


@pytest.mark.parametrize("campos", [{"tipo": "festa"}, {"titulo": "x" * 121}, {"hora_inicio": "8:00", "hora_fim": "09:00"},
                                    {"data": "2026-13-01"}, {"descricao": "x" * 501}])
def test_evento_com_forma_invalida_da_422_do_schema(cliente, escola, campos):
    resposta = criar(cliente, escola, **campos)
    assert resposta.status_code == 422
    assert cliente.get("/eventos", headers=escola).json() == []
    assert criar(cliente, escola, titulo="x" * 120, descricao="y" * 500).status_code == 201


@pytest.mark.parametrize("campos, mensagem", [
    ({"titulo": ""}, "Dê um título ao evento."),
    ({"titulo": "   "}, "Dê um título ao evento."),
    ({"data": "2025-12-31"}, "A data precisa estar no ano letivo de 2026."),
    ({"data": "2027-01-01"}, "A data precisa estar no ano letivo de 2026."),
    ({"fim": "2026-10-12"}, "O fim precisa ser no mesmo dia ou depois do início."),
    ({"fim": "2027-01-02"}, "A data precisa estar no ano letivo de 2026."),
    ({"hora_inicio": "08:00"}, "Preencha os dois horários ou deixe os dois em branco."),
    ({"hora_fim": "09:00"}, "Preencha os dois horários ou deixe os dois em branco."),
    ({"hora_inicio": "09:00", "hora_fim": "09:00"}, "O horário de fim precisa ser depois do início."),
    ({"hora_inicio": "09:00", "hora_fim": "08:00"}, "O horário de fim precisa ser depois do início."),
    ({"todas_turmas": False}, "Escolha pelo menos uma turma."),
    ({"todas_turmas": False, "turma_ids": []}, "Escolha pelo menos uma turma."),
    ({"todas_turmas": False, "turma_ids": [999]}, "turma_ids com turma inexistente"),
    ({"disciplina_id": 999}, "disciplina_id inexistente"),
])
def test_evento_invalido_da_422_com_texto_exato_e_nao_grava(cliente, escola, turmas, campos, mensagem):
    resposta = criar(cliente, escola, **campos)
    assert resposta.status_code == 422 and resposta.json() == {"detail": mensagem}
    assert cliente.get("/eventos", headers=escola).json() == []
    # ancora positiva: o mesmo evento sem o defeito entra
    assert criar(cliente, escola).status_code == 201


def test_evento_limites_validos_do_ano_letivo_e_horarios(cliente, escola):
    assert criar(cliente, escola, data="2026-01-01").status_code == 201
    assert criar(cliente, escola, data="2026-12-31").status_code == 201
    assert criar(cliente, escola, data="2026-12-30", fim="2026-12-31").status_code == 201
    assert criar(cliente, escola, hora_inicio="00:00", hora_fim="23:59").status_code == 201


def test_fim_igual_a_data_vira_nulo_e_fim_posterior_fica(cliente, escola):
    igual = criar(cliente, escola, data="2026-07-06", fim="2026-07-06").json()
    assert igual["fim"] is None
    recesso = criar(cliente, escola, tipo="feriado", titulo="Recesso", data="2026-07-06", fim="2026-07-31").json()
    assert recesso["fim"] == "2026-07-31"


def test_todas_turmas_verdadeiro_ignora_turma_ids(cliente, escola, turmas):
    resposta = criar(cliente, escola, turma_ids=[turmas[0]["id"], 999])
    assert resposta.status_code == 201 and resposta.json()["turma_ids"] == []
    assert db.consultar("SELECT * FROM eventos_turmas") == []


def test_patch_troca_so_o_que_veio_e_revalida_o_conjunto(cliente, escola, turmas):
    criado = criar(cliente, escola, hora_inicio="08:00", hora_fim="09:40", todas_turmas=False,
                   turma_ids=[turmas[0]["id"]], descricao="Original").json()
    caminho = f"/eventos/{criado['id']}"
    resposta = cliente.patch(caminho, json={"titulo": "P2 remarcada", "data": "2026-10-20"}, headers=escola)
    assert resposta.status_code == 200
    assert resposta.json() == {**criado, "titulo": "P2 remarcada", "data": "2026-10-20"}
    # conjunto resultante invalido: hora de fim antes do inicio que ja existe
    assert cliente.patch(caminho, json={"hora_fim": "08:00"}, headers=escola).json() == {
        "detail": "O horário de fim precisa ser depois do início."}
    assert cliente.patch(caminho, json={"hora_inicio": None}, headers=escola).json() == {
        "detail": "Preencha os dois horários ou deixe os dois em branco."}
    assert cliente.patch(caminho, json={"fim": "2026-10-01"}, headers=escola).json() == {
        "detail": "O fim precisa ser no mesmo dia ou depois do início."}
    assert cliente.patch(caminho, json={"titulo": "  "}, headers=escola).json() == {"detail": "Dê um título ao evento."}
    assert cliente.patch(caminho, json={"turma_ids": []}, headers=escola).json() == {
        "detail": "Escolha pelo menos uma turma."}
    assert cliente.patch(caminho, json={"turma_ids": [999]}, headers=escola).json() == {
        "detail": "turma_ids com turma inexistente"}
    assert cliente.patch(caminho, json={"disciplina_id": 999}, headers=escola).json() == {
        "detail": "disciplina_id inexistente"}
    # nenhum dos erros gravou nada
    assert cliente.get("/eventos", headers=escola).json()[0] == resposta.json()
    # limpar os dois horarios juntos pode; fim igual a data vira nulo
    limpo = cliente.patch(caminho, json={"hora_inicio": None, "hora_fim": None, "fim": "2026-10-20"}, headers=escola)
    assert limpo.status_code == 200
    assert limpo.json()["hora_inicio"] is None and limpo.json()["hora_fim"] is None and limpo.json()["fim"] is None


def test_patch_de_turmas_troca_e_todas_turmas_limpa(cliente, escola, turmas):
    criado = criar(cliente, escola, todas_turmas=False, turma_ids=[turmas[0]["id"]]).json()
    caminho = f"/eventos/{criado['id']}"
    troca = cliente.patch(caminho, json={"turma_ids": [turmas[1]["id"]]}, headers=escola)
    assert troca.status_code == 200 and troca.json()["turma_ids"] == [turmas[1]["id"]]
    todas = cliente.patch(caminho, json={"todas_turmas": True}, headers=escola)
    assert todas.status_code == 200 and todas.json()["turma_ids"] == [] and todas.json()["todas_turmas"] is True
    assert db.consultar("SELECT * FROM eventos_turmas") == []
    sem_turma = cliente.patch(caminho, json={"todas_turmas": False}, headers=escola)
    assert sem_turma.status_code == 422 and sem_turma.json() == {"detail": "Escolha pelo menos uma turma."}
    volta = cliente.patch(caminho, json={"todas_turmas": False, "turma_ids": [turmas[0]["id"]]}, headers=escola)
    assert volta.status_code == 200 and volta.json()["turma_ids"] == [turmas[0]["id"]]


def test_patch_e_delete_de_evento_inexistente_da_404(cliente, escola):
    criado = criar(cliente, escola).json()
    for metodo, corpo in (("patch", {"json": {"titulo": "x"}}), ("delete", {})):
        resposta = getattr(cliente, metodo)("/eventos/999", headers=escola, **corpo)
        assert resposta.status_code == 404 and resposta.json() == {"detail": "Evento não encontrado"}
    assert cliente.patch(f"/eventos/{criado['id']}", json={}, headers=escola).status_code == 422
    assert cliente.patch(f"/eventos/{criado['id']}", json={"titulo": None}, headers=escola).status_code == 422
    assert cliente.patch(f"/eventos/{criado['id']}", json={"titulo": "ok"}, headers=escola).status_code == 200


def test_delete_apaga_as_turmas_do_evento_e_excluir_disciplina_solta_o_evento(cliente, escola, turmas):
    disciplina = db.inserir_disciplina("Python", 40)
    criado = criar(cliente, escola, todas_turmas=False, turma_ids=[turmas[0]["id"]], disciplina_id=disciplina["id"]).json()
    db.excluir_disciplina(disciplina["id"])
    assert cliente.get("/eventos", headers=escola).json()[0]["disciplina_id"] is None
    assert len(db.consultar("SELECT * FROM eventos_turmas")) == 1
    assert cliente.delete(f"/eventos/{criado['id']}", headers=escola).status_code == 204
    assert db.consultar("SELECT * FROM eventos_turmas") == []


def test_recorte_de_eventos_por_perfil(cliente, escola, cenario):
    c = cenario
    todos = [c["geral"]["id"], c["t1"]["id"], c["t2"]["id"], c["duas"]["id"]]
    assert sorted(ids(cliente.get("/eventos", headers=escola))) == sorted(todos)
    # professor A: geral, turma 1 e o das duas turmas; nunca o da turma 2
    assert sorted(ids(cliente.get("/eventos", headers=c["a"]))) == sorted([c["geral"]["id"], c["t1"]["id"], c["duas"]["id"]])
    # professor B: geral, turma 2 e o das duas turmas; nunca o da turma 1
    assert sorted(ids(cliente.get("/eventos", headers=c["b"]))) == sorted([c["geral"]["id"], c["t2"]["id"], c["duas"]["id"]])
    # aluno matriculado so na turma 1
    assert sorted(ids(cliente.get("/eventos", headers=c["aluno"]))) == sorted([c["geral"]["id"], c["t1"]["id"], c["duas"]["id"]])


def test_aluno_sem_matricula_so_ve_os_eventos_gerais(cliente, escola, cenario, criar_aluno_logado):
    _, sozinho = criar_aluno_logado(nome="Bia", matricula="2", email="bia@escola.com")
    assert ids(cliente.get("/eventos", headers=sozinho)) == [cenario["geral"]["id"]]


def test_professor_sem_disciplina_com_turma_so_ve_os_gerais(cliente, escola, cenario):
    db.inserir_usuario("c@escola.com", db.buscar_usuario_por_email("a@escola.com")["senha_hash"], "professor", None, nome="C")
    token = cliente.post("/auth/login", json={"email": "c@escola.com", "senha": "senha123"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert ids(cliente.get("/eventos", headers=headers)) == [cenario["geral"]["id"]]


def test_eventos_ordenados_por_data_hora_e_id_e_filtrados_por_periodo(cliente, escola):
    tarde = criar(cliente, escola, titulo="Tarde", data="2026-03-10", hora_inicio="14:00", hora_fim="15:00").json()
    manha = criar(cliente, escola, titulo="Manha", data="2026-03-10", hora_inicio="08:00", hora_fim="09:00").json()
    cedo = criar(cliente, escola, titulo="Cedo", data="2026-03-01").json()
    segundo_dia = criar(cliente, escola, titulo="Outro", data="2026-03-10", hora_inicio="08:00", hora_fim="09:00").json()
    recesso = criar(cliente, escola, titulo="Recesso", tipo="feriado", data="2026-07-06", fim="2026-07-31").json()
    assert ids(cliente.get("/eventos", headers=escola)) == [
        cedo["id"], manha["id"], segundo_dia["id"], tarde["id"], recesso["id"],
    ]
    # de/ate: quem intersecta o intervalo
    assert ids(cliente.get("/eventos?de=2026-03-05&ate=2026-03-31", headers=escola)) == [
        manha["id"], segundo_dia["id"], tarde["id"],
    ]
    assert ids(cliente.get("/eventos?de=2026-07-15&ate=2026-07-20", headers=escola)) == [recesso["id"]]
    assert ids(cliente.get("/eventos?de=2026-07-31", headers=escola)) == [recesso["id"]]
    assert ids(cliente.get("/eventos?de=2026-08-01", headers=escola)) == []
    assert ids(cliente.get("/eventos?ate=2026-03-01", headers=escola)) == [cedo["id"]]
    assert cliente.get("/eventos?de=ontem", headers=escola).status_code == 422
