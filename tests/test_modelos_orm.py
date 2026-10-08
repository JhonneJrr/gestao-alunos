"""Detecta tabelas, colunas ou restricoes divergentes do banco de teste real."""

from sqlalchemy import inspect

import db
from models import Base


def test_modelos_correspondem_ao_banco_criado(banco_limpo):
    # banco_limpo chama criar_tabelas usando somente TEST_DATABASE_URL.
    engine = db._obter_engine()
    inspetor = inspect(engine)
    tabelas = Base.metadata.tables
    assert {"regra_avaliacao", "conselho", "pedidos_aula"} <= set(tabelas)
    assert set(tabelas) == set(inspetor.get_table_names(schema="public"))

    for nome, tabela in tabelas.items():
        colunas = {coluna["name"]: coluna for coluna in inspetor.get_columns(nome, schema="public")}
        assert set(tabela.columns.keys()) == set(colunas), nome
        for coluna in tabela.columns:
            real = colunas[coluna.name]
            assert coluna.nullable == real["nullable"], (nome, coluna.name)
            assert coluna.type.compile(dialect=engine.dialect) == real["type"].compile(
                dialect=engine.dialect
            ), (nome, coluna.name)

        primaria = inspetor.get_pk_constraint(nome, schema="public")
        assert [coluna.name for coluna in tabela.primary_key.columns] == primaria["constrained_columns"], nome

        fks_modelo = {
            (tuple(coluna.name for coluna in fk.columns),
             tuple(elemento.column.table.name for elemento in fk.elements),
             tuple(elemento.column.name for elemento in fk.elements),
             fk.ondelete or "NO ACTION")
            for fk in tabela.foreign_key_constraints
        }
        fks_banco = {
            (tuple(fk["constrained_columns"]),
             (fk["referred_table"],) * len(fk["referred_columns"]),
             tuple(fk["referred_columns"]),
             fk["options"].get("ondelete") or "NO ACTION")
            for fk in inspetor.get_foreign_keys(nome, schema="public")
        }
        assert fks_modelo == fks_banco, nome
