"""
CAMADA DE BANCO (db.py)
======================

O acesso ao banco usa SQLAlchemy 2 e os modelos definidos em models.py.
O helper sessao() abre a Session, confirma a transação e relança a exceção
original em caso de IntegrityError. As rotas chamam as funções desta camada.

criar_tabelas() mantém o DDL e as migrações idempotentes em SQL.
"""

import os
from contextlib import contextmanager
from datetime import date, timedelta
from threading import Lock
import psycopg2
from psycopg2 import sql
from psycopg2.extras import Json, RealDictCursor
from dotenv import load_dotenv
from sqlalchemy import create_engine, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

import regras
from models import (
    Aluno, Aula, Avaliacao, Aviso, Conselho, Disciplina, Evento,
    Matricula, Nota, PedidoAula, Presenca, Sala, Semestre, Turma, Usuario,
)

load_dotenv()

CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "dbname": os.getenv("DB_NAME", "gestao_alunos"),
    "user": os.getenv("DB_USER", "curso"),
    "password": os.getenv("DB_PASSWORD", "senha123"),
}


_engine = None
_pool = None
_pool_lock = Lock()


class _ConexaoDoPool:
    def __init__(self, conexao):
        self._conexao = conexao
        self.cursor_factory = RealDictCursor

    def __getattr__(self, nome):
        return getattr(self._conexao, nome)

    @property
    def autocommit(self):
        return self._conexao.autocommit

    @autocommit.setter
    def autocommit(self, valor):
        self._conexao.driver_connection.autocommit = valor

    def cursor(self, *args, **kwargs):
        kwargs.setdefault("cursor_factory", self.cursor_factory)
        return self._conexao.cursor(*args, **kwargs)

    def __enter__(self):
        self._conexao.driver_connection.__enter__()
        return self

    def __exit__(self, *args):
        return self._conexao.driver_connection.__exit__(*args)

    def close(self):
        if self._conexao is not None:
            try:
                if not self._conexao.closed and self.autocommit:
                    self.autocommit = False
            finally:
                # raw_connection.close devolve ao Engine e desfaz a transacao pendente.
                self._conexao.close()
                self._conexao = None


class _PoolDoEngine:
    # Mantem o ponto de acesso usado pelos contadores de consultas nos testes.
    def __init__(self, engine):
        self._engine = engine

    def getconn(self):
        return _ConexaoDoPool(self._engine.raw_connection())


def _obter_engine():
    global _engine, _pool
    if _engine is None:
        with _pool_lock:
            if _engine is None:
                # Nuvem (Neon/Render) entrega uma URL pronta; local usa o CONFIG de cima
                url = os.getenv("DATABASE_URL")
                maxconn = int(os.getenv("DB_POOL_MAX", "10"))
                if url:
                    url = make_url(url).set(drivername="postgresql+psycopg2")
                else:
                    url = URL.create(
                        "postgresql+psycopg2", username=CONFIG["user"], password=CONFIG["password"],
                        host=CONFIG["host"], database=CONFIG["dbname"],
                    )
                engine = create_engine(
                    url, pool_size=maxconn, max_overflow=0, pool_pre_ping=True,
                    connect_args={"connect_timeout": 15},
                )
                _pool = _PoolDoEngine(engine)
                _engine = engine
    return _engine


def conectar():
    _obter_engine()
    try:
        conexao = _pool.getconn()
    except DBAPIError as erro:
        raise erro.orig from None
    try:
        with conexao.cursor() as cursor:
            cursor.execute("SELECT 1")
        conexao.rollback()
        conexao.autocommit = False
    except psycopg2.Error:
        conexao.close()
        raise
    return conexao


@contextmanager
def sessao():
    with Session(_obter_engine()) as s:
        try:
            yield s
            s.commit()
        except IntegrityError as erro:
            s.rollback()
            raise erro.orig from None


def _dict_modelo(modelo):
    if modelo is None:
        return None
    return {coluna.name: getattr(modelo, coluna.name) for coluna in modelo.__table__.columns}


def _dict_linha(linha):
    return dict(linha) if linha is not None else None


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
    from sqlalchemy import literal_column, text

    # tabela e ordem sao constantes internas (nunca vem do cliente).
    # Preserva os joins e o unnest recebidos dos chamadores, com valores vinculados.
    onde = " AND ".join(condicoes)
    parametros = {}
    for indice, valor in enumerate(valores):
        nome = f"valor_{indice}"
        parametros[nome] = valor
        if "%s" in tabela:
            tabela = tabela.replace("%s", f"(:{nome})", 1)
        else:
            onde = onde.replace("%s", f"(:{nome})", 1)
    contagem = select(func.count()).select_from(text(tabela))
    consulta = select(literal_column("*")).select_from(text(tabela))
    if condicoes:
        contagem = contagem.where(text(onde))
        consulta = consulta.where(text(onde))
    with sessao() as s:
        total = s.scalar(contagem, parametros)
        itens = [dict(linha) for linha in s.execute(
            consulta.order_by(text(ordem)).limit(tamanho).offset((pagina - 1) * tamanho),
            parametros,
        ).mappings()]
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
        CREATE TABLE IF NOT EXISTS semestres (
            id           SERIAL PRIMARY KEY,
            nome         VARCHAR(40) NOT NULL,
            inicio       DATE NOT NULL,
            fim          DATE NOT NULL CHECK (fim > inicio),
            encerrado_em TIMESTAMP NULL
        )
    """)

    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS semestres_unico_ativo
        ON semestres ((true)) WHERE encerrado_em IS NULL
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS disciplinas (
            id            SERIAL PRIMARY KEY,
            nome          VARCHAR(100) NOT NULL,
            carga_horaria INTEGER NOT NULL,
            semestre_id   INTEGER REFERENCES semestres(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS grade (
            id            SERIAL PRIMARY KEY,
            disciplina_id INTEGER REFERENCES disciplinas(id) ON DELETE CASCADE,
            dia_semana    SMALLINT CHECK (dia_semana BETWEEN 1 AND 7),
            hora_inicio   TIME,
            hora_fim      TIME CHECK (hora_fim > hora_inicio),
            UNIQUE (disciplina_id, dia_semana, hora_inicio)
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
            perfil     VARCHAR(10) NOT NULL CHECK (perfil IN ('escola', 'professor', 'aluno')),
            aluno_id   INTEGER UNIQUE REFERENCES alunos(id) ON DELETE CASCADE
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS professor_ocupacoes (
            id SERIAL PRIMARY KEY,
            professor_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
            dia_semana SMALLINT NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
            hora_inicio TIME NOT NULL,
            hora_fim TIME NOT NULL CHECK (hora_fim > hora_inicio),
            motivo VARCHAR(100) NOT NULL DEFAULT ''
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
        CREATE TABLE IF NOT EXISTS regra_avaliacao (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            dados JSONB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS conselho (
            aluno_id INTEGER REFERENCES alunos(id) ON DELETE CASCADE,
            disciplina_id INTEGER REFERENCES disciplinas(id) ON DELETE CASCADE,
            PRIMARY KEY (aluno_id, disciplina_id)
        );
        ALTER TABLE avaliacoes ADD COLUMN IF NOT EXISTS periodo_id VARCHAR(10) NULL;
        ALTER TABLE avaliacoes ADD COLUMN IF NOT EXISTS tipo VARCHAR(14) NOT NULL DEFAULT 'extra'
            CHECK (tipo IN ('obrigatoria', 'participacao', 'extra', 'recuperacao', 'final'));
        ALTER TABLE avaliacoes ADD COLUMN IF NOT EXISTS item_id VARCHAR(10) NULL;
        ALTER TABLE avaliacoes ADD COLUMN IF NOT EXISTS publicada BOOLEAN NOT NULL DEFAULT false;
        ALTER TABLE avaliacoes ADD COLUMN IF NOT EXISTS prazo DATE NULL;
        ALTER TABLE avaliacoes DROP CONSTRAINT IF EXISTS avaliacoes_peso_check;
        ALTER TABLE avaliacoes ALTER COLUMN peso TYPE NUMERIC(6,2);
        ALTER TABLE avaliacoes ADD CONSTRAINT avaliacoes_peso_check CHECK (peso >= 0);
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

    cursor.execute("""
        ALTER TABLE disciplinas ADD COLUMN IF NOT EXISTS
        semestre_id INTEGER REFERENCES semestres(id)
    """)
    cursor.execute("""
        SELECT c.conname FROM pg_constraint c
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND c.conkey = ARRAY[a.attnum]
        WHERE c.conrelid = 'disciplinas'::regclass AND c.contype = 'u' AND a.attname = 'nome'
    """)
    for constraint in cursor.fetchall():
        cursor.execute(sql.SQL("ALTER TABLE disciplinas DROP CONSTRAINT {}").format(
            sql.Identifier(constraint["conname"])
        ))
    # A unicidade (semestre_id, nome) passou a incluir a turma: ver o indice mais abaixo.
    cursor.execute("ALTER TABLE disciplinas DROP CONSTRAINT IF EXISTS disciplinas_semestre_id_nome_key")

    cursor.execute("""
        ALTER TABLE aulas
        ADD COLUMN IF NOT EXISTS remarcada_de DATE NULL,
        ADD COLUMN IF NOT EXISTS hora_inicio TIME NULL,
        ADD COLUMN IF NOT EXISTS hora_fim TIME NULL,
        ADD COLUMN IF NOT EXISTS status VARCHAR(10) NOT NULL DEFAULT 'agendada'
            CHECK (status IN ('agendada', 'cancelada')),
        ADD COLUMN IF NOT EXISTS origem VARCHAR(5) NOT NULL DEFAULT 'extra'
            CHECK (origem IN ('grade', 'extra'))
    """)
    cursor.execute("""
        ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS
        senha_provisoria BOOLEAN NOT NULL DEFAULT FALSE
    """)
    cursor.execute("""
        SELECT conname, pg_get_constraintdef(oid) AS definicao FROM pg_constraint
        WHERE conrelid = 'usuarios'::regclass AND contype = 'c'
        AND pg_get_constraintdef(oid) LIKE '%perfil%'
    """)
    for constraint in cursor.fetchall():
        if "'escola'" not in constraint["definicao"]:
            cursor.execute(sql.SQL("ALTER TABLE usuarios DROP CONSTRAINT {}").format(
                sql.Identifier(constraint["conname"])
            ))
            cursor.execute("""
                ALTER TABLE usuarios ADD CONSTRAINT usuarios_perfil_check
                CHECK (perfil IN ('escola', 'professor', 'aluno'))
            """)
            cursor.execute("UPDATE usuarios SET perfil = 'escola' WHERE perfil = 'professor'")
    cursor.execute("ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS nome VARCHAR(100) NULL")
    cursor.execute("""
        ALTER TABLE disciplinas ADD COLUMN IF NOT EXISTS
        professor_id INTEGER NULL REFERENCES usuarios(id) ON DELETE SET NULL
    """)
    cursor.execute("""
        ALTER TABLE avisos
        ADD COLUMN IF NOT EXISTS disciplina_id INTEGER NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
        ADD COLUMN IF NOT EXISTS autor_id INTEGER NULL REFERENCES usuarios(id) ON DELETE SET NULL
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS turmas (
            id   SERIAL PRIMARY KEY,
            nome VARCHAR(40) NOT NULL UNIQUE
        )
    """)
    cursor.execute("""
        ALTER TABLE alunos ADD COLUMN IF NOT EXISTS
        turma_id INTEGER NULL REFERENCES turmas(id) ON DELETE SET NULL
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS salas (
            id   SERIAL PRIMARY KEY,
            nome VARCHAR(60) NOT NULL UNIQUE
        )
    """)
    # Nome repetido sem diferenciar maiusculas ("1º a" e "1º A" sao a mesma turma).
    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS turmas_nome_minusculo ON turmas (lower(nome))")
    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS salas_nome_minusculo ON salas (lower(nome))")
    cursor.execute("""
        ALTER TABLE disciplinas
        ADD COLUMN IF NOT EXISTS turma_id INTEGER NULL REFERENCES turmas(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS sala_id  INTEGER NULL REFERENCES salas(id)  ON DELETE SET NULL
    """)
    cursor.execute("""
        ALTER TABLE grade ADD COLUMN IF NOT EXISTS
        sala_id INTEGER NULL REFERENCES salas(id) ON DELETE SET NULL
    """)
    # turma_id nulo conta como um valor so: duas disciplinas sem turma nao repetem o nome.
    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS disciplinas_semestre_turma_nome
        ON disciplinas (semestre_id, COALESCE(turma_id, 0), nome)
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS eventos (
            id            SERIAL PRIMARY KEY,
            tipo          VARCHAR(20) NOT NULL CHECK (tipo IN
                          ('prova','entrega','evento','gincana','reuniao','conselho','feriado','bimestre')),
            titulo        VARCHAR(120) NOT NULL,
            data          DATE NOT NULL,
            fim           DATE NULL,
            hora_inicio   TIME NULL,
            hora_fim      TIME NULL,
            todas_turmas  BOOLEAN NOT NULL DEFAULT TRUE,
            disciplina_id INTEGER NULL REFERENCES disciplinas(id) ON DELETE SET NULL,
            descricao     VARCHAR(500) NOT NULL DEFAULT ''
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS eventos_turmas (
            evento_id INTEGER NOT NULL REFERENCES eventos(id) ON DELETE CASCADE,
            turma_id  INTEGER NOT NULL REFERENCES turmas(id)  ON DELETE CASCADE,
            PRIMARY KEY (evento_id, turma_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pedidos_aula (
            id              SERIAL PRIMARY KEY,
            professor_id    INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
            disciplina_id   INTEGER NOT NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
            data            DATE NOT NULL,
            hora_inicio     TIME NOT NULL,
            hora_fim        TIME NOT NULL CHECK (hora_fim > hora_inicio),
            sala_id         INTEGER NULL REFERENCES salas(id) ON DELETE SET NULL,
            motivo          VARCHAR(300) NOT NULL,
            status          VARCHAR(10) NOT NULL DEFAULT 'pendente'
                            CHECK (status IN ('pendente','aprovada','recusada','sugestao')),
            resposta        VARCHAR(300) NOT NULL DEFAULT '',
            sug_data        DATE NULL,
            sug_hora_inicio TIME NULL,
            sug_hora_fim    TIME NULL,
            sug_sala_id     INTEGER NULL REFERENCES salas(id) ON DELETE SET NULL,
            aula_id         INTEGER NULL REFERENCES aulas(id) ON DELETE SET NULL,
            criado_em       TIMESTAMP NOT NULL DEFAULT now()
        )
    """)

    cursor.execute("SELECT 1 FROM disciplinas WHERE semestre_id IS NULL LIMIT 1")
    if cursor.fetchone() is not None:
        # Reutiliza o ativo para respeitar o indice unico nas proximas execucoes.
        cursor.execute("""
            INSERT INTO semestres (nome, inicio, fim)
            SELECT 'Semestre atual', CURRENT_DATE - 30, CURRENT_DATE + 120
            WHERE NOT EXISTS (SELECT 1 FROM semestres WHERE encerrado_em IS NULL)
        """)
        cursor.execute("""
            UPDATE disciplinas SET semestre_id = (
                SELECT id FROM semestres WHERE encerrado_em IS NULL
            ) WHERE semestre_id IS NULL
        """)

    conexao.commit()
    cursor.close()
    conexao.close()


