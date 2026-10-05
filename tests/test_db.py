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
