from datetime import date, timedelta

import pytest
from psycopg2.errors import CheckViolation
from psycopg2.extras import RealDictCursor

import db
import regras
import seed


def horario(dia=2, inicio="08:00", fim="09:40"):
    return {"dia_semana": dia, "hora_inicio": inicio, "hora_fim": fim}


def grade(itens):
    # A grade devolve sala_id em cada item (nulo quando nao ha sala).
    return [{**item, "sala_id": None} for item in itens]


@pytest.mark.parametrize("metodo", ["GET", "PUT"])
def test_ocupacoes_permissoes(cliente, escola, professor_a, professor_b, criar_aluno_logado, metodo):
    _, aluno_headers = criar_aluno_logado()
    caminho = f"/professores/{professor_a['usuario']['id']}/ocupacoes"
    argumentos = {"json": {"itens": [horario()]}} if metodo == "PUT" else {}
    for headers, codigo in (
        ({}, 401), (aluno_headers, 403), (professor_b["headers"], 403),
        (professor_a["headers"], 200 if metodo == "GET" else 403), (escola, 200),
    ):
        resposta = cliente.request(metodo, caminho, headers=headers, **argumentos)
        assert resposta.status_code == codigo
        if codigo == 200:
            assert resposta.json() == ([{**horario(), "motivo": ""}] if metodo == "PUT" else [])
        else:
            assert resposta.json() == {"detail": "Não autenticado" if codigo == 401 else "Sem permissão"}


@pytest.mark.parametrize("metodo", ["GET", "PUT"])
def test_ocupacoes_id_que_nao_e_professor_da_404(cliente, escola, professor_a, criar_aluno_logado, metodo):
    aluno, _ = criar_aluno_logado()
    usuario_aluno = db.consultar("SELECT id FROM usuarios WHERE aluno_id = %s", (aluno["id"],), um=True)
    usuario_escola = db.buscar_usuario_por_email("prof@escola.com")
    argumentos = {"json": {"itens": []}} if metodo == "PUT" else {}
    for professor_id in (999, usuario_escola["id"], usuario_aluno["id"]):
        resposta = cliente.request(metodo, f"/professores/{professor_id}/ocupacoes", headers=escola, **argumentos)
        assert resposta.status_code == 404
        assert resposta.json() == {"detail": "Professor não encontrado"}
    resposta = cliente.request(
        metodo, f"/professores/{professor_a['usuario']['id']}/ocupacoes", headers=escola, **argumentos,
    )
    assert resposta.status_code == 200 and resposta.json() == []


def test_ocupacoes_put_troca_toda_lista_e_get_ordena(cliente, escola, professor_a):
    caminho = f"/professores/{professor_a['usuario']['id']}/ocupacoes"
    segunda = {**horario(1), "motivo": "Outra escola"}
    terca = {**horario(), "motivo": ""}
    tarde = {**horario(2, "14:00", "15:00"), "motivo": "Reunião"}
    resposta = cliente.put(caminho, json={"itens": [tarde, horario(), segunda]}, headers=escola)
    assert resposta.status_code == 200 and resposta.json() == [segunda, terca, tarde]
    consulta = cliente.get(caminho, headers=professor_a["headers"])
    assert consulta.status_code == 200 and consulta.json() == [segunda, terca, tarde]
    resposta = cliente.put(caminho, json={"itens": [segunda]}, headers=escola)
    assert resposta.status_code == 200 and resposta.json() == [segunda]
    assert db.listar_ocupacoes(professor_a["usuario"]["id"]) == [segunda]
    resposta = cliente.put(caminho, json={"itens": []}, headers=escola)
    assert resposta.status_code == 200 and resposta.json() == []
    consulta = cliente.get(caminho, headers=escola)
    assert consulta.status_code == 200 and consulta.json() == []


