"""
CAMADA DE BANCO (db.py)  —  ESQUELETO, implemente você mesmo
============================================================

Esta é a ÚNICA parte do projeto que "fala SQL". As rotas (main.py) nunca
escrevem SQL: elas chamam as funções daqui. Essa separação em camadas é o
coração do módulo.

REGRA DE OURO (segurança): os VALORES que vêm do cliente vão SEMPRE como %s
+ tupla de parâmetros. Nunca concatene dados do usuário na string SQL
(isso abre SQL Injection).

Ordem sugerida de implementação:
  1. Configuração + conectar()      -> abrir conexão com o PostgreSQL
  2. criar_tabelas()                -> criar alunos, disciplinas, matriculas
  3. CRUD de alunos                 -> inserir / listar / buscar / atualizar / excluir
  4. CRUD de disciplinas            (Desafio 2)
  5. matrículas + JOIN              (Desafio 3)

O modelo de dados (as 3 tabelas) está definido em `esquema.sql` — use como
referência ao escrever criar_tabelas().
"""

import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()

CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "dbname": os.getenv("DB_NAME", "gestao_alunos"),
    "user": os.getenv("DB_USER", "curso"),
    "password": os.getenv("DB_PASSWORD", "senha123"),
}


def conectar():
    # Nuvem (Neon/Render) entrega uma URL pronta; local usa o CONFIG de cima
    url = os.getenv("DATABASE_URL")
    if url:
        return psycopg2.connect(url, cursor_factory=RealDictCursor)
    return psycopg2.connect(cursor_factory=RealDictCursor, **CONFIG)


# --------------------------------------------------------------------------
# HELPERS — abrem, executam e fecham a conexao (usados pelas funcoes novas)
# --------------------------------------------------------------------------

def consultar(sql, valores=(), um=False):
    conexao = conectar()
    try:
        cursor = conexao.cursor()
        cursor.execute(sql, valores)
        return cursor.fetchone() if um else cursor.fetchall()
    finally:
        conexao.close()


def executar(sql, valores=()):
    conexao = conectar()
    try:
        cursor = conexao.cursor()
        cursor.execute(sql, valores)
        conexao.commit()
        return cursor.rowcount
    finally:
        conexao.close()


def executar_retornando(sql, valores=()):
    conexao = conectar()
    try:
        cursor = conexao.cursor()
        cursor.execute(sql, valores)
        linha = cursor.fetchone()
        conexao.commit()
        return linha
    finally:
        conexao.close()


