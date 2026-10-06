from datetime import date, time, timedelta

import pytest
from psycopg2.errors import CheckViolation, ForeignKeyViolation, UniqueViolation

import db
import seed


def test_criar_tabelas_duas_vezes_preserva_semestre(semestre):
    db.criar_tabelas()
    db.criar_tabelas()
    assert db.semestre_ativo() == semestre
    assert db.consultar("SELECT * FROM semestres") == [semestre]
    nomes = {linha["tablename"] for linha in db.consultar(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    )}
    assert {"semestres", "grade"} <= nomes


def test_semestre_ativo_devolve_criado_e_none_quando_encerrado(semestre):
    assert db.semestre_ativo() == semestre
    assert semestre["nome"] == "Teste"
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    assert db.semestre_ativo() is None
    hoje = date.today()
    criado = db.inserir_semestre("Novo", hoje, hoje + timedelta(days=120))
    assert db.semestre_ativo() == criado
    assert criado["nome"] == "Novo"
    assert criado["inicio"] == hoje
    assert criado["fim"] == hoje + timedelta(days=120)
    assert criado["encerrado_em"] is None


def test_semestre_unico_ativo_permite_outro_depois_de_encerrar(semestre):
    hoje = date.today()
    assert db.semestre_ativo() == semestre
    with pytest.raises(UniqueViolation):
        db.inserir_semestre("Novo", hoje, hoje + timedelta(days=120))
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    criado = db.inserir_semestre("Novo", hoje, hoje + timedelta(days=120))
    assert db.semestre_ativo() == criado
    assert len(db.consultar("SELECT * FROM semestres")) == 2


@pytest.mark.parametrize("dias", [0, -1])
def test_semestre_exige_fim_depois_do_inicio(semestre, dias):
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    hoje = date.today()
    with pytest.raises(CheckViolation):
        db.inserir_semestre("Novo", hoje, hoje + timedelta(days=dias))
    criado = db.inserir_semestre("Novo", hoje, hoje + timedelta(days=1))
    assert db.semestre_ativo() == criado
    assert criado["fim"] == hoje + timedelta(days=1)


def test_disciplina_nome_unico_por_semestre(semestre):
    inserir = "INSERT INTO disciplinas (nome, carga_horaria, semestre_id) VALUES (%s, %s, %s) RETURNING *"
    primeira = db.executar_retornando(inserir, ("Python", 40, semestre["id"]))
    assert primeira["semestre_id"] == semestre["id"]
    with pytest.raises(UniqueViolation):
        db.executar_retornando(inserir, ("Python", 40, semestre["id"]))
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    hoje = date.today()
    novo = db.inserir_semestre("Novo", hoje, hoje + timedelta(days=120))
    segunda = db.executar_retornando(inserir, ("Python", 40, novo["id"]))
    assert segunda["nome"] == primeira["nome"]
    assert segunda["semestre_id"] == novo["id"]
    assert len(db.consultar("SELECT * FROM disciplinas")) == 2


def test_disciplina_referencia_semestre_existente(semestre):
    inserir = "INSERT INTO disciplinas (nome, carga_horaria, semestre_id) VALUES (%s, %s, %s) RETURNING *"
    with pytest.raises(ForeignKeyViolation):
        db.executar_retornando(inserir, ("Python", 40, 999))
    disciplina = db.executar_retornando(inserir, ("Python", 40, semestre["id"]))
    assert disciplina["semestre_id"] == semestre["id"]


def test_migracao_de_esquema_antigo_preserva_dados():
    db.executar("""
        DROP TABLE grade;
        ALTER TABLE disciplinas DROP COLUMN semestre_id;
        ALTER TABLE disciplinas ADD CONSTRAINT nome_antigo_unico UNIQUE (nome);
        ALTER TABLE aulas DROP COLUMN hora_inicio, DROP COLUMN hora_fim,
            DROP COLUMN status, DROP COLUMN origem;
        ALTER TABLE usuarios DROP COLUMN senha_provisoria;
        DROP TABLE semestres;
    """)
    disciplina = db.inserir_disciplina("Python", 40)
    outra = db.inserir_disciplina("Redes", 30)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    usuario = db.inserir_usuario("ana@escola.com", "hash", "aluno", aluno["id"])
    db.matricular(aluno["id"], disciplina["id"])
    avaliacao = db.inserir_avaliacao(disciplina["id"], "P1", 100)
    db.lancar_nota(avaliacao["id"], aluno["id"], 8)
    hoje = date.today()
    db.registrar_chamada(disciplina["id"], hoje, [{"aluno_id": aluno["id"], "presente": True}])
    aula = db.listar_aulas(disciplina["id"])[0]

    db.criar_tabelas()
    db.criar_tabelas()

    ativo = db.semestre_ativo()
    assert ativo["nome"] == "Semestre atual"
    assert ativo["inicio"] == hoje - timedelta(days=30)
    assert ativo["fim"] == hoje + timedelta(days=120)
    assert db.consultar("SELECT * FROM semestres") == [ativo]
    assert db.buscar_disciplina(disciplina["id"]) == {**disciplina, "semestre_id": ativo["id"]}
    assert db.buscar_disciplina(outra["id"]) == {**outra, "semestre_id": ativo["id"]}
    assert db.buscar_usuario(usuario["id"]) == {**usuario, "senha_provisoria": False}
    assert db.listar_aulas(disciplina["id"]) == [{
        **aula, "hora_inicio": None, "hora_fim": None, "status": "agendada", "origem": "extra",
    }]
    assert db.presencas_do_dia(disciplina["id"], hoje) == [{"aluno_id": aluno["id"], "presente": True}]
    assert db.aluno_matriculado(aluno["id"], disciplina["id"])
    assert db.buscar_avaliacao(avaliacao["id"]) == avaliacao
    assert db.consultar("SELECT valor FROM notas", um=True)["valor"] == 8
    assert db.buscar_aluno(aluno["id"])["media"] == 8
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (ativo["id"],))
    novo = db.inserir_semestre("Novo", hoje, hoje + timedelta(days=120))
    repetida = db.executar_retornando(
        "INSERT INTO disciplinas (nome, carga_horaria, semestre_id) VALUES (%s, %s, %s) RETURNING *",
        ("Python", 40, novo["id"]),
    )
    assert repetida["semestre_id"] == novo["id"]