@pytest.mark.parametrize("itens", [
    [horario(fim="08:00")], [horario(fim="07:00")],
    [horario(0)], [horario(8)], [horario(inicio="8:00")], [horario(fim="24:00")],
    [{**horario(), "motivo": "x" * 101}],
    [horario(), horario(inicio="09:00", fim="10:00")],
    [horario(), horario(inicio="08:30", fim="09:00")],
    [horario(), horario()],
])
def test_ocupacoes_invalidas_da_422_sem_apagar(cliente, escola, professor_a, itens):
    caminho = f"/professores/{professor_a['usuario']['id']}/ocupacoes"
    anterior = {**horario(5), "motivo": "Outra escola"}
    salva = cliente.put(caminho, json={"itens": [anterior]}, headers=escola)
    assert salva.status_code == 200 and salva.json() == [anterior]
    resposta = cliente.put(caminho, json={"itens": itens}, headers=escola)
    assert resposta.status_code == 422
    assert db.listar_ocupacoes(professor_a["usuario"]["id"]) == [anterior]
    validos = [{**horario(), "motivo": "x" * 100}, {**horario(inicio="09:40", fim="10:00"), "motivo": ""}]
    corrigida = cliente.put(caminho, json={"itens": validos}, headers=escola)
    assert corrigida.status_code == 200 and corrigida.json() == validos


def test_ocupacoes_no_banco_troca_em_transacao_e_criacao_idempotente(professor_a):
    professor_id = professor_a["usuario"]["id"]
    anterior = {**horario(), "motivo": "Outra escola"}
    db.salvar_ocupacoes(professor_id, [anterior])
    assert db.listar_ocupacoes(professor_id) == [anterior]
    with pytest.raises(CheckViolation):
        db.salvar_ocupacoes(professor_id, [{**horario(3), "motivo": ""}, {**horario(8), "motivo": ""}])
    assert db.listar_ocupacoes(professor_id) == [anterior]
    db.criar_tabelas()
    db.criar_tabelas()
    assert db.listar_ocupacoes(professor_id) == [anterior]
    db.executar("DELETE FROM usuarios WHERE id = %s", (professor_id,))
    assert db.listar_ocupacoes(professor_id) == []


def test_ocupacoes_choque_com_grade_da_409_sem_gravar(cliente, escola, professor_a):
    disciplina_id = professor_a["disciplina"]["id"]
    caminho_grade = f"/disciplinas/{disciplina_id}/grade"
    salva = cliente.put(caminho_grade, json={"itens": [horario()]}, headers=escola)
    assert salva.status_code == 200 and salva.json()["itens"] == grade([horario()])
    aulas = db.listar_aulas(disciplina_id)
    caminho = f"/professores/{professor_a['usuario']['id']}/ocupacoes"
    anterior = {**horario(5), "motivo": "Reunião"}
    salva = cliente.put(caminho, json={"itens": [anterior]}, headers=escola)
    assert salva.status_code == 200 and salva.json() == [anterior]
    resposta = cliente.put(caminho, json={"itens": [horario(1), horario(inicio="09:00", fim="10:00")]}, headers=escola)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Professor A já dá Disciplina A neste horário (terça, 08:00–09:40)."}
    assert db.listar_ocupacoes(professor_a["usuario"]["id"]) == [anterior]
    assert db.listar_grade(disciplina_id) == grade([horario()])
    assert db.listar_aulas(disciplina_id) == aulas
    encosta = {**horario(inicio="09:40", fim="10:00"), "motivo": ""}
    resposta = cliente.put(caminho, json={"itens": [encosta]}, headers=escola)
    assert resposta.status_code == 200 and resposta.json() == [encosta]


@pytest.mark.parametrize("rota", ["/professores", "/portal/estado"])
def test_ocupacoes_listadas_em_uma_consulta(cliente, escola, professor_a, professor_b, monkeypatch, rota):
    ocupacao = {**horario(), "motivo": "Outra escola"}
    db.salvar_ocupacoes(professor_a["usuario"]["id"], [ocupacao])
    consultas = []
    getconn = db._pool.getconn

    class CursorContador(RealDictCursor):
        def execute(self, sql, *args, **kwargs):
            if "FROM professor_ocupacoes" in str(sql):
                consultas.append(sql)
            return super().execute(sql, *args, **kwargs)

    def contar_conexao(*args, **kwargs):
        conexao = getconn(*args, **kwargs)
        monkeypatch.setattr(conexao, "cursor_factory", CursorContador)
        return conexao

    monkeypatch.setattr(db._pool, "getconn", contar_conexao)
    for quantidade in (2, 5):
        if quantidade == 5:
            for numero in range(3):
                db.inserir_usuario(f"extra{numero}@escola.com", professor_a["usuario"]["senha_hash"], "professor", None)
        consultas.clear()
        resposta = cliente.get(rota, headers=escola)
        assert resposta.status_code == 200
        professores = resposta.json() if rota == "/professores" else resposta.json()["professores"]
        assert len(professores) == quantidade
        por_id = {p["id"]: p for p in professores}
        assert por_id[professor_a["usuario"]["id"]]["ocupacoes"] == [ocupacao]
        assert por_id[professor_b["usuario"]["id"]]["ocupacoes"] == []
        assert len(consultas) == 1


