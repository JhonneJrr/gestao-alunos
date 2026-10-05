-- =====================================================================
-- Esquema do banco "gestao_alunos" (Módulo 08 — CRUD Completo)
-- ---------------------------------------------------------------------
-- A API cria estas tabelas sozinha no startup (db.criar_tabelas).
-- Este arquivo serve para DEMONSTRAR o SQL na aula e para quem quiser
-- criar/inspecionar as tabelas manualmente no psql.
--
-- Criar o banco e o usuário (rode como superusuário, ex.: postgres):
--   CREATE DATABASE gestao_alunos;
--   CREATE USER curso WITH PASSWORD 'senha123';
--   GRANT ALL PRIVILEGES ON DATABASE gestao_alunos TO curso;
-- =====================================================================

CREATE TABLE IF NOT EXISTS alunos (
    id        SERIAL PRIMARY KEY,       -- id automático, único
    nome      VARCHAR(100) NOT NULL,
    idade     INTEGER,
    matricula VARCHAR(20) UNIQUE NOT NULL,  -- não pode repetir
    media     NUMERIC(4,2) DEFAULT 0
);

CREATE TABLE IF NOT EXISTS disciplinas (
    id            SERIAL PRIMARY KEY,
    nome          VARCHAR(100) NOT NULL UNIQUE,
    carga_horaria INTEGER NOT NULL
);

-- Tabela de JUNÇÃO: modela o "muitos-para-muitos".
-- Um aluno cursa várias disciplinas; uma disciplina tem vários alunos.
CREATE TABLE IF NOT EXISTS matriculas (
    id            SERIAL PRIMARY KEY,
    -- FOREIGN KEY: aluno_id precisa apontar para um aluno que existe.
    -- ON DELETE CASCADE: apagou o aluno -> apaga as matrículas dele.
    aluno_id      INTEGER REFERENCES alunos(id) ON DELETE CASCADE,
    disciplina_id INTEGER REFERENCES disciplinas(id) ON DELETE CASCADE,
    UNIQUE (aluno_id, disciplina_id)     -- mesma matrícula só uma vez
);

-- Consulta de exemplo: quais disciplinas o aluno de id=1 cursa?
--   SELECT d.nome
--   FROM disciplinas d
--   JOIN matriculas m ON m.disciplina_id = d.id
--   WHERE m.aluno_id = 1;

CREATE TABLE IF NOT EXISTS usuarios (
    id         SERIAL PRIMARY KEY,
    email      VARCHAR(120) UNIQUE NOT NULL,
    senha_hash TEXT NOT NULL,
    perfil     VARCHAR(10) NOT NULL CHECK (perfil IN ('professor', 'aluno')),
    aluno_id   INTEGER UNIQUE REFERENCES alunos(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS avaliacoes (
    id            SERIAL PRIMARY KEY,
    disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
    nome          VARCHAR(100) NOT NULL,
    peso          INTEGER NOT NULL CHECK (peso > 0 AND peso <= 100)
);

CREATE TABLE IF NOT EXISTS notas (
    avaliacao_id INTEGER REFERENCES avaliacoes(id) ON DELETE CASCADE,
    aluno_id     INTEGER REFERENCES alunos(id) ON DELETE CASCADE,
    valor        NUMERIC(4,2) NOT NULL CHECK (valor >= 0 AND valor <= 10),
    PRIMARY KEY (avaliacao_id, aluno_id)
);

CREATE TABLE IF NOT EXISTS aulas (
    id            SERIAL PRIMARY KEY,
    disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
    data          DATE NOT NULL,
    UNIQUE (disciplina_id, data)
);

CREATE TABLE IF NOT EXISTS presencas (
    aula_id  INTEGER REFERENCES aulas(id) ON DELETE CASCADE,
    aluno_id INTEGER REFERENCES alunos(id) ON DELETE CASCADE,
    presente BOOLEAN NOT NULL,
    PRIMARY KEY (aula_id, aluno_id)
);

CREATE TABLE IF NOT EXISTS avisos (
    id       SERIAL PRIMARY KEY,
    titulo   VARCHAR(100) NOT NULL,
    mensagem TEXT NOT NULL,
    data     DATE NOT NULL
);
