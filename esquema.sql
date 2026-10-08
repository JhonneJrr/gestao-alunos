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

CREATE TABLE IF NOT EXISTS semestres (
    id           SERIAL PRIMARY KEY,
    nome         VARCHAR(40) NOT NULL,
    inicio       DATE NOT NULL,
    fim          DATE NOT NULL CHECK (fim > inicio),
    encerrado_em TIMESTAMP NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS semestres_unico_ativo
ON semestres ((true)) WHERE encerrado_em IS NULL;

CREATE TABLE IF NOT EXISTS disciplinas (
    id            SERIAL PRIMARY KEY,
    nome          VARCHAR(100) NOT NULL,
    carga_horaria INTEGER NOT NULL,
    semestre_id   INTEGER REFERENCES semestres(id)
);

CREATE TABLE IF NOT EXISTS grade (
    id            SERIAL PRIMARY KEY,
    disciplina_id INTEGER REFERENCES disciplinas(id) ON DELETE CASCADE,
    dia_semana    SMALLINT CHECK (dia_semana BETWEEN 1 AND 7),
    hora_inicio   TIME,
    hora_fim      TIME CHECK (hora_fim > hora_inicio),
    UNIQUE (disciplina_id, dia_semana, hora_inicio)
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
    perfil     VARCHAR(10) NOT NULL CHECK (perfil IN ('escola', 'professor', 'aluno')),
    nome       VARCHAR(100) NULL,
    aluno_id   INTEGER UNIQUE REFERENCES alunos(id) ON DELETE CASCADE,
    senha_provisoria BOOLEAN NOT NULL DEFAULT FALSE
);

ALTER TABLE disciplinas ADD COLUMN IF NOT EXISTS
professor_id INTEGER NULL REFERENCES usuarios(id) ON DELETE SET NULL;

-- Turmas e salas da escola; cada aluno pode pertencer a uma turma.
CREATE TABLE IF NOT EXISTS turmas (
    id   SERIAL PRIMARY KEY,
    nome VARCHAR(40) NOT NULL UNIQUE
);

-- Alunos existentes ficam sem turma; a migracao nao cria matriculas.
ALTER TABLE alunos ADD COLUMN IF NOT EXISTS
turma_id INTEGER NULL REFERENCES turmas(id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS salas (
    id   SERIAL PRIMARY KEY,
    nome VARCHAR(60) NOT NULL UNIQUE
);

-- Nome repetido sem diferenciar maiusculas.
CREATE UNIQUE INDEX IF NOT EXISTS turmas_nome_minusculo ON turmas (lower(nome));
CREATE UNIQUE INDEX IF NOT EXISTS salas_nome_minusculo ON salas (lower(nome));

ALTER TABLE disciplinas ADD COLUMN IF NOT EXISTS
turma_id INTEGER NULL REFERENCES turmas(id) ON DELETE SET NULL;
ALTER TABLE disciplinas ADD COLUMN IF NOT EXISTS
sala_id INTEGER NULL REFERENCES salas(id) ON DELETE SET NULL;
ALTER TABLE grade ADD COLUMN IF NOT EXISTS
sala_id INTEGER NULL REFERENCES salas(id) ON DELETE SET NULL;

-- Mesmo nome so se repete em turmas diferentes; turma nula conta como um valor so.
CREATE UNIQUE INDEX IF NOT EXISTS disciplinas_semestre_turma_nome
ON disciplinas (semestre_id, COALESCE(turma_id, 0), nome);

CREATE TABLE IF NOT EXISTS professor_ocupacoes (
    id SERIAL PRIMARY KEY,
    professor_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    dia_semana SMALLINT NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
    hora_inicio TIME NOT NULL,
    hora_fim TIME NOT NULL CHECK (hora_fim > hora_inicio),
    motivo VARCHAR(100) NOT NULL DEFAULT ''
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

CREATE TABLE IF NOT EXISTS aulas (
    id            SERIAL PRIMARY KEY,
    disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
    data          DATE NOT NULL,
    hora_inicio   TIME NULL,
    hora_fim      TIME NULL,
    status        VARCHAR(10) NOT NULL DEFAULT 'agendada' CHECK (status IN ('agendada', 'cancelada')),
    origem        VARCHAR(5) NOT NULL DEFAULT 'extra' CHECK (origem IN ('grade', 'extra')),
    UNIQUE (disciplina_id, data)
);

ALTER TABLE aulas ADD COLUMN IF NOT EXISTS remarcada_de DATE NULL;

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
    data     DATE NOT NULL,
    disciplina_id INTEGER NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
    autor_id INTEGER NULL REFERENCES usuarios(id) ON DELETE SET NULL
);

-- Calendario da escola: provas, entregas, feriados, bimestres...
CREATE TABLE IF NOT EXISTS eventos (
    id            SERIAL PRIMARY KEY,
    tipo          VARCHAR(20) NOT NULL CHECK (tipo IN
                  ('prova','entrega','evento','gincana','reuniao','conselho','feriado','bimestre')),
    titulo        VARCHAR(120) NOT NULL,
    data          DATE NOT NULL,
    fim           DATE NULL,                 -- NULL = um dia so
    hora_inicio   TIME NULL,
    hora_fim      TIME NULL,                 -- os dois horarios juntos ou nenhum
    todas_turmas  BOOLEAN NOT NULL DEFAULT TRUE,
    disciplina_id INTEGER NULL REFERENCES disciplinas(id) ON DELETE SET NULL,
    descricao     VARCHAR(500) NOT NULL DEFAULT ''
);

-- Quando todas_turmas e falso, as turmas do evento ficam aqui.
CREATE TABLE IF NOT EXISTS eventos_turmas (
    evento_id INTEGER NOT NULL REFERENCES eventos(id) ON DELETE CASCADE,
    turma_id  INTEGER NOT NULL REFERENCES turmas(id)  ON DELETE CASCADE,
    PRIMARY KEY (evento_id, turma_id)
);

-- Pedidos de aula extra: o professor pede, a escola aprova, recusa ou sugere outro horario.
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
    aula_id         INTEGER NULL REFERENCES aulas(id) ON DELETE SET NULL,   -- aula extra criada na aprovacao
    criado_em       TIMESTAMP NOT NULL DEFAULT now()
);