# --------------------------------------------------------------------------
# SEMESTRES
# --------------------------------------------------------------------------

def inserir_semestre(nome, inicio, fim):
    with sessao() as s:
        semestre = Semestre(nome=nome, inicio=inicio, fim=fim)
        s.add(semestre)
        s.flush()
        s.refresh(semestre)
        return _dict_modelo(semestre)


def semestre_ativo():
    with sessao() as s:
        return _dict_modelo(s.scalars(select(Semestre).where(Semestre.encerrado_em.is_(None))).first())


def listar_semestres():
    with sessao() as s:
        return [_dict_modelo(item) for item in s.scalars(select(Semestre).order_by(Semestre.id.desc()))]


def buscar_semestre(semestre_id):
    with sessao() as s:
        return _dict_modelo(s.get(Semestre, semestre_id))


def encerrar_semestre(semestre_id):
    with sessao() as s:
        return _dict_linha(s.execute(
            update(Semestre).where(Semestre.id == semestre_id, Semestre.encerrado_em.is_(None))
            .values(encerrado_em=func.current_timestamp()).returning(*Semestre.__table__.columns)
        ).mappings().first())


def linhas_resumo_semestre(semestre_id):
    from sqlalchemy import literal

    tem_presencas = select(Presenca.aula_id).where(Presenca.aula_id == Aula.id).exists()
    aulas = select(func.count()).select_from(Aula).where(
        Aula.disciplina_id == Disciplina.id, Aula.status == "agendada", tem_presencas
    ).correlate(Disciplina).scalar_subquery()
    presentes = select(func.count()).select_from(Presenca).join(Aula, Aula.id == Presenca.aula_id).where(
        Aula.disciplina_id == Disciplina.id, Presenca.aluno_id == Matricula.aluno_id,
        Presenca.presente.is_(True)
    ).correlate(Disciplina, Matricula).scalar_subquery()
    with sessao() as s:
        linhas = [dict(linha) for linha in s.execute(
            select(Disciplina.id.label("d_id"), Disciplina.nome.label("d_nome"),
                   Disciplina.carga_horaria, Matricula.aluno_id,
                   aulas.label("aulas"), presentes.label("presentes"))
            .outerjoin(Matricula, Matricula.disciplina_id == Disciplina.id)
            .where(Disciplina.semestre_id == literal(semestre_id, type_=Disciplina.semestre_id.type))
            .order_by(Disciplina.id, Matricula.aluno_id)
        ).mappings()]
    regra = buscar_regra_avaliacao()
    medias = {}
    for aluno_id in {l["aluno_id"] for l in linhas if l["aluno_id"] is not None}:
        for materia in regras.montar_boletim(linhas_boletim(aluno_id), regra):
            medias[(aluno_id, materia["disciplina"]["id"])] = materia["media"]
    for linha in linhas:
        linha["media"] = medias.get((linha["aluno_id"], linha["d_id"]))
    return linhas


# --------------------------------------------------------------------------
# GRADE
# --------------------------------------------------------------------------

def listar_grade(disciplina_id):
    from sqlalchemy import literal
    from models import Grade

    hora_inicio = func.to_char(Grade.hora_inicio, "HH24:MI").label("hora_inicio")
    with sessao() as s:
        return [dict(linha) for linha in s.execute(
            select(Grade.dia_semana, hora_inicio,
                   func.to_char(Grade.hora_fim, "HH24:MI").label("hora_fim"), Grade.sala_id)
            .where(Grade.disciplina_id == literal(disciplina_id, type_=Grade.disciplina_id.type))
            .order_by(Grade.dia_semana, hora_inicio)
        ).mappings()]


def grades_do_professor(professor_id, semestre_id, disciplina_id=None):
    from sqlalchemy import literal
    from models import Grade

    consulta = select(
        Disciplina.id.label("disciplina_id"), Disciplina.nome.label("disciplina_nome"), Grade.dia_semana,
        func.to_char(Grade.hora_inicio, "HH24:MI").label("hora_inicio"),
        func.to_char(Grade.hora_fim, "HH24:MI").label("hora_fim")
    ).select_from(Grade).join(Disciplina, Disciplina.id == Grade.disciplina_id).where(
        Disciplina.professor_id == literal(professor_id, type_=Disciplina.professor_id.type),
        Disciplina.semestre_id == literal(semestre_id, type_=Disciplina.semestre_id.type)
    )
    if disciplina_id is not None:
        consulta = consulta.where(Disciplina.id != disciplina_id)
    with sessao() as s:
        return [dict(linha) for linha in s.execute(
            consulta.order_by(Disciplina.id, Grade.dia_semana, Grade.hora_inicio)
        ).mappings()]


def grades_do_semestre(semestre_id, disciplina_id=None):
    from sqlalchemy import literal
    from models import Grade

    # Grade das outras disciplinas do semestre; sala_id já é a sala efetiva (a do item ou a da disciplina).
    sala_id = func.coalesce(Grade.sala_id, Disciplina.sala_id)
    with sessao() as s:
        return [dict(linha) for linha in s.execute(
            select(Disciplina.id.label("disciplina_id"), Disciplina.nome.label("disciplina_nome"),
                   Disciplina.professor_id, Disciplina.turma_id, Turma.nome.label("turma_nome"),
                   sala_id.label("sala_id"), Sala.nome.label("sala_nome"), Grade.dia_semana,
                   func.to_char(Grade.hora_inicio, "HH24:MI").label("hora_inicio"),
                   func.to_char(Grade.hora_fim, "HH24:MI").label("hora_fim"))
            .select_from(Grade).join(Disciplina, Disciplina.id == Grade.disciplina_id)
            .outerjoin(Turma, Turma.id == Disciplina.turma_id).outerjoin(Sala, Sala.id == sala_id)
            .where(Disciplina.semestre_id == literal(semestre_id, type_=Disciplina.semestre_id.type),
                   Disciplina.id.is_distinct_from(disciplina_id))
            .order_by(Disciplina.id, Grade.dia_semana, Grade.hora_inicio)
        ).mappings()]


def grades_do_aluno(aluno_id, semestre_id, disciplina_id):
    from sqlalchemy import literal
    from models import Grade

    with sessao() as s:
        return [dict(linha) for linha in s.execute(
            select(Disciplina.nome.label("disciplina_nome"), Grade.dia_semana,
                   func.to_char(Grade.hora_inicio, "HH24:MI").label("hora_inicio"),
                   func.to_char(Grade.hora_fim, "HH24:MI").label("hora_fim"))
            .select_from(Matricula).join(Disciplina, Disciplina.id == Matricula.disciplina_id)
            .join(Grade, Grade.disciplina_id == Disciplina.id)
            .where(Matricula.aluno_id == literal(aluno_id, type_=Matricula.aluno_id.type),
                   Disciplina.semestre_id == literal(semestre_id, type_=Disciplina.semestre_id.type),
                   Disciplina.id != literal(disciplina_id, type_=Disciplina.id.type))
            .order_by(Disciplina.id, Grade.dia_semana, Grade.hora_inicio)
        ).mappings()]


def salvar_grade(disciplina_id, itens):
    from sqlalchemy import literal
    from models import Grade

    with sessao() as s:
        semestre = s.execute(
            select(Semestre.inicio, Semestre.fim).join(Disciplina, Disciplina.semestre_id == Semestre.id)
            .where(Disciplina.id == disciplina_id)
        ).mappings().first()
        s.execute(delete(Grade).where(Grade.disciplina_id == disciplina_id))
        itens = sorted(itens, key=lambda item: (item["dia_semana"], item["hora_inicio"]))
        for item in itens:
            s.execute(insert(Grade).values(
                disciplina_id=disciplina_id, dia_semana=item["dia_semana"],
                hora_inicio=item["hora_inicio"], hora_fim=item["hora_fim"], sala_id=item.get("sala_id")
            ))
        hoje = date.today()
        tem_presencas = select(Presenca.aula_id).where(Presenca.aula_id == Aula.id).exists()
        s.execute(delete(Aula).where(
            Aula.disciplina_id == disciplina_id, Aula.origem == "grade", Aula.data >= hoje,
            Aula.status == "agendada", Aula.remarcada_de.is_(None), ~tem_presencas
        ).execution_options(synchronize_session=False))
        aulas_geradas = 0
        dia = max(semestre["inicio"], hoje)
        while dia <= semestre["fim"]:
            for item in itens:
                if dia.isoweekday() == item["dia_semana"]:
                    remarcada = select(Aula.id).where(
                        Aula.disciplina_id == disciplina_id, Aula.remarcada_de == dia
                    ).exists()
                    aulas_geradas += s.execute(
                        pg_insert(Aula).from_select(
                            ["disciplina_id", "data", "hora_inicio", "hora_fim", "origem"],
                            select(literal(disciplina_id), literal(dia),
                                   literal(item["hora_inicio"], type_=Aula.hora_inicio.type),
                                   literal(item["hora_fim"], type_=Aula.hora_fim.type), literal("grade"))
                            .where(~remarcada)
                        ).on_conflict_do_nothing(index_elements=[Aula.disciplina_id, Aula.data])
                    ).rowcount
            dia += timedelta(days=1)
        return aulas_geradas


# --------------------------------------------------------------------------
# CRUD de ALUNOS
# --------------------------------------------------------------------------

def inserir_aluno(nome, idade, matricula, media=0, email=None, senha_hash=None, turma_id=None):
    from sqlalchemy import literal

    with sessao() as s:
        aluno_id = s.scalar(
            insert(Aluno).values(nome=nome, idade=idade, matricula=matricula, media=0, turma_id=turma_id)
            .returning(Aluno.id)
        )
        aluno = _dict_linha(s.execute(
            select(*Aluno.__table__.columns, Turma.nome.label("turma_nome"))
            .outerjoin(Turma, Turma.id == Aluno.turma_id).where(Aluno.id == aluno_id)
        ).mappings().first())
        # R1: aluno novo ainda nao tem notas; media recebida e ignorada.
        if turma_id is not None:
            s.execute(pg_insert(Matricula).from_select(
                ["aluno_id", "disciplina_id"],
                select(literal(aluno["id"]), Disciplina.id)
                .join(Semestre, Semestre.id == Disciplina.semestre_id)
                .where(Disciplina.turma_id == turma_id, Semestre.encerrado_em.is_(None))
                .order_by(Disciplina.id)
            ).on_conflict_do_nothing())
        if email is not None:
            s.execute(insert(Usuario).values(
                email=email.lower(), senha_hash=senha_hash, perfil="aluno",
                aluno_id=aluno["id"], senha_provisoria=True
            ))
        return aluno