def criar_tabelas():
    conexao = conectar()
    cursor = conexao.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS alunos (
            id        SERIAL PRIMARY KEY,
            nome      VARCHAR(100) NOT NULL,
            idade     INTEGER,
            matricula VARCHAR(20) UNIQUE NOT NULL,
            media     NUMERIC(4,2) DEFAULT 0
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS disciplinas (
            id            SERIAL PRIMARY KEY,
            nome          VARCHAR(100) NOT NULL UNIQUE,
            carga_horaria INTEGER NOT NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS matriculas (
            id            SERIAL PRIMARY KEY,
            aluno_id      INTEGER REFERENCES alunos(id) ON DELETE CASCADE,
            disciplina_id INTEGER REFERENCES disciplinas(id) ON DELETE CASCADE,
            UNIQUE (aluno_id, disciplina_id)
        )
    """)

    conexao.commit()
    cursor.close()
    conexao.close()


# --------------------------------------------------------------------------
# CRUD de ALUNOS
# --------------------------------------------------------------------------

def inserir_aluno(nome, idade, matricula, media=0):
    conexao = conectar()
    cursor = conexao.cursor()
    cursor.execute(
        """
        INSERT INTO alunos (nome, idade, matricula, media)
        VALUES (%s, %s, %s, %s)
        RETURNING *
        """,
        (nome, idade, matricula, media),
    )
    aluno = cursor.fetchone()
    conexao.commit()
    cursor.close()
    conexao.close()
    return aluno


def listar_alunos(idade_minima=None, media_minima=None, q=None):
    conexao = conectar()
    cursor = conexao.cursor()

    condicoes = []
    valores = []

    if idade_minima is not None:
        condicoes.append("idade >= %s")
        valores.append(idade_minima)

    if media_minima is not None:
        condicoes.append("media >= %s")
        valores.append(media_minima)

    if q is not None:
        condicoes.append("nome ILIKE %s")
        valores.append(f"%{q}%")

    sql = "SELECT * FROM alunos"
    if condicoes:
        sql += " WHERE " + " AND ".join(condicoes)
    sql += " ORDER BY id"

    cursor.execute(sql, valores)
    alunos = cursor.fetchall()
    cursor.close()
    conexao.close()
    return alunos


def buscar_aluno(aluno_id):
    conexao = conectar()
    cursor = conexao.cursor()
    cursor.execute("SELECT * FROM alunos WHERE id = %s", (aluno_id,))
    aluno = cursor.fetchone()
    cursor.close()
    conexao.close()
    return aluno


def atualizar_aluno(aluno_id, **campos):
    conexao = conectar()
    cursor = conexao.cursor()

    colunas = ", ".join(f"{coluna} = %s" for coluna in campos)
    valores = list(campos.values())
    valores.append(aluno_id)

    cursor.execute(
        f"UPDATE alunos SET {colunas} WHERE id = %s RETURNING *",
        valores,
    )
    aluno = cursor.fetchone()
    conexao.commit()
    cursor.close()
    conexao.close()
    return aluno


def excluir_aluno(aluno_id):
    conexao = conectar()
    cursor = conexao.cursor()
    cursor.execute("DELETE FROM alunos WHERE id = %s", (aluno_id,))
    excluido = cursor.rowcount > 0
    conexao.commit()
    cursor.close()
    conexao.close()
    return excluido


# --------------------------------------------------------------------------
# CRUD de DISCIPLINAS  (Desafio 2)
# --------------------------------------------------------------------------

def inserir_disciplina(nome, carga_horaria):
    conexao = conectar()
    cursor = conexao.cursor()
    cursor.execute(
        """
        INSERT INTO disciplinas (nome, carga_horaria)
        VALUES (%s, %s)
        RETURNING *
        """,
        (nome, carga_horaria),
    )
    disciplina = cursor.fetchone()
    conexao.commit()
    cursor.close()
    conexao.close()
    return disciplina


def listar_disciplinas():
    conexao = conectar()
    cursor = conexao.cursor()
    cursor.execute("SELECT * FROM disciplinas ORDER BY id")
    disciplinas = cursor.fetchall()
    cursor.close()
    conexao.close()
    return disciplinas


def buscar_disciplina(disciplina_id):
    conexao = conectar()
    cursor = conexao.cursor()
    cursor.execute("SELECT * FROM disciplinas WHERE id = %s", (disciplina_id,))
    disciplina = cursor.fetchone()
    cursor.close()
    conexao.close()
    return disciplina


def excluir_disciplina(disciplina_id):
    conexao = conectar()
    cursor = conexao.cursor()
    cursor.execute("DELETE FROM disciplinas WHERE id = %s", (disciplina_id,))
    excluido = cursor.rowcount > 0
    conexao.commit()
    cursor.close()
    conexao.close()
    return excluido


# --------------------------------------------------------------------------
# MATRÍCULAS — relacionamento aluno <-> disciplina  (Desafio 3)
# --------------------------------------------------------------------------

def matricular(aluno_id, disciplina_id):
    conexao = conectar()
    cursor = conexao.cursor()
    cursor.execute(
        """
        INSERT INTO matriculas (aluno_id, disciplina_id)
        VALUES (%s, %s)
        ON CONFLICT DO NOTHING
        """,
        (aluno_id, disciplina_id),
    )
    conexao.commit()
    cursor.close()
    conexao.close()


def disciplinas_do_aluno(aluno_id):
    conexao = conectar()
    cursor = conexao.cursor()
    cursor.execute(
        """
        SELECT disciplinas.*
        FROM disciplinas
        JOIN matriculas ON matriculas.disciplina_id = disciplinas.id
        WHERE matriculas.aluno_id = %s
        ORDER BY disciplinas.id
        """,
        (aluno_id,),
    )
    disciplinas = cursor.fetchall()
    cursor.close()
    conexao.close()
    return disciplinas
