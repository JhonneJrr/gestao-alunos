import db


def test_helpers_inserem_e_consultam():
    linha = db.executar_retornando(
        "INSERT INTO disciplinas (nome, carga_horaria) VALUES (%s, %s) RETURNING *", ("Python", 40)
    )
    assert linha["nome"] == "Python"
    assert db.consultar("SELECT * FROM disciplinas")[0]["id"] == linha["id"]
    assert db.consultar("SELECT COUNT(*) AS n FROM disciplinas", um=True)["n"] == 1
    assert db.consultar("SELECT * FROM disciplinas WHERE id = %s", (999,), um=True) is None
    assert db.executar("DELETE FROM disciplinas WHERE id = %s", (linha["id"],)) == 1
    assert db.executar("DELETE FROM disciplinas WHERE id = %s", (linha["id"],)) == 0


import pytest
from psycopg2.errors import ForeignKeyViolation, UniqueViolation


def test_tabelas_novas_existem():
    nomes = {l["tablename"] for l in db.consultar("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert {"usuarios", "avaliacoes", "notas", "aulas", "presencas", "avisos"} <= nomes


def test_usuario_inserir_buscar_e_normalizar_email():
    u = db.inserir_usuario("Prof@Escola.com", "hash", "professor", None)
    assert u["email"] == "prof@escola.com"
    assert db.buscar_usuario_por_email("PROF@escola.COM")["id"] == u["id"]
    assert db.buscar_usuario(u["id"])["perfil"] == "professor"
    assert db.buscar_usuario(999) is None


def test_usuario_email_duplicado_e_aluno_inexistente():
    db.inserir_usuario("a@a.com", "h", "professor", None)
    assert db.buscar_usuario_por_email("a@a.com")["perfil"] == "professor"
    with pytest.raises(UniqueViolation):
        db.inserir_usuario("A@a.com", "h", "professor", None)
    with pytest.raises(ForeignKeyViolation):
        db.inserir_usuario("b@b.com", "h", "aluno", 999)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    u = db.inserir_usuario("b@b.com", "h", "aluno", aluno["id"])
    assert u["aluno_id"] == aluno["id"]


def test_excluir_aluno_apaga_o_login_dele():
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    u = db.inserir_usuario("ana@a.com", "h", "aluno", aluno["id"])
    assert db.buscar_usuario_por_email("ana@a.com")["id"] == u["id"]
    db.excluir_aluno(aluno["id"])
    assert db.buscar_usuario_por_email("ana@a.com") is None