def test_portal_ocupacoes_preserva_recorte_por_perfil(cliente, escola, professor_a, professor_b, criar_aluno_logado):
    aluno, aluno_headers = criar_aluno_logado()
    ocupacao = {**horario(), "motivo": "Outra escola"}
    db.salvar_ocupacoes(professor_a["usuario"]["id"], [ocupacao])
    db.salvar_ocupacoes(professor_b["usuario"]["id"], [{**horario(3), "motivo": "Reunião"}])
    db.matricular(aluno["id"], professor_a["disciplina"]["id"])
    for headers, ids in (
        (escola, [professor_a["usuario"]["id"], professor_b["usuario"]["id"]]),
        (professor_a["headers"], [professor_a["usuario"]["id"]]), (aluno_headers, []),
    ):
        resposta = cliente.get("/portal/estado", headers=headers)
        assert resposta.status_code == 200
        professores = resposta.json()["professores"]
        assert [p["id"] for p in professores] == ids
        if professores:
            assert professores[0]["ocupacoes"] == [ocupacao]


@pytest.mark.parametrize("motivo, nome, mensagem", [
    ("Outra escola", "Professor A", "Choca com um horário ocupado de Professor A (terça, 08:00–09:40: Outra escola)."),
    ("", "Professor A", "Choca com um horário ocupado de Professor A (terça, 08:00–09:40)."),
    ("", None, "Choca com um horário ocupado de a@escola.com (terça, 08:00–09:40)."),
])
def test_grade_choque_com_ocupacao_preserva_grade_e_aulas(cliente, escola, professor_a, motivo, nome, mensagem):
    professor_id = professor_a["usuario"]["id"]
    db.executar("UPDATE usuarios SET nome = %s WHERE id = %s", (nome, professor_id))
    db.salvar_ocupacoes(professor_id, [{**horario(), "motivo": motivo}])
    caminho = f"/disciplinas/{professor_a['disciplina']['id']}/grade"
    anterior = horario(5)
    salva = cliente.put(caminho, json={"itens": [anterior]}, headers=escola)
    assert salva.status_code == 200 and salva.json()["itens"] == grade([anterior])
    aulas = db.listar_aulas(professor_a["disciplina"]["id"])
    resposta = cliente.put(caminho, json={"itens": [horario(inicio="09:00", fim="10:00")]}, headers=escola)
    assert resposta.status_code == 409 and resposta.json() == {"detail": mensagem}
    assert db.listar_grade(professor_a["disciplina"]["id"]) == grade([anterior])
    assert db.listar_aulas(professor_a["disciplina"]["id"]) == aulas
    for encosta in (horario(inicio="07:00", fim="08:00"), horario(inicio="09:40", fim="10:00")):
        resposta = cliente.put(caminho, json={"itens": [encosta]}, headers=escola)
        assert resposta.status_code == 200 and resposta.json()["itens"] == grade([encosta])