def _alunos_com_media(professor_id):
    from sqlalchemy import Integer, Numeric, bindparam, cast, column, literal_column
    from sqlalchemy.dialects.postgresql import ARRAY, dialect

    medias = {aluno_id: regras.media_simples(valores) for aluno_id, valores in medias_por_aluno(professor_id).items()}
    m = func.unnest(
        bindparam("aluno_ids", list(medias), type_=ARRAY(Integer)),
        bindparam("medias", list(medias.values()), type_=ARRAY(Numeric))
    ).table_valued(column("id", Integer), column("media", Numeric)).render_derived(name="m")
    media_aluno = cast(func.coalesce(m.c.media, literal_column("0")), Numeric(4, 2)).label("media")
    turma_nome = Turma.nome.label("turma_nome")
    # Ordem das colunas igual a da versao anterior: sem professor, a media vem antes da turma.
    if professor_id is None:
        colunas = (Aluno.id, Aluno.nome, Aluno.idade, Aluno.matricula, media_aluno, Aluno.turma_id, turma_nome)
    else:
        colunas = (Aluno.id, Aluno.nome, Aluno.idade, Aluno.matricula, Aluno.turma_id, turma_nome, media_aluno)
    consulta = select(*colunas).outerjoin(Turma, Turma.id == Aluno.turma_id).outerjoin(m, m.c.id == Aluno.id)
    compilada = consulta.compile(dialect=dialect(paramstyle="format"))
    return f"({compilada})", tuple(compilada.params[nome] for nome in compilada.positiontup)


def listar_alunos(idade_minima=None, media_minima=None, q=None, pagina=1, tamanho=10, professor_id=None):
    from sqlalchemy import text

    tabela, parametros = _alunos_com_media(professor_id)
    alunos = text(tabela[1:-1].replace("%s", "(:aluno_ids)", 1).replace("%s", "(:medias)", 1)).columns(
        Aluno.id, Aluno.nome, Aluno.idade, Aluno.matricula, Aluno.turma_id,
        turma_nome=Turma.nome.type, media=Aluno.media.type
    ).subquery("alunos")
    condicoes = []
    if professor_id is not None:
        condicoes.append(select(Matricula.id).join(Disciplina, Disciplina.id == Matricula.disciplina_id)
                         .where(Matricula.aluno_id == alunos.c.id,
                                Disciplina.professor_id == professor_id).exists())
    if idade_minima is not None:
        condicoes.append(alunos.c.idade >= idade_minima)
    if media_minima is not None:
        condicoes.append(alunos.c.media >= media_minima)
    if q is not None:
        condicoes.append(alunos.c.nome.ilike(f"%{q}%") | alunos.c.matricula.ilike(f"%{q}%"))
    valores = {"aluno_ids": parametros[0], "medias": parametros[1]}
    with sessao() as s:
        total = s.scalar(select(func.count()).select_from(alunos).where(*condicoes), valores)
        itens = [dict(linha) for linha in s.execute(
            select(alunos).where(*condicoes).order_by(alunos.c.id)
            .limit(tamanho).offset((pagina - 1) * tamanho), valores
        ).mappings()]
        return {"itens": itens, "total": total, "pagina": pagina, "tamanho": tamanho}


def buscar_aluno(aluno_id, professor_id=None):
    from sqlalchemy import text

    tabela, parametros = _alunos_com_media(professor_id)
    alunos = text(tabela[1:-1].replace("%s", "(:aluno_ids)", 1).replace("%s", "(:medias)", 1)).columns(
        Aluno.id, Aluno.nome, Aluno.idade, Aluno.matricula, Aluno.turma_id,
        turma_nome=Turma.nome.type, media=Aluno.media.type
    ).subquery("alunos")
    with sessao() as s:
        return _dict_linha(s.execute(
            select(alunos).where(alunos.c.id == aluno_id),
            {"aluno_ids": parametros[0], "medias": parametros[1]}
        ).mappings().first())


def atualizar_aluno(aluno_id, email=None, senha_hash=None, **campos):
    from sqlalchemy import literal

    with sessao() as s:
        campos.pop("media", None)
        atual = s.execute(
            select(Aluno.turma_id).where(Aluno.id == aluno_id).with_for_update()
        ).mappings().first()
        mantidas = []
        if "turma_id" in campos and campos["turma_id"] != atual["turma_id"]:
            # R2: so as disciplinas da turma antiga, no semestre ativo, podem sair.
            s.execute(pg_insert(Matricula).from_select(
                ["aluno_id", "disciplina_id"],
                select(literal(aluno_id), Disciplina.id)
                .join(Semestre, Semestre.id == Disciplina.semestre_id)
                .where(Disciplina.turma_id == literal(campos["turma_id"], type_=Disciplina.turma_id.type),
                       Semestre.encerrado_em.is_(None)).order_by(Disciplina.id)
            ).on_conflict_do_nothing())
            notas = select(Nota.aluno_id).join(Avaliacao, Avaliacao.id == Nota.avaliacao_id).where(
                Nota.aluno_id == Matricula.aluno_id, Avaliacao.disciplina_id == Disciplina.id
            ).correlate(Matricula, Disciplina).exists()
            presencas = select(Presenca.aluno_id).join(Aula, Aula.id == Presenca.aula_id).where(
                Presenca.aluno_id == Matricula.aluno_id, Aula.disciplina_id == Disciplina.id
            ).correlate(Matricula, Disciplina).exists()
            disciplinas = s.execute(
                select(Disciplina.id.label("disciplina_id"), Disciplina.nome.label("disciplina_nome"),
                       (notas | presencas).label("tem_historico"))
                .select_from(Matricula).join(Disciplina, Disciplina.id == Matricula.disciplina_id)
                .join(Semestre, Semestre.id == Disciplina.semestre_id)
                .where(Matricula.aluno_id == aluno_id,
                       Disciplina.turma_id == literal(atual["turma_id"], type_=Disciplina.turma_id.type),
                       Semestre.encerrado_em.is_(None)).order_by(Disciplina.id)
            ).mappings().all()
            for disciplina in disciplinas:
                if disciplina["tem_historico"]:
                    mantidas.append({"disciplina_id": disciplina["disciplina_id"],
                                     "disciplina_nome": disciplina["disciplina_nome"]})
                else:
                    s.execute(delete(Matricula).where(
                        Matricula.aluno_id == aluno_id, Matricula.disciplina_id == disciplina["disciplina_id"]
                    ))

        if campos:
            aluno_id = s.scalar(
                update(Aluno).where(Aluno.id == aluno_id).values(**campos)
                .returning(Aluno.id)
            )
        aluno = _dict_linha(s.execute(
            select(*Aluno.__table__.columns, Turma.nome.label("turma_nome"))
            .outerjoin(Turma, Turma.id == Aluno.turma_id).where(Aluno.id == aluno_id)
        ).mappings().first())
        if email is not None:
            inserir = pg_insert(Usuario).values(
                email=email.lower(), senha_hash=senha_hash, perfil="aluno",
                aluno_id=aluno_id, senha_provisoria=True
            )
            resultado = s.execute(inserir.on_conflict_do_update(
                index_elements=[Usuario.aluno_id],
                set_={"email": inserir.excluded.email, "senha_hash": inserir.excluded.senha_hash,
                      "senha_provisoria": True}, where=Usuario.perfil == "aluno"
            ))
            if resultado.rowcount == 0:
                raise ValueError("Aluno vinculado a uma conta de equipe; não é possível alterar o acesso")
        aluno["matriculas_mantidas"] = mantidas
        return aluno


def historico_do_aluno(aluno_id):
    notas = select(Disciplina.semestre_id).select_from(Nota).join(
        Avaliacao, Avaliacao.id == Nota.avaliacao_id
    ).join(Disciplina, Disciplina.id == Avaliacao.disciplina_id).where(Nota.aluno_id == aluno_id)
    presencas = select(Disciplina.semestre_id).select_from(Presenca).join(
        Aula, Aula.id == Presenca.aula_id
    ).join(Disciplina, Disciplina.id == Aula.disciplina_id).where(Presenca.aluno_id == aluno_id)
    historico = notas.union(presencas).cte("historico")
    encerrado = select(historico.c.semestre_id).join(
        Semestre, Semestre.id == historico.c.semestre_id
    ).where(Semestre.encerrado_em.is_not(None)).exists()
    with sessao() as s:
        return _dict_linha(s.execute(select(
            select(historico.c.semestre_id).exists().label("tem_historico"), encerrado.label("encerrado")
        )).mappings().first())


def excluir_aluno(aluno_id):
    with sessao() as s:
        return s.execute(delete(Aluno).where(Aluno.id == aluno_id)).rowcount > 0


# --------------------------------------------------------------------------
# CRUD de DISCIPLINAS  (Desafio 2)
# --------------------------------------------------------------------------

def professor_da_disciplina(disciplina_id):
    with sessao() as s:
        return s.scalar(select(Disciplina.professor_id).where(Disciplina.id == disciplina_id))


def inserir_disciplina(nome, carga_horaria, professor_id=None, turma_id=None, sala_id=None):
    with sessao() as s:
        ativo = s.execute(select(Semestre.id).where(Semestre.encerrado_em.is_(None))).mappings().first()
        if ativo is None:
            raise ValueError("Crie um semestre antes")
        disciplina_id = s.scalar(
            insert(Disciplina).values(nome=nome, carga_horaria=carga_horaria, semestre_id=ativo["id"],
                                      professor_id=professor_id, turma_id=turma_id, sala_id=sala_id)
            .returning(Disciplina.id)
        )
        disciplina = _dict_linha(s.execute(
            select(*Disciplina.__table__.columns, Usuario.nome.label("professor_nome"),
                   Turma.nome.label("turma_nome"), Sala.nome.label("sala_nome"))
            .outerjoin(Usuario, Usuario.id == Disciplina.professor_id)
            .outerjoin(Turma, Turma.id == Disciplina.turma_id)
            .outerjoin(Sala, Sala.id == Disciplina.sala_id).where(Disciplina.id == disciplina_id)
        ).mappings().first())
        # R3: a disciplina e as matriculas dos alunos da turma nascem juntas.
        if turma_id is not None:
            s.execute(pg_insert(Matricula).from_select(
                ["aluno_id", "disciplina_id"],
                select(Aluno.id, Disciplina.id).join(Disciplina, Disciplina.turma_id == Aluno.turma_id)
                .join(Semestre, Semestre.id == Disciplina.semestre_id)
                .where(Disciplina.id == disciplina["id"], Semestre.encerrado_em.is_(None)).order_by(Aluno.id)
            ).on_conflict_do_nothing())
        return disciplina


def listar_disciplinas(q=None, pagina=1, tamanho=10, professor_id=None, aluno_id=None):
    condicoes = []
    valores = []
    if professor_id is not None:
        condicoes.append("professor_id = %s")
        valores.append(professor_id)
    if aluno_id is not None:
        condicoes.append("EXISTS (SELECT 1 FROM matriculas m WHERE m.disciplina_id = disciplinas.id AND m.aluno_id = %s)")
        valores.append(aluno_id)
    if q is not None:
        condicoes.append("nome ILIKE %s")
        valores.append(f"%{q}%")
    return listar_paginado(
        """(SELECT d.*, u.nome AS professor_nome, t.nome AS turma_nome, sa.nome AS sala_nome
            FROM disciplinas d
            LEFT JOIN usuarios u ON u.id = d.professor_id
            LEFT JOIN turmas t ON t.id = d.turma_id
            LEFT JOIN salas sa ON sa.id = d.sala_id) AS disciplinas""",
        condicoes, valores, "id", pagina, tamanho,
    )


def buscar_disciplina(disciplina_id):
    with sessao() as s:
        return _dict_linha(s.execute(
            select(*Disciplina.__table__.columns, Usuario.nome.label("professor_nome"))
            .outerjoin(Usuario, Usuario.id == Disciplina.professor_id)
            .where(Disciplina.id == disciplina_id)
        ).mappings().first())


def atualizar_disciplina(disciplina_id, **campos):
    from sqlalchemy import literal

    with sessao() as s:
        atual = s.execute(
            select(Disciplina.turma_id).where(Disciplina.id == disciplina_id).with_for_update()
        ).mappings().first()
        atualizado = s.scalar(
            update(Disciplina).where(Disciplina.id == disciplina_id).values(**campos)
            .returning(Disciplina.id)
        )
        disciplina = _dict_linha(s.execute(
            select(*Disciplina.__table__.columns, Usuario.nome.label("professor_nome"),
                   Turma.nome.label("turma_nome"), Sala.nome.label("sala_nome"))
            .outerjoin(Usuario, Usuario.id == Disciplina.professor_id)
            .outerjoin(Turma, Turma.id == Disciplina.turma_id)
            .outerjoin(Sala, Sala.id == Disciplina.sala_id).where(Disciplina.id == atualizado)
        ).mappings().first())
        if campos.get("turma_id") is not None and campos["turma_id"] != atual["turma_id"]:
            # R4: limpar a turma nao altera matriculas; trocar so afeta o semestre ativo.
            s.execute(pg_insert(Matricula).from_select(
                ["aluno_id", "disciplina_id"],
                select(Aluno.id, Disciplina.id).join(Disciplina, Disciplina.turma_id == Aluno.turma_id)
                .join(Semestre, Semestre.id == Disciplina.semestre_id)
                .where(Disciplina.id == disciplina_id, Semestre.encerrado_em.is_(None)).order_by(Aluno.id)
            ).on_conflict_do_nothing())
            notas = select(Nota.aluno_id).join(Avaliacao, Avaliacao.id == Nota.avaliacao_id).where(
                Nota.aluno_id == Aluno.id, Avaliacao.disciplina_id == Disciplina.id
            ).correlate(Aluno, Disciplina).exists()
            presencas = select(Presenca.aluno_id).join(Aula, Aula.id == Presenca.aula_id).where(
                Presenca.aluno_id == Aluno.id, Aula.disciplina_id == Disciplina.id
            ).correlate(Aluno, Disciplina).exists()
            s.execute(delete(Matricula).where(
                Matricula.aluno_id == Aluno.id, Matricula.disciplina_id == Disciplina.id,
                Semestre.id == Disciplina.semestre_id, Disciplina.id == disciplina_id,
                Aluno.turma_id == literal(atual["turma_id"], type_=Aluno.turma_id.type),
                Semestre.encerrado_em.is_(None), ~notas, ~presencas
            ).execution_options(synchronize_session=False))
        return disciplina


