from datetime import date, timedelta

import pytest

import db


def dia_util(data):
    # A grade só aceita segunda a sexta: avança até o próximo dia útil.
    while data.isoweekday() > 5:
        data += timedelta(days=1)
    return data


def test_encerrar_grava_data_e_segunda_tentativa_da_409(cliente, prof, semestre):
    url = f"/semestres/{semestre['id']}/encerrar"
    assert db.buscar_semestre(semestre["id"])["encerrado_em"] is None
    resposta = cliente.post(url, headers=prof)
    assert resposta.status_code == 200
    encerrado = resposta.json()
    assert encerrado["id"] == semestre["id"]
    assert encerrado["encerrado_em"] is not None
    assert db.buscar_semestre(semestre["id"])["encerrado_em"].isoformat() == encerrado["encerrado_em"]
    resposta = cliente.post(url, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Semestre encerrado"}
    assert db.buscar_semestre(semestre["id"])["encerrado_em"].isoformat() == encerrado["encerrado_em"]
    assert cliente.get("/semestres", headers=prof).json()[0] == encerrado


@pytest.mark.parametrize("rota,metodo", [("encerrar", "POST"), ("resumo", "GET")])
def test_semestre_inexistente_da_404_e_existente_funciona(cliente, prof, semestre, rota, metodo):
    resposta = cliente.request(metodo, f"/semestres/999/{rota}", headers=prof)
    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Semestre não encontrado"}
    assert cliente.request(metodo, f"/semestres/{semestre['id']}/{rota}", headers=prof).status_code == 200


@pytest.mark.parametrize("rota,metodo", [("encerrar", "POST"), ("resumo", "GET")])
def test_encerramento_e_resumo_exigem_professor(cliente, prof, semestre, criar_aluno_logado, rota, metodo):
    _, aluno_headers = criar_aluno_logado()
    url = f"/semestres/{semestre['id']}/{rota}"
    assert cliente.request(metodo, url).status_code == 401
    assert cliente.request(metodo, url, headers=aluno_headers).status_code == 403
    assert db.buscar_semestre(semestre["id"])["encerrado_em"] is None
    assert cliente.request(metodo, url, headers=prof).status_code == 200


def test_resumo_por_disciplina_com_medias_ponderadas_e_so_aulas_com_chamada(cliente, prof, semestre):
    python = db.inserir_disciplina("Python", 40)
    java = db.inserir_disciplina("Java", 30)
    vazia = db.inserir_disciplina("Vazia", 20)
    alunos = [db.inserir_aluno(nome, 20, str(i), 0) for i, nome in enumerate(("Ana", "Bia", "Cai"), 1)]
    for aluno in alunos:
        db.matricular(aluno["id"], python["id"])
    p1 = db.inserir_avaliacao(python["id"], "P1", 40, periodo_id="p1")
    p2 = db.inserir_avaliacao(python["id"], "P2", 60, periodo_id="p1")
    for aluno, notas in zip(alunos, ((9, 4), (9, 9), (0, 5))):
        db.lancar_nota(p1["id"], aluno["id"], notas[0])
        db.lancar_nota(p2["id"], aluno["id"], notas[1])
    hoje = date.today()
    for i in range(4):
        db.registrar_chamada(python["id"], hoje - timedelta(days=i + 1), [
            {"aluno_id": alunos[0]["id"], "presente": i < 3},
            {"aluno_id": alunos[1]["id"], "presente": i < 2},
            {"aluno_id": alunos[2]["id"], "presente": True},
        ])
    db.inserir_aula(python["id"], hoje)
    cancelada = db.inserir_aula(python["id"], hoje + timedelta(days=1))
    db.atualizar_aula(cancelada["id"], status="cancelada")
    db.matricular(alunos[0]["id"], java["id"])
    j1 = db.inserir_avaliacao(java["id"], "J1", 100, periodo_id="p1")
    db.lancar_nota(j1["id"], alunos[0]["id"], 10)
    db.inserir_aula(java["id"], hoje)
    url = f"/semestres/{semestre['id']}/resumo"
    resposta = cliente.get(url, headers=prof)
    assert resposta.status_code == 200
    # Python: medias 6, 9, 3; frequencias 75, 50, 100; so Ana aprovada.
    esperado = [
        {"disciplina": {"id": python["id"], "nome": "Python", "carga_horaria": 40},
         "total_alunos": 3, "media_turma": 6, "frequencia_media": 75, "aprovados": 1, "reprovados": 2},
        {"disciplina": {"id": java["id"], "nome": "Java", "carga_horaria": 30},
         "total_alunos": 1, "media_turma": 10, "frequencia_media": None, "aprovados": 1, "reprovados": 0},
        {"disciplina": {"id": vazia["id"], "nome": "Vazia", "carga_horaria": 20},
         "total_alunos": 0, "media_turma": None, "frequencia_media": None, "aprovados": 0, "reprovados": 0},
    ]
    assert resposta.json() == esperado
    assert cliente.post(f"/semestres/{semestre['id']}/encerrar", headers=prof).status_code == 200
    resposta = cliente.get(url, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == esperado


def test_novo_semestre_depois_de_encerrar_recebe_disciplina_e_resumo_separado(cliente, prof, semestre):
    antiga = db.inserir_disciplina("Python", 40)
    dados = {"nome": "Novo", "inicio": (date.today() + timedelta(days=1)).isoformat(),
             "fim": (date.today() + timedelta(days=90)).isoformat()}
    assert cliente.post(f"/semestres/{semestre['id']}/encerrar", headers=prof).status_code == 200
    resposta = cliente.post("/semestres", json=dados, headers=prof)
    assert resposta.status_code == 201
    novo = resposta.json()
    assert novo["encerrado_em"] is None
    assert cliente.get("/semestres/atual", headers=prof).json() == novo
    resposta = cliente.post("/disciplinas", json={"nome": "Python", "carga_horaria": 40}, headers=prof)
    assert resposta.status_code == 201
    nova = resposta.json()
    assert db.buscar_disciplina(nova["id"])["semestre_id"] == novo["id"]
    for semestre_id, disciplina in ((semestre["id"], antiga), (novo["id"], nova)):
        resposta = cliente.get(f"/semestres/{semestre_id}/resumo", headers=prof)
        assert resposta.status_code == 200
        assert [item["disciplina"]["id"] for item in resposta.json()] == [disciplina["id"]]


def _preparar_escrita(operacao, aluno, nome):
    disciplina = db.inserir_disciplina(nome, 40)
    disciplina_id = disciplina["id"]
    aluno_id = aluno["id"]
    hoje = dia_util(date.today())
    avaliacao = db.inserir_avaliacao(disciplina_id, "P1", 40, periodo_id="p1")
    aula = db.inserir_aula(disciplina_id, hoje, "08:00", "09:00")
    if operacao != "matricular":
        db.matricular(aluno_id, disciplina_id)
    if operacao in ("lancar_nota", "apagar_nota"):
        db.lancar_nota(avaliacao["id"], aluno_id, 5)
    if operacao == "reativar_aula":
        db.atualizar_aula(aula["id"], status="cancelada")
    escritas = {
        "lancar_nota": ("PUT", f"/avaliacoes/{avaliacao['id']}/notas/{aluno_id}", {"valor": 8}, 204),
        "apagar_nota": ("DELETE", f"/avaliacoes/{avaliacao['id']}/notas/{aluno_id}", None, 204),
        "chamada": ("PUT", f"/disciplinas/{disciplina_id}/chamada",
                    {"data": hoje.isoformat(), "presencas": [{"aluno_id": aluno_id, "presente": True}]}, 204),
        "criar_aula": ("POST", f"/disciplinas/{disciplina_id}/aulas",
                       {"data": dia_util(hoje + timedelta(days=1)).isoformat()}, 201),
        "cancelar_aula": ("PATCH", f"/aulas/{aula['id']}", {"status": "cancelada"}, 200),
        "reativar_aula": ("PATCH", f"/aulas/{aula['id']}", {"status": "agendada"}, 200),
        "remarcar_aula": ("PATCH", f"/aulas/{aula['id']}", {"data": dia_util(hoje + timedelta(days=1)).isoformat()}, 200),
        "horario_aula": ("PATCH", f"/aulas/{aula['id']}", {"hora_inicio": "08:30", "hora_fim": "09:00"}, 200),
        "grade": ("PUT", f"/disciplinas/{disciplina_id}/grade",
                  {"itens": [{"dia_semana": dia_util(hoje).isoweekday(), "hora_inicio": "08:00", "hora_fim": "09:00"}]}, 200),
        "matricular": ("POST", f"/alunos/{aluno_id}/matricular/{disciplina_id}", None, 201),
        "desmatricular": ("DELETE", f"/alunos/{aluno_id}/matricular/{disciplina_id}", None, 204),
        "criar_avaliacao": ("POST", f"/disciplinas/{disciplina_id}/avaliacoes", {"nome": "Extra", "periodo_id": "p1"}, 201),
        "excluir_avaliacao": ("DELETE", f"/avaliacoes/{avaliacao['id']}", None, 204),
        "editar_disciplina": ("PATCH", f"/disciplinas/{disciplina_id}", {"carga_horaria": 60}, 200),
        "excluir_disciplina": ("DELETE", f"/disciplinas/{disciplina_id}", None, 204),
        "excluir_aluno": ("DELETE", f"/alunos/{aluno_id}", None, 204),
    }
    return disciplina, escritas[operacao]


def _leituras(disciplina_id, aluno_id, semestre_id):
    hoje = date.today()
    return [
        "/disciplinas", f"/disciplinas/{disciplina_id}/alunos", f"/alunos/{aluno_id}/disciplinas",
        f"/disciplinas/{disciplina_id}/avaliacoes", "/avaliacoes/pendentes",
        f"/alunos/{aluno_id}/boletim", f"/alunos/{aluno_id}/boletim.csv",
        f"/disciplinas/{disciplina_id}/grade", f"/disciplinas/{disciplina_id}/aulas",
        f"/disciplinas/{disciplina_id}/chamada?data={hoje.isoformat()}",
        f"/disciplinas/{disciplina_id}/frequencia", f"/disciplinas/{disciplina_id}/frequencia.csv",
        f"/alunos/{aluno_id}/frequencia", f"/alunos/{aluno_id}/situacao",
        f"/agenda?data={hoje.isoformat()}", f"/agenda/mes?mes={hoje.strftime('%Y-%m')}",
        f"/semestres/{semestre_id}/resumo", "/semestres", "/dashboard",
    ]


@pytest.mark.parametrize("operacao", [
    "lancar_nota", "apagar_nota", "chamada", "criar_aula", "cancelar_aula", "reativar_aula",
    "remarcar_aula", "horario_aula", "grade", "matricular", "desmatricular", "criar_avaliacao",
    "excluir_avaliacao", "editar_disciplina", "excluir_disciplina", "excluir_aluno",
])
def test_escrita_funciona_aberto_e_da_409_encerrado_sem_mudar_leituras(cliente, prof, semestre, operacao):
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    _, (metodo, url, dados, codigo) = _preparar_escrita(operacao, aluno, "Aberta")
    resposta = cliente.request(metodo, url, json=dados, headers=prof)
    assert resposta.status_code == codigo
    if operacao == "excluir_aluno":
        assert db.buscar_aluno(aluno["id"]) is None
        aluno = db.inserir_aluno("Ana", 20, "1", 0)
    disciplina, (metodo, url, dados, _) = _preparar_escrita(operacao, aluno, "Encerrada")
    if operacao == "excluir_aluno":
        # Só o cenário encerrado tem histórico; aluno com nota já não pode sair no aberto.
        avaliacao = db.listar_avaliacoes(disciplina["id"])[0]
        db.lancar_nota(avaliacao["id"], aluno["id"], 5)
    leituras = _leituras(disciplina["id"], aluno["id"], semestre["id"])
    antes = []
    for leitura in leituras:
        resposta = cliente.get(leitura, headers=prof)
        assert resposta.status_code == 200
        antes.append(resposta.content)
    assert cliente.post(f"/semestres/{semestre['id']}/encerrar", headers=prof).status_code == 200
    resposta = cliente.request(metodo, url, json=dados, headers=prof)
    assert resposta.status_code == 409
    detalhe = "Aluno tem historico em semestre encerrado" if operacao == "excluir_aluno" else "Semestre encerrado"
    assert resposta.json() == {"detail": detalhe}
    if operacao == "excluir_aluno":
        assert db.buscar_aluno(aluno["id"])["nome"] == "Ana"
        assert [linha["valor"] for linha in db.linhas_boletim(aluno["id"]) if linha["valor"] is not None] == [5]
    for leitura, conteudo in zip(leituras, antes):
        resposta = cliente.get(leitura, headers=prof)
        assert resposta.status_code == 200
        if leitura == "/avaliacoes/pendentes":
            assert resposta.json() == []
        elif leitura != "/semestres":
            assert resposta.content == conteudo
        else:
            assert resposta.json()[0]["encerrado_em"] is not None


def test_ids_de_avaliacao_e_aula_resolvem_semestre_da_disciplina(cliente, prof, semestre):
    antiga = db.inserir_disciplina("Antiga", 40)
    avaliacao_antiga = db.inserir_avaliacao(antiga["id"], "P1", 100)
    aula_antiga = db.inserir_aula(antiga["id"], date.today())
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], antiga["id"])
    assert cliente.post(f"/semestres/{semestre['id']}/encerrar", headers=prof).status_code == 200
    resposta = cliente.post("/semestres", json={
        "nome": "Novo", "inicio": date.today().isoformat(), "fim": (date.today() + timedelta(days=30)).isoformat(),
    }, headers=prof)
    assert resposta.status_code == 201
    nova = db.inserir_disciplina("Nova", 40)
    avaliacao_nova = db.inserir_avaliacao(nova["id"], "P1", 100)
    aula_nova = db.inserir_aula(nova["id"], date.today())
    db.matricular(aluno["id"], nova["id"])
    nota = {"valor": 8}
    resposta = cliente.put(f"/avaliacoes/{avaliacao_antiga['id']}/notas/{aluno['id']}", json=nota, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Semestre encerrado"}
    assert cliente.put(f"/avaliacoes/{avaliacao_nova['id']}/notas/{aluno['id']}", json=nota, headers=prof).status_code == 204
    dados = {"status": "cancelada"}
    resposta = cliente.patch(f"/aulas/{aula_antiga['id']}", json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Semestre encerrado"}
    assert cliente.patch(f"/aulas/{aula_nova['id']}", json=dados, headers=prof).status_code == 200