def test_grade_choque_com_mesmo_professor_e_aceita_professor_diferente(cliente, escola, professor_a, professor_b):
    caminho = f"/disciplinas/{professor_a['disciplina']['id']}/grade"
    salva = cliente.put(caminho, json={"itens": [horario()]}, headers=escola)
    assert salva.status_code == 200 and salva.json()["itens"] == grade([horario()])
    outra = db.inserir_disciplina("Redes", 40, professor_a["usuario"]["id"])
    caminho_outra = f"/disciplinas/{outra['id']}/grade"
    anterior = horario(5)
    salva = cliente.put(caminho_outra, json={"itens": [anterior]}, headers=escola)
    assert salva.status_code == 200 and salva.json()["itens"] == grade([anterior])
    aulas = db.listar_aulas(outra["id"])
    resposta = cliente.put(caminho_outra, json={"itens": [horario(inicio="09:00", fim="10:00")]}, headers=escola)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Professor A já dá Disciplina A neste horário (terça, 08:00–09:40)."}
    assert db.listar_grade(outra["id"]) == grade([anterior])
    assert db.listar_aulas(outra["id"]) == aulas
    encosta = horario(inicio="09:40", fim="10:00")
    resposta = cliente.put(caminho_outra, json={"itens": [encosta]}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["itens"] == grade([encosta])
    resposta = cliente.put(
        f"/disciplinas/{professor_b['disciplina']['id']}/grade", json={"itens": [horario()]}, headers=escola,
    )
    assert resposta.status_code == 200 and resposta.json()["itens"] == grade([horario()])
    repetida = cliente.put(caminho, json={"itens": [horario()]}, headers=escola)
    assert repetida.status_code == 200 and repetida.json()["itens"] == grade([horario()])


@pytest.mark.parametrize("fonte, mensagem", [
    ("ocupacao", "Choca com um horário ocupado de Professor B (terça, 08:00–09:40: Outra escola)."),
    ("disciplina", "Professor B já dá Disciplina B neste horário (terça, 08:00–09:40)."),
])
def test_patch_professor_choque_nao_grava_nenhum_campo(cliente, escola, professor_a, professor_b, fonte, mensagem):
    disciplina_id = professor_a["disciplina"]["id"]
    salva = cliente.put(f"/disciplinas/{disciplina_id}/grade", json={"itens": [horario()]}, headers=escola)
    assert salva.status_code == 200 and salva.json()["itens"] == grade([horario()])
    if fonte == "ocupacao":
        db.salvar_ocupacoes(professor_b["usuario"]["id"], [{**horario(), "motivo": "Outra escola"}])
    else:
        db.salvar_grade(professor_b["disciplina"]["id"], [horario()])
    anterior = db.buscar_disciplina(disciplina_id)
    aulas = db.listar_aulas(disciplina_id)
    caminho = f"/disciplinas/{disciplina_id}"
    dados = {"professor_id": professor_b["usuario"]["id"], "nome": "Novo nome", "carga_horaria": 60}
    resposta = cliente.patch(caminho, json=dados, headers=escola)
    assert resposta.status_code == 409 and resposta.json() == {"detail": mensagem}
    assert db.buscar_disciplina(disciplina_id) == anterior
    assert db.listar_grade(disciplina_id) == grade([horario()])
    assert db.listar_aulas(disciplina_id) == aulas
    removido = cliente.patch(caminho, json={"professor_id": None}, headers=escola)
    assert removido.status_code == 200 and removido.json()["professor_id"] is None
    if fonte == "ocupacao":
        db.salvar_ocupacoes(professor_b["usuario"]["id"], [])
    else:
        db.salvar_grade(professor_b["disciplina"]["id"], [horario(3)])
    corrigida = cliente.patch(caminho, json=dados, headers=escola)
    assert corrigida.status_code == 200
    assert all(corrigida.json()[campo] == valor for campo, valor in dados.items())


def test_choque_so_considera_disciplinas_do_mesmo_semestre(cliente, escola, professor_a, semestre):
    db.salvar_grade(professor_a["disciplina"]["id"], [horario()])
    assert db.listar_grade(professor_a["disciplina"]["id"]) == grade([horario()])
    db.encerrar_semestre(semestre["id"])
    caminho = f"/professores/{professor_a['usuario']['id']}/ocupacoes"
    ocupacao = {**horario(), "motivo": "Outra escola"}
    sem_ativo = cliente.put(caminho, json={"itens": [ocupacao]}, headers=escola)
    assert sem_ativo.status_code == 200 and sem_ativo.json() == [ocupacao]
    hoje = date.today()
    db.inserir_semestre("Novo", hoje, hoje + timedelta(days=30))
    resposta = cliente.put(caminho, json={"itens": [ocupacao]}, headers=escola)
    assert resposta.status_code == 200 and resposta.json() == [ocupacao]
    resposta = cliente.put(caminho, json={"itens": []}, headers=escola)
    assert resposta.status_code == 200 and resposta.json() == []
    nova = db.inserir_disciplina("Redes", 40, professor_a["usuario"]["id"])
    resposta = cliente.put(f"/disciplinas/{nova['id']}/grade", json={"itens": [horario()]}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["itens"] == grade([horario()])
    sem_professor = db.inserir_disciplina("Sem professor", 40)
    resposta = cliente.put(f"/disciplinas/{sem_professor['id']}/grade", json={"itens": [horario()]}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["itens"] == grade([horario()])
    resposta = cliente.put(f"/disciplinas/{nova['id']}/grade", json={"itens": []}, headers=escola)
    assert resposta.status_code == 200 and resposta.json()["itens"] == grade([])
    resposta = cliente.patch(
        f"/disciplinas/{sem_professor['id']}", json={"professor_id": professor_a["usuario"]["id"]}, headers=escola,
    )
    assert resposta.status_code == 200 and resposta.json()["professor_id"] == professor_a["usuario"]["id"]


@pytest.mark.parametrize("dia, nome_dia", [(1, "segunda"), (2, "terça"), (3, "quarta"), (4, "quinta"), (5, "sexta"), (6, "sábado"), (7, "domingo")])
def test_regra_pura_primeiro_choque_e_intervalos(dia, nome_dia):
    professor = {"nome": "Carlos", "email": "carlos@escola.com"}
    ocupacoes = [{**horario(dia), "motivo": "Outra escola"}]
    outras = [{**horario(dia), "disciplina_nome": "Redes"}]
    candidata = [horario(dia, "07:00", "10:00")]
    assert regras.choque_grade(candidata, ocupacoes, outras, professor) == (
        f"Choca com um horário ocupado de Carlos ({nome_dia}, 08:00–09:40: Outra escola)."
    )
    assert regras.choque_grade(candidata, [], outras, professor) == (
        f"Carlos já dá Redes neste horário ({nome_dia}, 08:00–09:40)."
    )
    assert regras.choque_grade([horario(dia, "09:40", "10:00")], ocupacoes, outras, professor) is None
    assert regras.choque_grade([horario(1 if dia != 1 else 2)], ocupacoes, outras, professor) is None
    assert candidata == [horario(dia, "07:00", "10:00")]
    assert ocupacoes == [{**horario(dia), "motivo": "Outra escola"}]
    assert outras == [{**horario(dia), "disciplina_nome": "Redes"}]


def test_seed_limpa_ocupacoes_e_carlos_nao_tem_choque(monkeypatch):
    monkeypatch.delenv("SEED_SENHA", raising=False)
    seed.popular()
    carlos = db.buscar_usuario_por_email("prof@escola.com")
    ocupacao = {**horario(1, "08:00", "12:00"), "motivo": "Outra escola"}
    assert db.listar_ocupacoes(carlos["id"]) == [ocupacao]
    db.salvar_ocupacoes(carlos["id"], [ocupacao, {**horario(7), "motivo": "Teste"}])
    assert len(db.listar_ocupacoes(carlos["id"])) == 2
    seed.popular()
    carlos = db.buscar_usuario_por_email("prof@escola.com")
    assert db.listar_ocupacoes(carlos["id"]) == [ocupacao]
    assert db.consultar("SELECT COUNT(*) AS n FROM professor_ocupacoes", um=True)["n"] == 1
    disciplinas = db.listar_disciplinas(professor_id=carlos["id"])["itens"]
    assert len(disciplinas) == 2
    for disciplina in disciplinas:
        grade = db.listar_grade(disciplina["id"])
        assert len(grade) == 2
        outras = db.grades_do_professor(carlos["id"], disciplina["semestre_id"], disciplina["id"])
        assert regras.choque_grade(grade, [ocupacao], outras, carlos) is None
