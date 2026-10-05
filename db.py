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


def listar_paginado(tabela, condicoes, valores, ordem, pagina, tamanho):
    # tabela e ordem sao constantes internas (nunca vem do cliente)
    onde = (" WHERE " + " AND ".join(condicoes)) if condicoes else ""
    total = consultar(f"SELECT COUNT(*) AS n FROM {tabela}{onde}", tuple(valores), um=True)["n"]
    itens = consultar(
        f"SELECT * FROM {tabela}{onde} ORDER BY {ordem} LIMIT %s OFFSET %s",
        tuple(valores) + (tamanho, (pagina - 1) * tamanho),
    )
    return {"itens": itens, "total": total, "pagina": pagina, "tamanho": tamanho}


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

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id         SERIAL PRIMARY KEY,
            email      VARCHAR(120) UNIQUE NOT NULL,
            senha_hash TEXT NOT NULL,
            perfil     VARCHAR(10) NOT NULL CHECK (perfil IN ('professor', 'aluno')),
            aluno_id   INTEGER UNIQUE REFERENCES alunos(id) ON DELETE CASCADE
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS avaliacoes (
            id            SERIAL PRIMARY KEY,
            disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
            nome          VARCHAR(100) NOT NULL,
            peso          INTEGER NOT NULL CHECK (peso > 0 AND peso <= 100)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notas (
            avaliacao_id INTEGER REFERENCES avaliacoes(id) ON DELETE CASCADE,
            aluno_id     INTEGER REFERENCES alunos(id) ON DELETE CASCADE,
            valor        NUMERIC(4,2) NOT NULL CHECK (valor >= 0 AND valor <= 10),
            PRIMARY KEY (avaliacao_id, aluno_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS aulas (
            id            SERIAL PRIMARY KEY,
            disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
            data          DATE NOT NULL,
            UNIQUE (disciplina_id, data)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS presencas (
            aula_id  INTEGER REFERENCES aulas(id) ON DELETE CASCADE,
            aluno_id INTEGER REFERENCES alunos(id) ON DELETE CASCADE,
            presente BOOLEAN NOT NULL,
            PRIMARY KEY (aula_id, aluno_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS avisos (
            id       SERIAL PRIMARY KEY,
            titulo   VARCHAR(100) NOT NULL,
            mensagem TEXT NOT NULL,
            data     DATE NOT NULL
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


def listar_alunos(idade_minima=None, media_minima=None, q=None, pagina=1, tamanho=10):
    condicoes = []
    valores = []
    if idade_minima is not None:
        condicoes.append("idade >= %s")
        valores.append(idade_minima)
    if media_minima is not None:
        condicoes.append("media >= %s")
        valores.append(media_minima)
    if q is not None:
        condicoes.append("(nome ILIKE %s OR matricula ILIKE %s)")
        valores += [f"%{q}%", f"%{q}%"]
    return listar_paginado("alunos", condicoes, valores, "id", pagina, tamanho)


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


def listar_disciplinas(q=None, pagina=1, tamanho=10):
    condicoes = []
    valores = []
    if q is not None:
        condicoes.append("nome ILIKE %s")
        valores.append(f"%{q}%")
    return listar_paginado("disciplinas", condicoes, valores, "id", pagina, tamanho)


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


def alunos_da_disciplina(disciplina_id):
    return consultar(
        """
        SELECT alunos.* FROM alunos
        JOIN matriculas ON matriculas.aluno_id = alunos.id
        WHERE matriculas.disciplina_id = %s
        ORDER BY alunos.id
        """,
        (disciplina_id,),
    )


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


# --------------------------------------------------------------------------
# USUARIOS (login)
# --------------------------------------------------------------------------

def inserir_usuario(email, senha_hash, perfil, aluno_id):
    return executar_retornando(
        "INSERT INTO usuarios (email, senha_hash, perfil, aluno_id) VALUES (%s, %s, %s, %s) RETURNING *",
        (email.lower(), senha_hash, perfil, aluno_id),
    )


def buscar_usuario_por_email(email):
    return consultar("SELECT * FROM usuarios WHERE email = %s", (email.lower(),), um=True)


def buscar_usuario(usuario_id):
    return consultar("SELECT * FROM usuarios WHERE id = %s", (usuario_id,), um=True)