def disciplina_tem_historico(disciplina_id):
    notas = select(Nota.aluno_id).join(Avaliacao, Avaliacao.id == Nota.avaliacao_id).where(
        Avaliacao.disciplina_id == disciplina_id
    ).exists()
    presencas = select(Presenca.aluno_id).join(Aula, Aula.id == Presenca.aula_id).where(
        Aula.disciplina_id == disciplina_id
    ).exists()
    with sessao() as s:
        return s.scalar(select((notas | presencas).label("tem_historico")))


def excluir_disciplina(disciplina_id):
    with sessao() as s:
        alunos = list(s.scalars(select(Matricula.aluno_id).where(Matricula.disciplina_id == disciplina_id)))
        excluido = s.execute(delete(Disciplina).where(Disciplina.id == disciplina_id)).rowcount > 0
        for aluno_id in alunos:
            _recalcular_media(s, aluno_id)
        return excluido


# --------------------------------------------------------------------------
# TURMAS E SALAS
# --------------------------------------------------------------------------

def listar_turmas():
    with sessao() as s:
        return [_dict_modelo(item) for item in s.scalars(select(Turma).order_by(Turma.nome))]


def inserir_turma(nome):
    with sessao() as s:
        turma = Turma(nome=nome)
        s.add(turma)
        s.flush()
        return _dict_modelo(turma)


def turma_existe(turma_id):
    with sessao() as s:
        return s.get(Turma, turma_id) is not None


def listar_salas():
    with sessao() as s:
        return [_dict_modelo(item) for item in s.scalars(select(Sala).order_by(Sala.nome))]


def inserir_sala(nome):
    with sessao() as s:
        sala = Sala(nome=nome)
        s.add(sala)
        s.flush()
        return _dict_modelo(sala)


def sala_existe(sala_id):
    with sessao() as s:
        return s.get(Sala, sala_id) is not None


# --------------------------------------------------------------------------
# MATRÍCULAS — relacionamento aluno <-> disciplina  (Desafio 3)
# --------------------------------------------------------------------------

def matricular(aluno_id, disciplina_id):
    with sessao() as s:
        s.execute(pg_insert(Matricula).values(
            aluno_id=aluno_id, disciplina_id=disciplina_id
        ).on_conflict_do_nothing())


def desmatricular(aluno_id, disciplina_id):
    from sqlalchemy import literal

    with sessao() as s:
        if s.scalar(select(Matricula.id).where(
            Matricula.aluno_id == literal(aluno_id, type_=Matricula.aluno_id.type),
            Matricula.disciplina_id == literal(disciplina_id, type_=Matricula.disciplina_id.type)
        )) is None:
            return False
        notas = select(Nota.aluno_id).join(Avaliacao, Avaliacao.id == Nota.avaliacao_id).where(
            Nota.aluno_id == aluno_id, Avaliacao.disciplina_id == disciplina_id
        ).exists()
        presencas = select(Presenca.aluno_id).join(Aula, Aula.id == Presenca.aula_id).where(
            Presenca.aluno_id == aluno_id, Aula.disciplina_id == disciplina_id
        ).exists()
        if s.scalar(select(notas | presencas)):
            raise ValueError("aluno já tem notas ou frequência")
        return s.execute(delete(Matricula).where(
            Matricula.aluno_id == literal(aluno_id, type_=Matricula.aluno_id.type),
            Matricula.disciplina_id == literal(disciplina_id, type_=Matricula.disciplina_id.type)
        )).rowcount > 0


def alunos_da_disciplina(disciplina_id, professor_id=None):
    from sqlalchemy import literal, text

    tabela, parametros = _alunos_com_media(professor_id)
    alunos = text(tabela[1:-1].replace("%s", "(:aluno_ids)", 1).replace("%s", "(:medias)", 1)).columns(
        Aluno.id, Aluno.nome, Aluno.idade, Aluno.matricula, Aluno.turma_id,
        turma_nome=Turma.nome.type, media=Aluno.media.type
    ).subquery("alunos")
    with sessao() as s:
        return [dict(linha) for linha in s.execute(
            select(alunos).join(Matricula, Matricula.aluno_id == alunos.c.id)
            .where(Matricula.disciplina_id == literal(disciplina_id, type_=Matricula.disciplina_id.type))
            .order_by(alunos.c.id),
            {"aluno_ids": parametros[0], "medias": parametros[1]}
        ).mappings()]


def disciplinas_do_aluno(aluno_id, professor_id=None):
    from sqlalchemy import literal

    consulta = select(*Disciplina.__table__.columns, Usuario.nome.label("professor_nome"),
                      Turma.nome.label("turma_nome"), Sala.nome.label("sala_nome"))
    consulta = consulta.outerjoin(Usuario, Usuario.id == Disciplina.professor_id).outerjoin(
        Turma, Turma.id == Disciplina.turma_id
    ).outerjoin(Sala, Sala.id == Disciplina.sala_id).join(
        Matricula, Matricula.disciplina_id == Disciplina.id
    ).where(Matricula.aluno_id == literal(aluno_id, type_=Matricula.aluno_id.type))
    if professor_id is not None:
        consulta = consulta.where(Disciplina.professor_id == professor_id)
    with sessao() as s:
        return [dict(linha) for linha in s.execute(consulta.order_by(Disciplina.id)).mappings()]


# --------------------------------------------------------------------------
# USUARIOS (login)
# --------------------------------------------------------------------------

def inserir_usuario(email, senha_hash, perfil, aluno_id, nome=None, senha_provisoria=False):
    with sessao() as s:
        return _dict_linha(s.execute(
            insert(Usuario).values(email=email.lower(), senha_hash=senha_hash, perfil=perfil,
                                  aluno_id=aluno_id, nome=nome, senha_provisoria=senha_provisoria)
            .returning(*Usuario.__table__.columns)
        ).mappings().first())


def buscar_usuario_por_email(email):
    with sessao() as s:
        return _dict_modelo(s.scalars(select(Usuario).where(Usuario.email == email.lower())).first())


def buscar_usuario(usuario_id):
    with sessao() as s:
        return _dict_modelo(s.get(Usuario, usuario_id))


def emails_dos_alunos(aluno_ids):
    with sessao() as s:
        return [dict(linha) for linha in s.execute(
            select(Usuario.aluno_id, Usuario.email)
            .where(Usuario.perfil == "aluno", Usuario.aluno_id.in_(list(aluno_ids)))
        ).mappings()]


def listar_professores():
    with sessao() as s:
        professores = [dict(linha) for linha in s.execute(
            select(Usuario.id, Usuario.nome, Usuario.email)
            .where(Usuario.perfil == "professor").order_by(Usuario.id)
        ).mappings()]
    ocupacoes = ocupacoes_dos_professores([p["id"] for p in professores])
    with sessao() as s:
        for professor in professores:
            professor["ocupacoes"] = ocupacoes[professor["id"]]
            professor["disciplinas"] = [dict(linha) for linha in s.execute(
                select(Disciplina.id, Disciplina.nome)
                .where(Disciplina.professor_id == professor["id"]).order_by(Disciplina.id)
            ).mappings()]
    return professores


def excluir_professor(professor_id):
    from models import ProfessorOcupacao

    with sessao() as s:
        professor = s.get(Usuario, professor_id)
        if professor is None or professor.perfil != "professor":
            return False
        if s.scalar(select(Disciplina.id).where(Disciplina.professor_id == professor_id).limit(1)) is not None:
            raise ValueError("Professor tem disciplinas; troque o professor delas antes de excluir.")
        s.execute(update(Aviso).where(Aviso.autor_id == professor_id).values(autor_id=None))
        s.execute(delete(ProfessorOcupacao).where(ProfessorOcupacao.professor_id == professor_id))
        return s.execute(delete(Usuario).where(Usuario.id == professor_id, Usuario.perfil == "professor")).rowcount > 0


def ocupacoes_dos_professores(professor_ids):
    from models import ProfessorOcupacao

    professor_ids = list(professor_ids)
    ocupacoes = {professor_id: [] for professor_id in professor_ids}
    hora_inicio = func.to_char(ProfessorOcupacao.hora_inicio, "HH24:MI").label("hora_inicio")
    with sessao() as s:
        linhas = s.execute(
            select(ProfessorOcupacao.professor_id, ProfessorOcupacao.dia_semana, hora_inicio,
                   func.to_char(ProfessorOcupacao.hora_fim, "HH24:MI").label("hora_fim"),
                   ProfessorOcupacao.motivo)
            .where(ProfessorOcupacao.professor_id.in_(professor_ids))
            .order_by(ProfessorOcupacao.professor_id, ProfessorOcupacao.dia_semana, hora_inicio)
        ).mappings()
        for linha in linhas:
            linha = dict(linha)
            professor_id = linha.pop("professor_id")
            ocupacoes[professor_id].append(linha)
    return ocupacoes


def listar_ocupacoes(professor_id):
    return ocupacoes_dos_professores([professor_id])[professor_id]


def salvar_ocupacoes(professor_id, itens):
    from models import ProfessorOcupacao

    with sessao() as s:
        s.execute(delete(ProfessorOcupacao).where(ProfessorOcupacao.professor_id == professor_id))
        for item in itens:
            s.execute(insert(ProfessorOcupacao).values(
                professor_id=professor_id, dia_semana=item["dia_semana"],
                hora_inicio=item["hora_inicio"], hora_fim=item["hora_fim"], motivo=item.get("motivo", "")
            ))
        hora_inicio = func.to_char(ProfessorOcupacao.hora_inicio, "HH24:MI").label("hora_inicio")
        return [dict(linha) for linha in s.execute(
            select(ProfessorOcupacao.dia_semana, hora_inicio,
                   func.to_char(ProfessorOcupacao.hora_fim, "HH24:MI").label("hora_fim"),
                   ProfessorOcupacao.motivo)
            .where(ProfessorOcupacao.professor_id == professor_id)
            .order_by(ProfessorOcupacao.dia_semana, hora_inicio)
        ).mappings()]


def redefinir_senha_professor(professor_id, senha_hash):
    with sessao() as s:
        return _dict_linha(s.execute(
            update(Usuario).where(Usuario.id == professor_id, Usuario.perfil == "professor")
            .values(senha_hash=senha_hash, senha_provisoria=True).returning(Usuario.id)
        ).mappings().first())


def redefinir_senha_aluno(aluno_id, senha_hash):
    with sessao() as s:
        return _dict_linha(s.execute(
            update(Usuario).where(Usuario.aluno_id == aluno_id)
            .values(senha_hash=senha_hash, senha_provisoria=True).returning(Usuario.id)
        ).mappings().first())


def trocar_senha(usuario_id, senha_hash):
    with sessao() as s:
        s.execute(update(Usuario).where(Usuario.id == usuario_id)
                  .values(senha_hash=senha_hash, senha_provisoria=False))


# --------------------------------------------------------------------------
# AVALIACOES E NOTAS
# --------------------------------------------------------------------------

def buscar_regra_avaliacao(cursor=None):
    from sqlalchemy import inspect
    from models import RegraAvaliacao

    if cursor is None:
        with sessao() as s:
            return buscar_regra_avaliacao(cursor=s)
    if not isinstance(cursor, Session):
        from sqlalchemy.engine import Connection

        # Empresta a conexão: só o chamador confirma, desfaz ou fecha a transação.
        conexao = Connection(_obter_engine(), connection=cursor.connection)
        conexao.begin()
        with Session(bind=conexao, join_transaction_mode="rollback_only") as s:
            try:
                return buscar_regra_avaliacao(cursor=s)
            except IntegrityError as erro:
                raise erro.orig from None
    linha = cursor.execute(select(RegraAvaliacao.dados).where(RegraAvaliacao.id == 1)).mappings().first()
    if linha is not None:
        return linha["dados"]
    semestre = None
    # O esquema legado ainda não tem semestres durante a preparação da migração.
    if inspect(cursor.connection()).has_table("semestres"):
        semestre = _dict_linha(cursor.execute(
            select(*Semestre.__table__.columns).where(Semestre.encerrado_em.is_(None))
        ).mappings().first())
        if semestre is None:
            semestre = _dict_linha(cursor.execute(
                select(*Semestre.__table__.columns).order_by(Semestre.id.desc())
            ).mappings().first())
    if semestre is None:
        semestre = {"inicio": date(date.today().year, 1, 1), "fim": date(date.today().year, 12, 31)}
    meio = semestre["inicio"] + (semestre["fim"] - semestre["inicio"]) // 2
    return {
        "tipo": "Semestre",
        "periodos": [
            {"id": "p1", "nome": "1º semestre", "inicio": semestre["inicio"].isoformat(), "fim": meio.isoformat(), "fechado": False},
            {"id": "p2", "nome": "2º semestre", "inicio": (meio + timedelta(days=1)).isoformat(), "fim": semestre["fim"].isoformat(), "fechado": False},
        ],
        "itens": [{"id": "i1", "nome": "P1", "tipo": "Prova", "peso": 1}, {"id": "i2", "nome": "P2", "tipo": "Prova", "peso": 1}],
        "extras": {"permitido": True, "max": 2, "peso": 1},
        "participacao": {"ativo": False, "peso": 1},
        "recuperacao": {"ativo": True, "modo": "menor"},
        "final": {"ativo": True}, "arred": "0,1", "mediaMin": 6, "freqMin": 75, "conselho": True,
    }


