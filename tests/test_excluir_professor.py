from datetime import date

import pytest

import auth
import db


@pytest.fixture
def professor_sem_vinculos(cliente, escola):
    resposta = cliente.post(
        "/professores", json={"nome": "Carlos", "email": "carlos@escola.com"}, headers=escola,
    )
    assert resposta.status_code == 201
    return resposta.json()


@pytest.mark.parametrize("encerrado", [False, True])
def test_escola_exclui_professor_sem_vinculos(cliente, escola, professor_sem_vinculos, semestre, encerrado):
    professor_id = professor_sem_vinculos["id"]
    antes = cliente.get("/professores", headers=escola)
    assert antes.status_code == 200
    assert [item["id"] for item in antes.json()] == [professor_id]
    assert db.buscar_usuario(professor_id)["perfil"] == "professor"
    if encerrado:
        db.encerrar_semestre(semestre["id"])

    resposta = cliente.delete(f"/professores/{professor_id}", headers=escola)

    assert resposta.status_code == 204
    assert resposta.content == b""
    depois = cliente.get("/professores", headers=escola)
    assert depois.status_code == 200 and depois.json() == []
    assert db.buscar_usuario(professor_id) is None


def test_professor_com_disciplina_nao_e_excluido(cliente, escola, professor_a):
    professor_id = professor_a["usuario"]["id"]
    disciplina_id = professor_a["disciplina"]["id"]
    assert db.professor_da_disciplina(disciplina_id) == professor_id

    resposta = cliente.delete(f"/professores/{professor_id}", headers=escola)

    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Professor tem disciplinas; troque o professor delas antes de excluir."}
    assert db.buscar_usuario(professor_id) == professor_a["usuario"]
    assert db.professor_da_disciplina(disciplina_id) == professor_id
    listagem = cliente.get("/professores", headers=escola)
    assert listagem.status_code == 200
    assert [item["id"] for item in listagem.json()] == [professor_id]


def test_excluir_professor_apaga_ocupacoes(cliente, escola, professor_sem_vinculos):
    professor_id = professor_sem_vinculos["id"]
    ocupacao = {"dia_semana": 2, "hora_inicio": "08:00", "hora_fim": "09:00", "motivo": "Reunião"}
    db.salvar_ocupacoes(professor_id, [ocupacao])
    assert db.listar_ocupacoes(professor_id) == [ocupacao]
    assert db.buscar_usuario(professor_id)["perfil"] == "professor"

    resposta = cliente.delete(f"/professores/{professor_id}", headers=escola)

    assert resposta.status_code == 204 and resposta.content == b""
    assert db.listar_ocupacoes(professor_id) == []
    assert db.buscar_usuario(professor_id) is None


def test_excluir_professor_inexistente_da_404(cliente, escola, professor_sem_vinculos):
    professor_id = professor_sem_vinculos["id"]
    assert db.buscar_usuario(professor_id)["perfil"] == "professor"
    assert db.buscar_usuario(999) is None

    resposta = cliente.delete("/professores/999", headers=escola)

    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Professor não encontrado"}
    assert db.buscar_usuario(professor_id)["id"] == professor_id
    assert cliente.delete(f"/professores/{professor_id}", headers=escola).status_code == 204


@pytest.mark.parametrize("perfil", ["escola", "aluno"])
def test_excluir_usuario_que_nao_e_professor_da_404(cliente, escola, professor_sem_vinculos, criar_aluno_logado, perfil):
    if perfil == "escola":
        usuario = db.buscar_usuario_por_email("prof@escola.com")
    else:
        criar_aluno_logado()
        usuario = db.buscar_usuario_por_email("ana@escola.com")
    assert usuario["perfil"] == perfil

    resposta = cliente.delete(f"/professores/{usuario['id']}", headers=escola)

    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Professor não encontrado"}
    assert db.buscar_usuario(usuario["id"]) == usuario
    assert cliente.delete(f"/professores/{professor_sem_vinculos['id']}", headers=escola).status_code == 204