def test_migracao_reutiliza_semestre_ativo(semestre):
    disciplina = db.inserir_disciplina("Python", 40)
    assert disciplina["semestre_id"] is None
    db.criar_tabelas()
    db.criar_tabelas()
    assert db.buscar_disciplina(disciplina["id"]) == {**disciplina, "semestre_id": semestre["id"]}
    assert db.consultar("SELECT * FROM semestres") == [semestre]


@pytest.mark.parametrize("dia, inicio, fim", [
    (0, "08:00", "09:00"),
    (8, "08:00", "09:00"),
    (1, "08:00", "08:00"),
    (1, "08:00", "07:00"),
])
def test_grade_valida_dia_e_horario(dia, inicio, fim):
    disciplina = db.inserir_disciplina("Python", 40)
    inserir = "INSERT INTO grade (disciplina_id, dia_semana, hora_inicio, hora_fim) VALUES (%s, %s, %s, %s) RETURNING *"
    with pytest.raises(CheckViolation):
        db.executar_retornando(inserir, (disciplina["id"], dia, inicio, fim))
    grade = db.executar_retornando(inserir, (disciplina["id"], 1, "08:00", "09:00"))
    assert grade["dia_semana"] == 1
    assert grade["hora_inicio"] == time(8)
    assert grade["hora_fim"] == time(9)
    domingo = db.executar_retornando(inserir, (disciplina["id"], 7, "08:00", "09:00"))
    assert domingo["dia_semana"] == 7


def test_grade_unica_e_exclusao_em_cascata():
    disciplina = db.inserir_disciplina("Python", 40)
    inserir = "INSERT INTO grade (disciplina_id, dia_semana, hora_inicio, hora_fim) VALUES (%s, %s, %s, %s) RETURNING *"
    grade = db.executar_retornando(inserir, (disciplina["id"], 1, "08:00", "09:00"))
    assert db.consultar("SELECT * FROM grade") == [grade]
    with pytest.raises(UniqueViolation):
        db.executar_retornando(inserir, (disciplina["id"], 1, "08:00", "09:00"))
    outra = db.executar_retornando(inserir, (disciplina["id"], 1, "09:00", "10:00"))
    assert db.consultar("SELECT * FROM grade ORDER BY id") == [grade, outra]
    assert db.excluir_disciplina(disciplina["id"])
    assert db.consultar("SELECT * FROM grade") == []


def test_colunas_novas_tem_defaults_e_aceitam_horarios():
    usuario = db.inserir_usuario("prof@escola.com", "hash", "professor", None)
    assert usuario["senha_provisoria"] is False
    disciplina = db.inserir_disciplina("Python", 40)
    aula = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) RETURNING *",
        (disciplina["id"], date.today()),
    )
    assert aula["status"] == "agendada"
    assert aula["origem"] == "extra"
    assert aula["hora_inicio"] is None
    assert aula["hora_fim"] is None
    alterada = db.executar_retornando(
        "UPDATE aulas SET hora_inicio = %s, hora_fim = %s WHERE id = %s RETURNING *",
        ("08:00", "09:00", aula["id"]),
    )
    assert alterada["hora_inicio"] == time(8)
    assert alterada["hora_fim"] == time(9)


@pytest.mark.parametrize("status, origem", [("invalido", "extra"), ("agendada", "outra")])
def test_aulas_restringem_status_e_origem(status, origem):
    disciplina = db.inserir_disciplina("Python", 40)
    inserir = "INSERT INTO aulas (disciplina_id, data, status, origem) VALUES (%s, %s, %s, %s) RETURNING *"
    with pytest.raises(CheckViolation):
        db.executar_retornando(inserir, (disciplina["id"], date.today(), status, origem))
    aula = db.executar_retornando(inserir, (disciplina["id"], date.today(), "agendada", "extra"))
    assert aula["status"] == "agendada"
    assert aula["origem"] == "extra"
    alterada = db.executar_retornando(
        "UPDATE aulas SET status = %s, origem = %s WHERE id = %s RETURNING *",
        ("cancelada", "grade", aula["id"]),
    )
    assert alterada["status"] == "cancelada"
    assert alterada["origem"] == "grade"


def test_seed_cria_semestre_ativo_antes_das_disciplinas():
    seed.popular()
    hoje = date.today()
    ativo = db.semestre_ativo()
    assert ativo["nome"] == "Semestre atual"
    assert ativo["inicio"] == hoje - timedelta(days=30)
    assert ativo["fim"] == hoje + timedelta(days=120)
    assert db.consultar("SELECT * FROM semestres") == [ativo]
    assert db.contar_disciplinas() == 4