def _sincronizar_avaliacoes(cursor, disciplina_id, regra):
    if not isinstance(cursor, Session):
        from sqlalchemy.engine import Connection

        # A Session emprestada não confirma nem fecha a transação externa.
        conexao = Connection(_obter_engine(), connection=cursor.connection)
        conexao.begin()
        with Session(bind=conexao, join_transaction_mode="rollback_only") as s:
            try:
                return _sincronizar_avaliacoes(s, disciplina_id, regra)
            except IntegrityError as erro:
                raise erro.orig from None
    if cursor.scalar(
        select(Disciplina.id).join(Semestre, Semestre.id == Disciplina.semestre_id)
        .where(Disciplina.id == disciplina_id, Semestre.encerrado_em.is_(None))
        .with_for_update(of=Disciplina)
    ) is None:
        return
    desejadas = {}
    for periodo in regra["periodos"]:
        for item in regra["itens"]:
            desejadas[(periodo["id"], "obrigatoria", item["id"])] = (item["nome"], item["peso"])
        if regra["participacao"]["ativo"]:
            desejadas[(periodo["id"], "participacao", None)] = ("Participação", regra["participacao"]["peso"])
        if regra["recuperacao"]["ativo"]:
            desejadas[(periodo["id"], "recuperacao", None)] = (f"Recuperação · {periodo['nome']}", 0)
    if regra["final"]["ativo"]:
        desejadas[("final", "final", None)] = ("Prova final", 0)
    existentes = cursor.execute(
        select(*Avaliacao.__table__.columns).where(Avaliacao.disciplina_id == disciplina_id)
    ).mappings().all()
    periodos = {p["id"] for p in regra["periodos"]}
    for avaliacao in existentes:
        chave = (avaliacao["periodo_id"], avaliacao["tipo"], avaliacao["item_id"])
        if chave in desejadas:
            nome, peso = desejadas.pop(chave)
            cursor.execute(update(Avaliacao).where(Avaliacao.id == avaliacao["id"]).values(nome=nome, peso=peso))
        elif avaliacao["tipo"] != "extra" or (avaliacao["periodo_id"] is not None and avaliacao["periodo_id"] not in periodos):
            tem_notas = select(Nota.avaliacao_id).where(Nota.avaliacao_id == avaliacao["id"]).exists()
            cursor.execute(delete(Avaliacao).where(Avaliacao.id == avaliacao["id"], ~tem_notas))
    cursor.execute(update(Avaliacao).where(
        Avaliacao.disciplina_id == disciplina_id, Avaliacao.tipo.in_(("recuperacao", "final")),
        ~Avaliacao.publicada,
    ).values(publicada=True))
    for (periodo_id, tipo, item_id), (nome, peso) in desejadas.items():
        cursor.execute(insert(Avaliacao).values(
            disciplina_id=disciplina_id, nome=nome, peso=peso, periodo_id=periodo_id,
            tipo=tipo, item_id=item_id, publicada=tipo in ("recuperacao", "final"),
        ))


def sincronizar_avaliacoes(disciplina_id):
    regra = buscar_regra_avaliacao()
    with sessao() as s:
        _sincronizar_avaliacoes(s, disciplina_id, regra)


def gravar_regra_avaliacao(dados):
    from models import RegraAvaliacao

    with sessao() as s:
        semestre_aberto = select(Semestre.id).where(
            Semestre.id == Disciplina.semestre_id, Semestre.encerrado_em.is_(None)
        ).exists()
        disciplinas = list(s.scalars(
            select(Disciplina.id).where(semestre_aberto).order_by(Disciplina.id).with_for_update()
        ))
        tem_notas = select(Nota.avaliacao_id).where(Nota.avaliacao_id == Avaliacao.id).exists()
        com_notas = s.execute(
            select(Avaliacao.periodo_id, Avaliacao.tipo, Avaliacao.item_id)
            .join(Disciplina, Disciplina.id == Avaliacao.disciplina_id)
            .join(Semestre, Semestre.id == Disciplina.semestre_id)
            .where(Semestre.encerrado_em.is_(None), tem_notas)
        ).mappings().all()
        periodos = {p["id"] for p in dados["periodos"]}
        itens = {i["id"] for i in dados["itens"]}
        if any(a["periodo_id"] is not None and a["periodo_id"] != "final" and a["periodo_id"] not in periodos for a in com_notas):
            raise ValueError("Período já tem notas: não dá para reduzir a quantidade de períodos.")
        if any(a["tipo"] == "obrigatoria" and a["item_id"] not in itens for a in com_notas):
            raise ValueError("Item já tem notas: não dá para remover.")
        if not dados["final"]["ativo"] and any(a["tipo"] == "final" for a in com_notas):
            raise ValueError("Prova final já tem notas: não dá para desligar.")
        s.execute(pg_insert(RegraAvaliacao).values(id=1, dados=dados)
                  .on_conflict_do_update(index_elements=[RegraAvaliacao.id], set_={"dados": dados}))
        for disciplina_id in disciplinas:
            _sincronizar_avaliacoes(s, disciplina_id, dados)
        return dados


def criar_avaliacao_extra(disciplina_id, nome, periodo_id):
    regra = buscar_regra_avaliacao()
    with sessao() as s:
        _sincronizar_avaliacoes(s, disciplina_id, regra)
        if not regra["extras"]["permitido"]:
            raise ValueError("Atividades extras desligadas.")
        periodo = next(p for p in regra["periodos"] if p["id"] == periodo_id)
        if periodo["fechado"]:
            raise ValueError("Período fechado pela escola: notas travadas.")
        if s.scalar(select(Avaliacao.id).where(
            Avaliacao.disciplina_id == disciplina_id, Avaliacao.periodo_id == periodo_id,
            func.lower(Avaliacao.nome) == func.lower(nome),
        )) is not None:
            raise ValueError("Já existe uma avaliação com esse nome neste período.")
        quantidade = s.scalar(select(func.count()).select_from(Avaliacao).where(
            Avaliacao.disciplina_id == disciplina_id, Avaliacao.periodo_id == periodo_id,
            Avaliacao.tipo == "extra",
        ))
        if quantidade >= regra["extras"]["max"]:
            raise ValueError(f"Limite de {regra['extras']['max']} atividades extras por período atingido.")
        return _dict_linha(s.execute(
            insert(Avaliacao).values(disciplina_id=disciplina_id, nome=nome,
                                    peso=regra["extras"]["peso"], periodo_id=periodo_id, tipo="extra")
            .returning(*Avaliacao.__table__.columns)
        ).mappings().first())


def atualizar_avaliacao_extra(avaliacao_id, **campos):
    with sessao() as s:
        s.execute(select(Disciplina.id).join(Avaliacao, Avaliacao.disciplina_id == Disciplina.id)
                  .where(Avaliacao.id == avaliacao_id).with_for_update(of=Disciplina)).all()
        avaliacao = s.execute(
            select(*Avaliacao.__table__.columns).where(Avaliacao.id == avaliacao_id)
        ).mappings().first()
        if "nome" in campos:
            if avaliacao["tipo"] != "extra":
                raise ValueError("Só dá para alterar o nome de atividade extra.")
            if s.scalar(select(Avaliacao.id).where(
                Avaliacao.disciplina_id == avaliacao["disciplina_id"],
                Avaliacao.periodo_id.is_not_distinct_from(avaliacao["periodo_id"]),
                Avaliacao.id != avaliacao_id, func.lower(Avaliacao.nome) == func.lower(campos["nome"]),
            )) is not None:
                raise ValueError("Já existe uma avaliação com esse nome neste período.")
        return _dict_linha(s.execute(
            update(Avaliacao).where(Avaliacao.id == avaliacao_id).values(**campos)
            .returning(*Avaliacao.__table__.columns)
        ).mappings().first())


def publicar_avaliacoes(disciplina_id, periodo_id=None):
    with sessao() as s:
        tem_notas = select(Nota.avaliacao_id).where(Nota.avaliacao_id == Avaliacao.id).exists()
        consulta = update(Avaliacao).where(
            Avaliacao.disciplina_id == disciplina_id, ~Avaliacao.publicada, tem_notas,
        )
        if periodo_id is not None:
            consulta = consulta.where(Avaliacao.periodo_id == periodo_id)
        return s.execute(consulta.values(publicada=True)).rowcount


def inserir_conselho(aluno_id, disciplina_id):
    with sessao() as s:
        s.execute(pg_insert(Conselho).values(aluno_id=aluno_id, disciplina_id=disciplina_id)
                  .on_conflict_do_nothing())


def excluir_conselho(aluno_id, disciplina_id):
    with sessao() as s:
        s.execute(delete(Conselho).where(Conselho.aluno_id == aluno_id, Conselho.disciplina_id == disciplina_id))


def listar_conselho(aluno_id=None, professor_id=None):
    with sessao() as s:
        consulta = select(Conselho.aluno_id, Conselho.disciplina_id).join(
            Disciplina, Disciplina.id == Conselho.disciplina_id
        )
        if aluno_id is not None:
            consulta = consulta.where(Conselho.aluno_id == aluno_id)
        if professor_id is not None:
            consulta = consulta.where(Disciplina.professor_id == professor_id)
        return [_dict_linha(linha) for linha in s.execute(
            consulta.order_by(Conselho.aluno_id, Conselho.disciplina_id)
        ).mappings()]


def inserir_avaliacao(disciplina_id, nome, peso, periodo_id=None, publicada=False):
    with sessao() as s:
        return _dict_linha(s.execute(
            insert(Avaliacao).values(disciplina_id=disciplina_id, nome=nome, peso=peso,
                                    periodo_id=periodo_id, publicada=publicada)
            .returning(Avaliacao.id, Avaliacao.disciplina_id, Avaliacao.nome, Avaliacao.peso)
        ).mappings().first())


def inserir_avaliacao_se_couber(disciplina_id, nome, peso):
    with sessao() as s:
        if s.scalar(select(Disciplina.id).where(Disciplina.id == disciplina_id).with_for_update()) is None:
            return None
        soma = int(s.scalar(select(func.coalesce(func.sum(Avaliacao.peso), 0))
                            .where(Avaliacao.disciplina_id == disciplina_id)))
        if soma + peso > 100:
            return {"soma": soma}
        avaliacao = _dict_linha(s.execute(
            insert(Avaliacao).values(disciplina_id=disciplina_id, nome=nome, peso=peso)
            .returning(*Avaliacao.__table__.columns)
        ).mappings().first())
        return {"avaliacao": avaliacao}


def atualizar_avaliacao_se_couber(avaliacao_id, disciplina_id, **campos):
    with sessao() as s:
        # O mesmo bloqueio do POST serializa as alterações de peso da disciplina.
        if s.scalar(select(Disciplina.id).where(Disciplina.id == disciplina_id).with_for_update()) is None:
            return None
        atual = s.execute(
            select(*Avaliacao.__table__.columns).where(Avaliacao.id == avaliacao_id)
        ).mappings().first()
        if atual is None:
            return None
        soma = int(s.scalar(select(func.coalesce(func.sum(Avaliacao.peso), 0)).where(
            Avaliacao.disciplina_id == disciplina_id, Avaliacao.id != avaliacao_id,
        )))
        if soma + campos.get("peso", atual["peso"]) > 100:
            return {"soma": soma}
        avaliacao = _dict_linha(s.execute(
            update(Avaliacao).where(Avaliacao.id == avaliacao_id).values(**campos)
            .returning(*Avaliacao.__table__.columns)
        ).mappings().first())
        if "peso" in campos:
            alunos = list(s.scalars(select(Nota.aluno_id).where(Nota.avaliacao_id == avaliacao_id)))
            for aluno_id in alunos:
                _recalcular_media(s, aluno_id)
        return {"avaliacao": avaliacao}


def listar_avaliacoes(disciplina_id):
    with sessao() as s:
        return [_dict_modelo(item) for item in s.scalars(
            select(Avaliacao).where(Avaliacao.disciplina_id == disciplina_id)
            .order_by(Avaliacao.periodo_id, Avaliacao.tipo, Avaliacao.id)
        )]


def buscar_avaliacao(avaliacao_id):
    with sessao() as s:
        return _dict_modelo(s.get(Avaliacao, avaliacao_id))