@pytest.mark.parametrize("perfil, codigo", [("professor", 403), ("aluno", 403), (None, 401)])
def test_excluir_professor_exige_escola(cliente, escola, professor_sem_vinculos, criar_aluno_logado, perfil, codigo):
    professor_id = professor_sem_vinculos["id"]
    usuario = db.buscar_usuario(professor_id)
    assert usuario["perfil"] == "professor"
    if perfil == "professor":
        headers = {"Authorization": f"Bearer {auth.criar_token(usuario)}"}
    elif perfil == "aluno":
        _, headers = criar_aluno_logado()
    else:
        headers = {}

    resposta = cliente.delete(f"/professores/{professor_id}", headers=headers)

    assert resposta.status_code == codigo
    assert resposta.json() == {"detail": "Não autenticado" if codigo == 401 else "Sem permissão"}
    assert db.buscar_usuario(professor_id) == usuario
    permitida = cliente.delete(f"/professores/{professor_id}", headers=escola)
    assert permitida.status_code == 204 and permitida.content == b""


def test_excluir_professor_preserva_aviso_sem_autor(cliente, escola, professor_sem_vinculos):
    professor_id = professor_sem_vinculos["id"]
    aviso = db.inserir_aviso("Aviso", "Mensagem", date.today(), autor_id=professor_id)
    assert db.buscar_aviso(aviso["id"])["autor_id"] == professor_id

    resposta = cliente.delete(f"/professores/{professor_id}", headers=escola)

    assert resposta.status_code == 204
    salvo = db.buscar_aviso(aviso["id"])
    assert salvo["titulo"] == "Aviso" and salvo["mensagem"] == "Mensagem"
    assert salvo["autor_id"] is None


def test_excluir_professor_apaga_pedido_com_cascata(cliente, escola, professor_a):
    professor_id = professor_a["usuario"]["id"]
    disciplina_id = professor_a["disciplina"]["id"]
    pedido = db.inserir_pedido(professor_id, disciplina_id, date.today(), "08:00", "09:00", None, "Aula extra")
    assert db.buscar_pedido(pedido["id"])["professor_id"] == professor_id
    db.atualizar_disciplina(disciplina_id, professor_id=None)

    resposta = cliente.delete(f"/professores/{professor_id}", headers=escola)

    assert resposta.status_code == 204
    assert db.buscar_disciplina(disciplina_id)["id"] == disciplina_id
    assert db.consultar("SELECT id FROM pedidos_aula WHERE id = %s", (pedido["id"],), um=True) is None


def test_pedido_sem_cascata_bloqueia_exclusao_sem_apagar_vinculos(cliente, escola, professor_a):
    professor_id = professor_a["usuario"]["id"]
    disciplina_id = professor_a["disciplina"]["id"]
    pedido = db.inserir_pedido(professor_id, disciplina_id, date.today(), "08:00", "09:00", None, "Aula extra")
    db.atualizar_disciplina(disciplina_id, professor_id=None)
    ocupacao = {"dia_semana": 2, "hora_inicio": "10:00", "hora_fim": "11:00", "motivo": "Reunião"}
    db.salvar_ocupacoes(professor_id, [ocupacao])
    aviso = db.inserir_aviso("Aviso", "Mensagem", date.today(), autor_id=professor_id)
    assert db.buscar_pedido(pedido["id"])["professor_id"] == professor_id
    assert db.listar_ocupacoes(professor_id) == [ocupacao]
    assert db.buscar_aviso(aviso["id"])["autor_id"] == professor_id
    db.executar("ALTER TABLE pedidos_aula DROP CONSTRAINT pedidos_aula_professor_id_fkey")
    try:
        db.executar("ALTER TABLE pedidos_aula ADD CONSTRAINT pedidos_aula_professor_id_fkey FOREIGN KEY (professor_id) REFERENCES usuarios(id)")

        resposta = cliente.delete(f"/professores/{professor_id}", headers=escola)

        assert resposta.status_code == 409
        assert resposta.json() == {"detail": "Professor tem pedidos de aula ou avisos; não é possível excluir."}
        assert db.buscar_usuario(professor_id) == professor_a["usuario"]
        assert db.buscar_pedido(pedido["id"])["professor_id"] == professor_id
        assert db.listar_ocupacoes(professor_id) == [ocupacao]
        assert db.buscar_aviso(aviso["id"])["autor_id"] == professor_id
    finally:
        db.executar("ALTER TABLE pedidos_aula DROP CONSTRAINT IF EXISTS pedidos_aula_professor_id_fkey")
        db.executar("ALTER TABLE pedidos_aula ADD CONSTRAINT pedidos_aula_professor_id_fkey FOREIGN KEY (professor_id) REFERENCES usuarios(id) ON DELETE CASCADE")
    permitida = cliente.delete(f"/professores/{professor_id}", headers=escola)
    assert permitida.status_code == 204