def aluno_matriculado(aluno_id, disciplina_id):
    with sessao() as s:
        return s.scalar(select(Matricula.id).where(
            Matricula.aluno_id == aluno_id, Matricula.disciplina_id == disciplina_id
        )) is not None


def _recalcular_media(cursor, aluno_id):
    if not isinstance(cursor, Session):
        from sqlalchemy.engine import Connection

        # A Session emprestada enxerga as notas da transação externa sem encerrá-la.
        conexao = Connection(_obter_engine(), connection=cursor.connection)
        conexao.begin()
        with Session(bind=conexao, join_transaction_mode="rollback_only") as s:
            try:
                return _recalcular_media(s, aluno_id)
            except IntegrityError as erro:
                raise erro.orig from None
    # Usa a mesma Session para enxergar a nota ainda não confirmada na transação.
    materias = regras.montar_boletim(linhas_boletim(aluno_id, cursor=cursor), buscar_regra_avaliacao(cursor))
    media = regras.media_simples([m["media"] for m in materias])
    cursor.execute(update(Aluno).where(Aluno.id == aluno_id).values(media=media if media is not None else 0))


def lancar_nota(avaliacao_id, aluno_id, valor):
    with sessao() as s:
        s.execute(pg_insert(Nota).values(avaliacao_id=avaliacao_id, aluno_id=aluno_id, valor=valor)
                  .on_conflict_do_update(index_elements=[Nota.avaliacao_id, Nota.aluno_id], set_={"valor": valor}))
        _recalcular_media(s, aluno_id)


def apagar_nota(avaliacao_id, aluno_id):
    with sessao() as s:
        excluido = s.execute(delete(Nota).where(
            Nota.avaliacao_id == avaliacao_id, Nota.aluno_id == aluno_id,
        )).rowcount > 0
        if excluido:
            _recalcular_media(s, aluno_id)
        return excluido


def avaliacao_tem_notas(avaliacao_id):
    with sessao() as s:
        return s.scalar(select(Nota.avaliacao_id).where(Nota.avaliacao_id == avaliacao_id).limit(1)) is not None


def excluir_avaliacao(avaliacao_id):
    with sessao() as s:
        tem_notas = select(Nota.avaliacao_id).where(Nota.avaliacao_id == avaliacao_id).exists()
        return s.execute(delete(Avaliacao).where(
            Avaliacao.id == avaliacao_id, Avaliacao.tipo == "extra", ~tem_notas
        )).rowcount


def linhas_boletim(aluno_id=None, professor_id=None, cursor=None):
    from sqlalchemy import Float

    if cursor is None:
        with sessao() as s:
            return linhas_boletim(aluno_id, professor_id, cursor=s)
    if not isinstance(cursor, Session):
        from sqlalchemy.engine import Connection

        # Só fecha a Session; a conexão e a transação pertencem ao chamador.
        conexao = Connection(_obter_engine(), connection=cursor.connection)
        conexao.begin()
        with Session(bind=conexao, join_transaction_mode="rollback_only") as s:
            try:
                return linhas_boletim(aluno_id, professor_id, cursor=s)
            except IntegrityError as erro:
                raise erro.orig from None
    consulta = select(
        Matricula.aluno_id, Disciplina.id.label("d_id"), Disciplina.nome.label("d_nome"),
        Disciplina.carga_horaria, Avaliacao.id.label("a_id"), Avaliacao.nome.label("a_nome"),
        Avaliacao.peso.cast(Float).label("peso"), Nota.valor.cast(Float).label("valor"),
        Avaliacao.periodo_id, Avaliacao.tipo, Avaliacao.item_id, Avaliacao.publicada, Avaliacao.prazo,
    ).select_from(Matricula).join(Disciplina, Disciplina.id == Matricula.disciplina_id)
    consulta = consulta.outerjoin(Avaliacao, Avaliacao.disciplina_id == Disciplina.id).outerjoin(
        Nota, (Nota.avaliacao_id == Avaliacao.id) & (Nota.aluno_id == Matricula.aluno_id)
    )
    if aluno_id is not None:
        consulta = consulta.where(Matricula.aluno_id == aluno_id)
    if professor_id is not None:
        consulta = consulta.where(Disciplina.professor_id == professor_id)
    linhas = [_dict_linha(linha) for linha in cursor.execute(
        consulta.order_by(Matricula.aluno_id, Disciplina.id, Avaliacao.id)
    ).mappings()]
    for linha in linhas:
        if linha["peso"] is not None and linha["peso"].is_integer():
            linha["peso"] = int(linha["peso"])
    return linhas


def avaliacoes_pendentes(professor_id=None):
    periodos = [p["id"] for p in buscar_regra_avaliacao()["periodos"] if not p["fechado"]]
    with sessao() as s:
        tem_nota = select(Nota.avaliacao_id).where(
            Nota.avaliacao_id == Avaliacao.id, Nota.aluno_id == Matricula.aluno_id,
        ).correlate(Avaliacao, Matricula).exists()
        aluno_pendente = select(Matricula.id).where(
            Matricula.disciplina_id == Disciplina.id, ~tem_nota,
        ).correlate(Disciplina, Avaliacao).exists()
        consulta = select(
            Disciplina.id.label("d_id"), Disciplina.nome.label("d_nome"), Disciplina.carga_horaria,
            Avaliacao.id.label("a_id"), Avaliacao.nome.label("a_nome"), Avaliacao.peso,
            Avaliacao.periodo_id, Avaliacao.tipo, Avaliacao.item_id, Avaliacao.publicada, Avaliacao.prazo,
        ).select_from(Avaliacao).join(Disciplina, Disciplina.id == Avaliacao.disciplina_id)
        consulta = consulta.join(Semestre, Semestre.id == Disciplina.semestre_id).where(
            Semestre.encerrado_em.is_(None), Avaliacao.periodo_id.in_(periodos), aluno_pendente,
        )
        if professor_id is not None:
            consulta = consulta.where(Disciplina.professor_id == professor_id)
        return [_dict_linha(linha) for linha in s.execute(
            consulta.order_by(Disciplina.id, Avaliacao.id)
        ).mappings()]


# --------------------------------------------------------------------------
# FREQUENCIA (aulas e presencas)
# --------------------------------------------------------------------------

def agenda_do_dia(data, professor_id=None):
    chamada = select(Presenca.aula_id).where(Presenca.aula_id == Aula.id).exists()
    presentes = select(func.count()).select_from(Presenca).where(
        Presenca.aula_id == Aula.id, Presenca.presente.is_(True)
    ).correlate(Aula).scalar_subquery()
    total = select(func.count()).select_from(Matricula).where(
        Matricula.disciplina_id == Aula.disciplina_id
    ).correlate(Aula).scalar_subquery()
    consulta = (
        select(Aula.id.label("aula_id"), Aula.disciplina_id, Disciplina.nome.label("disciplina_nome"),
               Aula.data, func.to_char(Aula.hora_inicio, "HH24:MI").label("hora_inicio"),
               func.to_char(Aula.hora_fim, "HH24:MI").label("hora_fim"),
               Aula.status, Aula.origem, Aula.remarcada_de, chamada.label("chamada_feita"),
               presentes.label("presentes"), total.label("total"))
        .select_from(Aula).join(Disciplina, Disciplina.id == Aula.disciplina_id)
        .where(Aula.data == data)
        .order_by(Aula.hora_inicio.nulls_last(), Disciplina.nome, Aula.id)
    )
    if professor_id is not None:
        consulta = consulta.where(Disciplina.professor_id == professor_id)
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(consulta).mappings()]


def agenda_do_mes(inicio, professor_id=None):
    from sqlalchemy import Date, cast, literal_column

    chamada = select(Presenca.aula_id).where(Presenca.aula_id == Aula.id).exists()
    consulta = (
        select(Aula.data, Aula.id.label("aula_id"), Aula.disciplina_id,
               Disciplina.nome.label("disciplina_nome"), Aula.status, chamada.label("chamada_feita"))
        .select_from(Aula).join(Disciplina, Disciplina.id == Aula.disciplina_id)
        .where(Aula.data >= inicio, Aula.data < cast(inicio, Date) + literal_column("INTERVAL '1 month'"))
        .order_by(Aula.data, Aula.hora_inicio.nulls_last(), Disciplina.nome, Aula.id)
    )
    if professor_id is not None:
        consulta = consulta.where(Disciplina.professor_id == professor_id)
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(consulta).mappings()]


def inserir_aula(disciplina_id, data, hora_inicio=None, hora_fim=None):
    with sessao() as s:
        return _dict_linha(s.execute(
            insert(Aula).values(disciplina_id=disciplina_id, data=data, hora_inicio=hora_inicio,
                                hora_fim=hora_fim, origem="extra")
            .returning(Aula.id, Aula.disciplina_id, Aula.data,
                       func.to_char(Aula.hora_inicio, "HH24:MI").label("hora_inicio"),
                       func.to_char(Aula.hora_fim, "HH24:MI").label("hora_fim"),
                       Aula.status, Aula.origem, Aula.remarcada_de)
        ).mappings().first())


def buscar_aula(aula_id):
    with sessao() as s:
        return _dict_modelo(s.get(Aula, aula_id))


def buscar_aula_do_dia(disciplina_id, data):
    with sessao() as s:
        return _dict_modelo(s.scalars(select(Aula).where(
            Aula.disciplina_id == disciplina_id, Aula.data == data
        )).first())


def atualizar_aula(aula_id, **campos):
    from sqlalchemy import case

    if "data" in campos:
        campos["remarcada_de"] = case(
            (Aula.data != campos["data"], func.coalesce(Aula.remarcada_de, Aula.data)),
            else_=Aula.remarcada_de,
        )
    with sessao() as s:
        return _dict_linha(s.execute(
            update(Aula).where(Aula.id == aula_id).values(**campos)
            .returning(Aula.id, Aula.disciplina_id, Aula.data,
                       func.to_char(Aula.hora_inicio, "HH24:MI").label("hora_inicio"),
                       func.to_char(Aula.hora_fim, "HH24:MI").label("hora_fim"),
                       Aula.status, Aula.origem, Aula.remarcada_de)
        ).mappings().first())


def registrar_chamada(disciplina_id, data, presencas):
    # uma transacao so: se algum aluno nao existir, nada e gravado
    with sessao() as s:
        s.execute(pg_insert(Aula).values(disciplina_id=disciplina_id, data=data)
                  .on_conflict_do_nothing(index_elements=[Aula.disciplina_id, Aula.data]))
        aula_id = s.scalar(select(Aula.id).where(Aula.disciplina_id == disciplina_id, Aula.data == data))
        for item in presencas:
            insercao = pg_insert(Presenca).values(
                aula_id=aula_id, aluno_id=item["aluno_id"], presente=item["presente"]
            )
            s.execute(insercao.on_conflict_do_update(
                index_elements=[Presenca.aula_id, Presenca.aluno_id],
                set_={"presente": insercao.excluded.presente},
            ))


def listar_aulas(disciplina_id):
    from sqlalchemy import literal_column

    # A migração também lê aulas antes de acrescentar as colunas novas.
    with sessao() as s:
        return [dict(linha) for linha in s.execute(
            select(literal_column("*")).select_from(Aula)
            .where(Aula.disciplina_id == disciplina_id).order_by(Aula.data)
        ).mappings()]


def aulas_das_disciplinas(disciplina_ids):
    chamada = select(Presenca.aula_id).where(Presenca.aula_id == Aula.id).exists()
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(
            select(Aula.id, Aula.disciplina_id, Aula.data,
                   func.to_char(Aula.hora_inicio, "HH24:MI").label("hora_inicio"),
                   func.to_char(Aula.hora_fim, "HH24:MI").label("hora_fim"),
                   Aula.status, Aula.origem, Aula.remarcada_de, chamada.label("chamada_feita"))
            .where(Aula.disciplina_id.in_(list(disciplina_ids)))
            .order_by(Aula.data, Aula.hora_inicio.nulls_last(), Aula.id)
        ).mappings()]


def presencas_do_dia(disciplina_id, data):
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(
            select(Presenca.aluno_id, Presenca.presente)
            .join(Aula, Aula.id == Presenca.aula_id)
            .where(Aula.disciplina_id == disciplina_id, Aula.data == data)
            .order_by(Presenca.aluno_id)
        ).mappings()]


def presencas_das_aulas(aula_ids):
    with sessao() as s:
        return [_dict_modelo(item) for item in s.scalars(
            select(Presenca).where(Presenca.aula_id.in_(list(aula_ids)))
            .order_by(Presenca.aula_id, Presenca.aluno_id)
        )]


def frequencia_da_turma(disciplina_id, professor_id=None):
    from sqlalchemy import Integer, Numeric, cast
    from sqlalchemy.dialects.postgresql import ARRAY

    medias = {aluno_id: regras.media_simples(valores) for aluno_id, valores in medias_por_aluno(professor_id).items()}
    medias = func.unnest(cast(list(medias), ARRAY(Integer)), cast(list(medias.values()), ARRAY(Numeric)))
    medias = medias.table_valued("id", "media").render_derived(name="medias")
    chamada = select(Presenca.aula_id).where(Presenca.aula_id == Aula.id).exists()
    aulas = select(func.count()).select_from(Aula).where(
        Aula.disciplina_id == Matricula.disciplina_id, Aula.status == "agendada", chamada
    ).correlate(Matricula).scalar_subquery()
    presentes = (
        select(func.count()).select_from(Presenca).join(Aula, Aula.id == Presenca.aula_id)
        .where(Aula.disciplina_id == Matricula.disciplina_id, Presenca.aluno_id == Aluno.id,
               Presenca.presente.is_(True))
        .correlate(Matricula, Aluno).scalar_subquery()
    )
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(
            select(Aluno.id, Aluno.nome, Aluno.idade, Aluno.matricula, Aluno.turma_id,
                   Turma.nome.label("turma_nome"), cast(func.coalesce(medias.c.media, 0), Numeric(4, 2)).label("media"),
                   aulas.label("aulas"), presentes.label("presentes"))
            .select_from(Matricula).join(Aluno, Aluno.id == Matricula.aluno_id)
            .outerjoin(Turma, Turma.id == Aluno.turma_id).outerjoin(medias, medias.c.id == Aluno.id)
            .where(Matricula.disciplina_id == disciplina_id).order_by(Aluno.id)
        ).mappings()]


def linhas_frequencia_aluno(aluno_id, professor_id=None):
    chamada = select(Presenca.aula_id).where(Presenca.aula_id == Aula.id).exists()
    aulas = select(func.count()).select_from(Aula).where(
        Aula.disciplina_id == Disciplina.id, Aula.status == "agendada", chamada
    ).correlate(Disciplina).scalar_subquery()
    presentes = (
        select(func.count()).select_from(Presenca).join(Aula, Aula.id == Presenca.aula_id)
        .where(Aula.disciplina_id == Disciplina.id, Presenca.aluno_id == Matricula.aluno_id,
               Presenca.presente.is_(True))
        .correlate(Disciplina, Matricula).scalar_subquery()
    )
    consulta = (
        select(Disciplina.id.label("d_id"), Disciplina.nome.label("d_nome"), Disciplina.carga_horaria,
               aulas.label("aulas"), presentes.label("presentes"))
        .select_from(Matricula).join(Disciplina, Disciplina.id == Matricula.disciplina_id)
        .where(Matricula.aluno_id == aluno_id).order_by(Disciplina.id)
    )
    if professor_id is not None:
        consulta = consulta.where(Disciplina.professor_id == professor_id)
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(consulta).mappings()]


# --------------------------------------------------------------------------
# AVISOS
# --------------------------------------------------------------------------

def inserir_aviso(titulo, mensagem, data, disciplina_id=None, autor_id=None):
    from sqlalchemy import literal_column

    with sessao() as s:
        insercao = insert(Aviso).values(titulo=titulo, mensagem=mensagem, data=data)
        # Avisos gerais também são criados no esquema anterior à migração dos vínculos.
        consulta = select(literal_column("*")).select_from(Aviso)
        if disciplina_id is not None or autor_id is not None:
            insercao = insercao.values(disciplina_id=disciplina_id, autor_id=autor_id)
            consulta = select(
                *Aviso.__table__.columns, Disciplina.nome.label("disciplina_nome"),
                Usuario.nome.label("autor_nome")
            ).outerjoin(Disciplina, Disciplina.id == Aviso.disciplina_id).outerjoin(Usuario, Usuario.id == Aviso.autor_id)
        aviso_id = s.scalar(insercao.returning(Aviso.id))
        return _dict_linha(s.execute(
            consulta.where(Aviso.id == aviso_id)
        ).mappings().first())


def listar_avisos(q=None, pagina=1, tamanho=10, professor_id=None, aluno_id=None):
    condicoes = []
    valores = []
    if professor_id is not None:
        condicoes.append("(disciplina_id IS NULL OR EXISTS (SELECT 1 FROM disciplinas d WHERE d.id = avisos.disciplina_id AND d.professor_id = %s))")
        valores.append(professor_id)
    if aluno_id is not None:
        condicoes.append("(disciplina_id IS NULL OR EXISTS (SELECT 1 FROM matriculas m WHERE m.disciplina_id = avisos.disciplina_id AND m.aluno_id = %s))")
        valores.append(aluno_id)
    if q is not None:
        condicoes.append("titulo ILIKE %s")
        valores.append(f"%{q}%")
    return listar_paginado(
        """(SELECT a.*, d.nome AS disciplina_nome, u.nome AS autor_nome FROM avisos a
            LEFT JOIN disciplinas d ON d.id = a.disciplina_id
            LEFT JOIN usuarios u ON u.id = a.autor_id) AS avisos""",
        condicoes, valores, "data DESC, id DESC", pagina, tamanho,
    )


def buscar_aviso(aviso_id):
    with sessao() as s:
        return _dict_modelo(s.get(Aviso, aviso_id))


def atualizar_aviso(aviso_id, **campos):
    with sessao() as s:
        atualizado = s.scalar(
            update(Aviso).where(Aviso.id == aviso_id).values(**campos)
            .returning(Aviso.id)
        )
        return _dict_linha(s.execute(
            select(*Aviso.__table__.columns, Disciplina.nome.label("disciplina_nome"),
                   Usuario.nome.label("autor_nome"))
            .outerjoin(Disciplina, Disciplina.id == Aviso.disciplina_id)
            .outerjoin(Usuario, Usuario.id == Aviso.autor_id).where(Aviso.id == atualizado)
        ).mappings().first())


def excluir_aviso(aviso_id):
    with sessao() as s:
        return s.execute(delete(Aviso).where(Aviso.id == aviso_id)).rowcount > 0


# --------------------------------------------------------------------------
# EVENTOS (calendário)
# --------------------------------------------------------------------------

_COLUNAS_EVENTO = """
    e.id, e.tipo, e.titulo, e.data, e.fim,
    to_char(e.hora_inicio, 'HH24:MI') AS hora_inicio, to_char(e.hora_fim, 'HH24:MI') AS hora_fim,
    e.todas_turmas, e.disciplina_id, e.descricao,
    ARRAY(SELECT et.turma_id FROM eventos_turmas et WHERE et.evento_id = e.id ORDER BY et.turma_id) AS turma_ids
"""


def listar_eventos(usuario, de=None, ate=None):
    from sqlalchemy import Integer, cast
    from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by, array
    from models import EventoTurma

    # O recorte por perfil mora aqui: escola vê tudo; professor e aluno, os gerais e os das turmas deles.
    turma_ids = (select(func.array_agg(aggregate_order_by(EventoTurma.turma_id, EventoTurma.turma_id)))
                 .where(EventoTurma.evento_id == Evento.id).correlate(Evento).scalar_subquery())
    consulta = select(
        Evento.id, Evento.tipo, Evento.titulo, Evento.data, Evento.fim,
        func.to_char(Evento.hora_inicio, "HH24:MI").label("hora_inicio"),
        func.to_char(Evento.hora_fim, "HH24:MI").label("hora_fim"),
        Evento.todas_turmas, Evento.disciplina_id, Evento.descricao,
        func.coalesce(turma_ids, cast(array([]), ARRAY(Integer))).label("turma_ids"),
    )
    if usuario["perfil"] == "professor":
        consulta = consulta.where(Evento.todas_turmas | select(EventoTurma.evento_id)
            .join(Disciplina, Disciplina.turma_id == EventoTurma.turma_id)
            .where(EventoTurma.evento_id == Evento.id, Disciplina.professor_id == usuario["id"]).exists())
    elif usuario["perfil"] == "aluno":
        consulta = consulta.where(Evento.todas_turmas | select(EventoTurma.evento_id)
            .join(Aluno, Aluno.turma_id == EventoTurma.turma_id)
            .where(EventoTurma.evento_id == Evento.id, Aluno.id == usuario["aluno_id"]).exists()
            | select(EventoTurma.evento_id)
            .join(Disciplina, Disciplina.turma_id == EventoTurma.turma_id)
            .join(Matricula, Matricula.disciplina_id == Disciplina.id)
            .where(EventoTurma.evento_id == Evento.id, Matricula.aluno_id == usuario["aluno_id"]).exists())
    if de is not None:
        consulta = consulta.where(func.coalesce(Evento.fim, Evento.data) >= de)
    if ate is not None:
        consulta = consulta.where(Evento.data <= ate)
    with sessao() as s:
        return [dict(linha) for linha in s.execute(
            consulta.order_by(Evento.data, Evento.hora_inicio, Evento.id)
        ).mappings()]


def buscar_evento(evento_id):
    from sqlalchemy import Integer, cast
    from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by, array
    from models import EventoTurma

    turma_ids = (select(func.array_agg(aggregate_order_by(EventoTurma.turma_id, EventoTurma.turma_id)))
                 .where(EventoTurma.evento_id == Evento.id).correlate(Evento).scalar_subquery())
    with sessao() as s:
        return _dict_linha(s.execute(
            select(Evento.id, Evento.tipo, Evento.titulo, Evento.data, Evento.fim,
                   func.to_char(Evento.hora_inicio, "HH24:MI").label("hora_inicio"),
                   func.to_char(Evento.hora_fim, "HH24:MI").label("hora_fim"),
                   Evento.todas_turmas, Evento.disciplina_id, Evento.descricao,
                   func.coalesce(turma_ids, cast(array([]), ARRAY(Integer))).label("turma_ids"))
            .where(Evento.id == evento_id)
        ).mappings().first())


def turmas_existem(turma_ids):
    with sessao() as s:
        achadas = list(s.scalars(select(Turma.id).where(Turma.id.in_(list(turma_ids)))))
        return len(achadas) == len(set(turma_ids))


def disciplina_existe(disciplina_id):
    with sessao() as s:
        return s.get(Disciplina, disciplina_id) is not None


def salvar_evento(evento, evento_id=None):
    from sqlalchemy import Integer, cast
    from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by, array
    from models import EventoTurma

    # Cria (evento_id None) ou troca o evento inteiro; as turmas vão juntas, na mesma transação.
    campos = {nome: evento[nome] for nome in (
        "tipo", "titulo", "data", "fim", "hora_inicio", "hora_fim", "todas_turmas", "disciplina_id", "descricao",
    )}
    with sessao() as s:
        if evento_id is None:
            evento_id = s.scalar(insert(Evento).values(**campos).returning(Evento.id))
        else:
            s.execute(update(Evento).where(Evento.id == evento_id).values(**campos))
            s.execute(delete(EventoTurma).where(EventoTurma.evento_id == evento_id))
        for turma_id in sorted(set(evento["turma_ids"])):
            s.execute(insert(EventoTurma).values(evento_id=evento_id, turma_id=turma_id))
        turma_ids = (select(func.array_agg(aggregate_order_by(EventoTurma.turma_id, EventoTurma.turma_id)))
                     .where(EventoTurma.evento_id == Evento.id).correlate(Evento).scalar_subquery())
        return _dict_linha(s.execute(
            select(Evento.id, Evento.tipo, Evento.titulo, Evento.data, Evento.fim,
                   func.to_char(Evento.hora_inicio, "HH24:MI").label("hora_inicio"),
                   func.to_char(Evento.hora_fim, "HH24:MI").label("hora_fim"),
                   Evento.todas_turmas, Evento.disciplina_id, Evento.descricao,
                   func.coalesce(turma_ids, cast(array([]), ARRAY(Integer))).label("turma_ids"))
            .where(Evento.id == evento_id)
        ).mappings().first())


def excluir_evento(evento_id):
    with sessao() as s:
        return s.execute(delete(Evento).where(Evento.id == evento_id)).rowcount > 0


# --------------------------------------------------------------------------
# PEDIDOS DE AULA EXTRA
# --------------------------------------------------------------------------

_SELECT_PEDIDO = """
    SELECT p.id, p.professor_id, COALESCE(u.nome, u.email) AS professor_nome,
           p.disciplina_id, d.nome AS disciplina_nome, p.data,
           to_char(p.hora_inicio, 'HH24:MI') AS hora_inicio, to_char(p.hora_fim, 'HH24:MI') AS hora_fim,
           p.sala_id, p.motivo, p.status, p.resposta, p.sug_data,
           to_char(p.sug_hora_inicio, 'HH24:MI') AS sug_hora_inicio,
           to_char(p.sug_hora_fim, 'HH24:MI') AS sug_hora_fim, p.sug_sala_id, p.aula_id
    FROM pedidos_aula p
    JOIN usuarios u ON u.id = p.professor_id
    JOIN disciplinas d ON d.id = p.disciplina_id
"""


def _montar_pedido(linha):
    # A sugestão só existe no status 'sugestao'; as colunas sug_* viram um objeto.
    sugestao = None
    if linha["sug_data"] is not None:
        sugestao = {
            "data": linha["sug_data"], "hora_inicio": linha["sug_hora_inicio"],
            "hora_fim": linha["sug_hora_fim"], "sala_id": linha["sug_sala_id"],
        }
    pedido = {c: v for c, v in linha.items() if not c.startswith("sug_")}
    pedido["sugestao"] = sugestao
    return pedido


def listar_pedidos(usuario):
    # Escola vê todos; professor, os seus; aluno, só os aprovados das disciplinas dele (sem motivo nem resposta).
    consulta = (select(
        PedidoAula.id, PedidoAula.professor_id,
        func.coalesce(Usuario.nome, Usuario.email).label("professor_nome"),
        PedidoAula.disciplina_id, Disciplina.nome.label("disciplina_nome"), PedidoAula.data,
        func.to_char(PedidoAula.hora_inicio, "HH24:MI").label("hora_inicio"),
        func.to_char(PedidoAula.hora_fim, "HH24:MI").label("hora_fim"),
        PedidoAula.sala_id, PedidoAula.motivo, PedidoAula.status, PedidoAula.resposta, PedidoAula.sug_data,
        func.to_char(PedidoAula.sug_hora_inicio, "HH24:MI").label("sug_hora_inicio"),
        func.to_char(PedidoAula.sug_hora_fim, "HH24:MI").label("sug_hora_fim"),
        PedidoAula.sug_sala_id, PedidoAula.aula_id,
    ).select_from(PedidoAula).join(Usuario, Usuario.id == PedidoAula.professor_id)
        .join(Disciplina, Disciplina.id == PedidoAula.disciplina_id))
    if usuario["perfil"] == "professor":
        consulta = consulta.where(PedidoAula.professor_id == usuario["id"], Disciplina.professor_id == usuario["id"])
    elif usuario["perfil"] == "aluno":
        consulta = consulta.where(PedidoAula.status == "aprovada", select(Matricula.id)
            .where(Matricula.disciplina_id == PedidoAula.disciplina_id,
                   Matricula.aluno_id == usuario["aluno_id"]).exists())
    with sessao() as s:
        pedidos = [_montar_pedido(linha) for linha in s.execute(
            consulta.order_by(PedidoAula.criado_em.desc(), PedidoAula.id.desc())
        ).mappings()]
    if usuario["perfil"] == "aluno":
        for pedido in pedidos:
            pedido["motivo"] = ""
            pedido["resposta"] = ""
    return pedidos


def buscar_pedido(pedido_id):
    with sessao() as s:
        linha = s.execute(
            select(PedidoAula.id, PedidoAula.professor_id,
                   func.coalesce(Usuario.nome, Usuario.email).label("professor_nome"),
                   PedidoAula.disciplina_id, Disciplina.nome.label("disciplina_nome"), PedidoAula.data,
                   func.to_char(PedidoAula.hora_inicio, "HH24:MI").label("hora_inicio"),
                   func.to_char(PedidoAula.hora_fim, "HH24:MI").label("hora_fim"),
                   PedidoAula.sala_id, PedidoAula.motivo, PedidoAula.status, PedidoAula.resposta,
                   PedidoAula.sug_data,
                   func.to_char(PedidoAula.sug_hora_inicio, "HH24:MI").label("sug_hora_inicio"),
                   func.to_char(PedidoAula.sug_hora_fim, "HH24:MI").label("sug_hora_fim"),
                   PedidoAula.sug_sala_id, PedidoAula.aula_id)
            .select_from(PedidoAula)
            .join(Usuario, Usuario.id == PedidoAula.professor_id)
            .join(Disciplina, Disciplina.id == PedidoAula.disciplina_id)
            .where(PedidoAula.id == pedido_id)
        ).mappings().first()
        return _montar_pedido(linha) if linha is not None else None


def inserir_pedido(professor_id, disciplina_id, data, hora_inicio, hora_fim, sala_id, motivo):
    with sessao() as s:
        pedido_id = s.scalar(insert(PedidoAula).values(
            professor_id=professor_id, disciplina_id=disciplina_id, data=data,
            hora_inicio=hora_inicio, hora_fim=hora_fim, sala_id=sala_id, motivo=motivo,
        ).returning(PedidoAula.id))
    return buscar_pedido(pedido_id)


def responder_pedido(pedido_id, status_atual, status_novo, **campos):
    # Só muda se o pedido ainda estiver no status esperado; devolve None se alguém respondeu antes.
    with sessao() as s:
        atualizado = s.scalar(
            update(PedidoAula).where(PedidoAula.id == pedido_id, PedidoAula.status == status_atual)
            .values(status=status_novo, **campos).returning(PedidoAula.id)
        )
    return buscar_pedido(pedido_id) if atualizado is not None else None


def aprovar_pedido(pedido_id, status_atual, aceitar_sugestao=False):
    # Cria a aula extra e marca o pedido como aprovado, na mesma transação. None = já respondido.
    with sessao() as s:
        pedido = _dict_linha(s.execute(
            select(*PedidoAula.__table__.columns)
            .where(PedidoAula.id == pedido_id, PedidoAula.status == status_atual).with_for_update()
        ).mappings().first())
        if pedido is None:
            return None
        if aceitar_sugestao:
            data, inicio, fim, sala_id = pedido["sug_data"], pedido["sug_hora_inicio"], pedido["sug_hora_fim"], pedido["sug_sala_id"]
        else:
            data, inicio, fim, sala_id = pedido["data"], pedido["hora_inicio"], pedido["hora_fim"], pedido["sala_id"]
        if sala_id is None:
            sala_id = s.scalar(select(Disciplina.sala_id).where(Disciplina.id == pedido["disciplina_id"]))
        aula_id = s.scalar(insert(Aula).values(
            disciplina_id=pedido["disciplina_id"], data=data, hora_inicio=inicio, hora_fim=fim, origem="extra",
        ).returning(Aula.id))
        s.execute(update(PedidoAula).where(PedidoAula.id == pedido_id).values(
            status="aprovada", aula_id=aula_id, data=data, hora_inicio=inicio, hora_fim=fim, sala_id=sala_id,
            sug_data=None, sug_hora_inicio=None, sug_hora_fim=None, sug_sala_id=None,
        ))
    return buscar_pedido(pedido_id)


def sala_efetiva_da_aula(aula_id):
    # Mesma regra de aulas_do_dia_no_semestre: pedido que criou a aula, item da grade ou disciplina.
    from sqlalchemy import Integer, cast
    from models import Grade

    with sessao() as s:
        return s.scalar(
            select(func.coalesce(PedidoAula.sala_id, Grade.sala_id, Disciplina.sala_id))
            .select_from(Aula).join(Disciplina, Disciplina.id == Aula.disciplina_id)
            .outerjoin(PedidoAula, PedidoAula.aula_id == Aula.id)
            .outerjoin(Grade, (Grade.disciplina_id == Aula.disciplina_id)
                       & (Grade.dia_semana == cast(func.extract("isodow", Aula.data), Integer))
                       & (Grade.hora_inicio == Aula.hora_inicio))
            .where(Aula.id == aula_id)
        )


def feriados_do_dia(data):
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(
            select(Evento.titulo, Evento.data, Evento.fim)
            .where(Evento.tipo == "feriado", Evento.data <= data, func.coalesce(Evento.fim, Evento.data) >= data)
            .order_by(Evento.data, Evento.id)
        ).mappings()]


def aulas_do_dia_no_semestre(data, semestre_id):
    # sala_id é a sala efetiva: a do pedido que criou a aula, a do item da grade ou a da disciplina.
    from sqlalchemy import Integer, cast
    from models import Grade

    sala_id = func.coalesce(PedidoAula.sala_id, Grade.sala_id, Disciplina.sala_id)
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(
            select(Aula.id, Aula.disciplina_id, Aula.status,
                   func.to_char(Aula.hora_inicio, "HH24:MI").label("hora_inicio"),
                   func.to_char(Aula.hora_fim, "HH24:MI").label("hora_fim"),
                   Disciplina.nome.label("disciplina_nome"), Disciplina.professor_id, Disciplina.turma_id,
                   Turma.nome.label("turma_nome"), sala_id.label("sala_id"), Sala.nome.label("sala_nome"))
            .select_from(Aula).join(Disciplina, Disciplina.id == Aula.disciplina_id)
            .outerjoin(Turma, Turma.id == Disciplina.turma_id)
            .outerjoin(PedidoAula, PedidoAula.aula_id == Aula.id)
            .outerjoin(Grade, (Grade.disciplina_id == Aula.disciplina_id)
                       & (Grade.dia_semana == cast(func.extract("isodow", Aula.data), Integer))
                       & (Grade.hora_inicio == Aula.hora_inicio))
            .outerjoin(Sala, Sala.id == sala_id)
            .where(Aula.data == data, Disciplina.semestre_id == semestre_id).order_by(Aula.id)
        ).mappings()]


def aulas_futuras_do_semestre(semestre_id, disciplina_id=None, professor_id=None):
    # Sem semestre_id, confere todas as aulas futuras do professor (menos as de semestre encerrado); sala_id e a sala efetiva.
    from sqlalchemy import Integer, cast
    from models import Grade

    dia_semana = cast(func.extract("isodow", Aula.data), Integer)
    sala_id = func.coalesce(PedidoAula.sala_id, Grade.sala_id, Disciplina.sala_id)
    encerrado = select(Semestre.id).where(
        Semestre.id == Disciplina.semestre_id, Semestre.encerrado_em.is_not(None)
    ).exists()
    consulta = (
        select(Aula.id, Aula.disciplina_id, Aula.data, Aula.origem, Aula.remarcada_de,
               dia_semana.label("dia_semana"),
               func.to_char(Aula.hora_inicio, "HH24:MI").label("hora_inicio"),
               func.to_char(Aula.hora_fim, "HH24:MI").label("hora_fim"),
               Disciplina.nome.label("disciplina_nome"), Disciplina.professor_id, Disciplina.turma_id,
               Turma.nome.label("turma_nome"), PedidoAula.sala_id.label("sala_pedido_id"),
               Grade.sala_id.label("sala_grade_id"), sala_id.label("sala_id"), Sala.nome.label("sala_nome"))
        .select_from(Aula).join(Disciplina, Disciplina.id == Aula.disciplina_id)
        .outerjoin(Turma, Turma.id == Disciplina.turma_id)
        .outerjoin(PedidoAula, PedidoAula.aula_id == Aula.id)
        .outerjoin(Grade, (Grade.disciplina_id == Aula.disciplina_id)
                   & (Grade.dia_semana == dia_semana) & (Grade.hora_inicio == Aula.hora_inicio))
        .outerjoin(Sala, Sala.id == sala_id)
        .where(Aula.data >= date.today(), Aula.status == "agendada", ~encerrado)
        .order_by(Aula.data, Aula.id)
    )
    if semestre_id is not None:
        consulta = consulta.where(Disciplina.semestre_id == semestre_id)
    if disciplina_id is not None:
        consulta = consulta.where(Disciplina.id == disciplina_id)
    if professor_id is not None:
        consulta = consulta.where(Disciplina.professor_id == professor_id)
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(consulta).mappings()]


# --------------------------------------------------------------------------
# DASHBOARD (consultas em bloco, 1 por assunto, sem N+1)
# --------------------------------------------------------------------------

def todos_alunos_resumo(professor_id=None):
    consulta = select(Aluno.id, Aluno.nome).order_by(Aluno.id)
    if professor_id is not None:
        matriculado = (
            select(Matricula.id).join(Disciplina, Disciplina.id == Matricula.disciplina_id)
            .where(Matricula.aluno_id == Aluno.id, Disciplina.professor_id == professor_id).exists()
        )
        consulta = consulta.where(matriculado)
    with sessao() as s:
        return [_dict_linha(linha) for linha in s.execute(consulta).mappings()]


def contar_disciplinas(professor_id=None):
    consulta = select(func.count()).select_from(Disciplina)
    if professor_id is not None:
        consulta = consulta.where(Disciplina.professor_id == professor_id)
    with sessao() as s:
        return s.scalar(consulta)


def medias_por_aluno(professor_id=None, so_publicadas=False):
    regra = buscar_regra_avaliacao()
    por_aluno = {}
    for linha in linhas_boletim(professor_id=professor_id):
        por_aluno.setdefault(linha["aluno_id"], []).append(linha)
    resultado = {}
    for aluno_id, linhas in por_aluno.items():
        materias = regras.montar_boletim(linhas, regra, so_publicadas=so_publicadas)
        resultado[aluno_id] = [m["media"] for m in materias]
    return resultado


def percentuais_por_aluno(professor_id=None):
    chamada = select(Presenca.aula_id).where(Presenca.aula_id == Aula.id).exists()
    aulas = select(func.count()).select_from(Aula).where(
        Aula.disciplina_id == Matricula.disciplina_id, Aula.status == "agendada", chamada
    ).correlate(Matricula).scalar_subquery()
    presentes = (
        select(func.count()).select_from(Presenca).join(Aula, Aula.id == Presenca.aula_id)
        .where(Aula.disciplina_id == Matricula.disciplina_id, Presenca.aluno_id == Matricula.aluno_id,
               Presenca.presente.is_(True))
        .correlate(Matricula).scalar_subquery()
    )
    consulta = (
        select(Matricula.aluno_id, aulas.label("aulas"), presentes.label("presentes"))
        .join(Disciplina, Disciplina.id == Matricula.disciplina_id)
    )
    if professor_id is not None:
        consulta = consulta.where(Disciplina.professor_id == professor_id)
    with sessao() as s:
        linhas = [_dict_linha(linha) for linha in s.execute(consulta).mappings()]
    resultado = {}
    for linha in linhas:
        resultado.setdefault(linha["aluno_id"], []).append((linha["presentes"], linha["aulas"]))
    return resultado
