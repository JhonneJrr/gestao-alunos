from datetime import date, time, timedelta

import pytest
from psycopg2.extensions import TRANSACTION_STATUS_IDLE, TRANSACTION_STATUS_INTRANS
from psycopg2.errors import CheckViolation, ForeignKeyViolation, UniqueViolation

import db
import seed


def dia_util(data):
    # A grade só aceita segunda a sexta: avança até o próximo dia útil.
    while data.isoweekday() > 5:
        data += timedelta(days=1)
    return data


def test_pool_reutiliza_conexao_fisica_apos_consultas():
    respostas = []
    for valor in (1, 2):
        conexao = db.conectar()
        try:
            with conexao.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid() AS pid, %s AS valor", (valor,))
                respostas.append(cursor.fetchone())
        finally:
            conexao.close()
    primeira, segunda = respostas
    assert primeira["valor"] == 1 and segunda["valor"] == 2
    assert primeira["pid"] == segunda["pid"]


@pytest.mark.parametrize("operacao", ["disciplina", "matricula"])
def test_pool_devolve_conexao_apos_erro_de_escrita(operacao):
    disciplina = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], disciplina["id"])
    assert db.aluno_matriculado(aluno["id"], disciplina["id"])
    anterior = db.consultar("SELECT pg_backend_pid() AS pid", um=True)
    if operacao == "disciplina":
        with pytest.raises(UniqueViolation):
            db.inserir_disciplina("Python", 40)
    else:
        with pytest.raises(ForeignKeyViolation):
            db.matricular(999, disciplina["id"])
    seguinte = db.consultar("SELECT pg_backend_pid() AS pid", um=True)
    assert seguinte == anterior
    assert db.buscar_disciplina(disciplina["id"])["nome"] == "Python"
    assert db.aluno_matriculado(aluno["id"], disciplina["id"])


@pytest.mark.parametrize("morta", ["fechada", "servidor"])
def test_pool_substitui_conexao_morta(morta):
    conexao = db.conectar()
    controle = db.conectar() if morta == "servidor" else None
    try:
        with conexao.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid() AS pid, 1 AS valor")
            anterior = cursor.fetchone()
            fisica = cursor.connection
        assert anterior["valor"] == 1
    finally:
        conexao.close()
    if morta == "fechada":
        fisica.close()
    else:
        try:
            with controle.cursor() as cursor:
                cursor.execute("SELECT pg_terminate_backend(%s) AS terminou", (anterior["pid"],))
                assert cursor.fetchone()["terminou"] is True
        finally:
            controle.close()
    nova = db.consultar("SELECT pg_backend_pid() AS pid, 2 AS valor", um=True)
    assert nova["valor"] == 2
    assert nova["pid"] != anterior["pid"]


def test_pool_close_desfaz_transacao_e_nao_trava_truncate():
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    conexao = db.conectar()
    controle = db.conectar()
    try:
        with conexao.cursor() as cursor:
            fisica = cursor.connection
            cursor.execute("SELECT * FROM alunos")
            assert cursor.fetchall() == [{k: v for k, v in aluno.items() if k != "turma_nome"}]
        assert fisica.info.transaction_status == TRANSACTION_STATUS_INTRANS
        conexao.close()
        assert not fisica.closed
        assert fisica.info.transaction_status == TRANSACTION_STATUS_IDLE
        with controle.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '1s'")
            cursor.execute("TRUNCATE alunos CASCADE")
            cursor.execute("SELECT COUNT(*) AS n FROM alunos")
            assert cursor.fetchone()["n"] == 0
        controle.rollback()
    finally:
        conexao.close()
        controle.close()
    assert db.buscar_aluno(aluno["id"]) == aluno


def test_pool_contexto_commit_rollback_e_autocommit():
    conexao = db.conectar()
    try:
        with conexao as contexto:
            assert contexto is conexao
            with contexto.cursor() as cursor:
                cursor.execute("INSERT INTO alunos (nome, matricula) VALUES ('Ana', '1')")
        assert db.consultar("SELECT nome FROM alunos", um=True) == {"nome": "Ana"}
        with pytest.raises(ValueError, match="desfazer"):
            with conexao:
                with conexao.cursor() as cursor:
                    cursor.execute("UPDATE alunos SET nome = 'Mudou'")
                raise ValueError("desfazer")
        assert db.consultar("SELECT nome FROM alunos", um=True) == {"nome": "Ana"}
        conexao.autocommit = True
        with conexao.cursor() as cursor:
            cursor.execute("UPDATE alunos SET nome = 'Bia'")
            assert cursor.connection.autocommit is True
        assert db.consultar("SELECT nome FROM alunos", um=True) == {"nome": "Bia"}
    finally:
        conexao.close()
    reutilizada = db.conectar()
    try:
        assert reutilizada.autocommit is False
    finally:
        reutilizada.close()


def test_criar_tabelas_duas_vezes_preserva_semestre(semestre):
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = date.today()
    original = db.inserir_aula(disciplina["id"], hoje)
    remarcada = db.inserir_aula(disciplina["id"], hoje + timedelta(days=2), "09:00", "10:00")
    db.executar("UPDATE aulas SET remarcada_de = %s WHERE id = %s", (hoje + timedelta(days=1), remarcada["id"]))
    antes = db.buscar_aula(remarcada["id"])
    antes_original = db.buscar_aula(original["id"])
    assert antes["remarcada_de"] == hoje + timedelta(days=1)
    assert antes["hora_inicio"] == time(9) and antes["hora_fim"] == time(10)
    db.criar_tabelas()
    db.criar_tabelas()
    assert db.buscar_aula(original["id"]) == antes_original
    assert db.buscar_aula(remarcada["id"]) == antes
    assert db.semestre_ativo() == semestre
    assert db.consultar("SELECT * FROM semestres") == [semestre]
    nomes = {linha["tablename"] for linha in db.consultar(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    )}
    assert {"semestres", "grade"} <= nomes
    assert db.consultar("""
        SELECT data_type, is_nullable FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'aulas' AND column_name = 'remarcada_de'
    """, um=True) == {"data_type": "date", "is_nullable": "YES"}


def test_remarcada_de_preserva_primeira_data_e_agenda(cliente, prof):
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = dia_util(date.today())
    criada = cliente.post(
        f"/disciplinas/{disciplina['id']}/aulas", json={"data": hoje.isoformat()}, headers=prof,
    )
    assert criada.status_code == 201
    aula = criada.json()
    assert aula["remarcada_de"] is None
    caminho = f"/aulas/{aula['id']}"
    igual = cliente.patch(caminho, json={"data": hoje.isoformat()}, headers=prof)
    assert igual.status_code == 200 and igual.json()["remarcada_de"] is None
    for dias in (1, 2):
        nova_data = dia_util(hoje + timedelta(days=dias)).isoformat()
        resposta = cliente.patch(caminho, json={"data": nova_data}, headers=prof)
        assert resposta.status_code == 200
        assert resposta.json()["data"] == nova_data
        assert resposta.json()["remarcada_de"] == hoje.isoformat()
        assert db.buscar_aula(aula["id"])["remarcada_de"] == hoje
        agenda = cliente.get("/agenda", params={"data": nova_data}, headers=prof)
        assert agenda.status_code == 200
        assert agenda.json()[0]["aula_id"] == aula["id"]
        assert agenda.json()[0]["remarcada_de"] == hoje.isoformat()
    cancelada = cliente.patch(caminho, json={"status": "cancelada"}, headers=prof)
    assert cancelada.status_code == 200
    assert cancelada.json()["status"] == "cancelada"
    assert cancelada.json()["remarcada_de"] == hoje.isoformat()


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
        ALTER TABLE aulas DROP COLUMN IF EXISTS remarcada_de;
        ALTER TABLE usuarios DROP COLUMN senha_provisoria;
        DROP TABLE semestres;
    """)
    inserir = "INSERT INTO disciplinas (nome, carga_horaria) VALUES (%s, %s) RETURNING *"
    disciplina = db.executar_retornando(inserir, ("Python", 40))
    outra = db.executar_retornando(inserir, ("Redes", 30))
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    usuario = db.executar_retornando(
        "INSERT INTO usuarios (email, senha_hash, perfil, aluno_id) VALUES (%s, %s, %s, %s) RETURNING *",
        ("ana@escola.com", "hash", "aluno", aluno["id"]),
    )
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
    assert db.buscar_disciplina(disciplina["id"]) == {**disciplina, "semestre_id": ativo["id"], "professor_nome": None}
    assert db.buscar_disciplina(outra["id"]) == {**outra, "semestre_id": ativo["id"], "professor_nome": None}
    assert db.buscar_usuario(usuario["id"]) == {**usuario, "senha_provisoria": False}
    assert db.listar_aulas(disciplina["id"]) == [{
        **aula, "hora_inicio": None, "hora_fim": None, "status": "agendada", "origem": "extra", "remarcada_de": None,
    }]
    assert db.presencas_do_dia(disciplina["id"], hoje) == [{"aluno_id": aluno["id"], "presente": True}]
    assert db.aluno_matriculado(aluno["id"], disciplina["id"])
    assert db.buscar_avaliacao(avaliacao["id"]) == {
        **avaliacao, "periodo_id": None, "tipo": "extra", "item_id": None, "publicada": False, "prazo": None,
    }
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
    disciplina = db.executar_retornando(
        "INSERT INTO disciplinas (nome, carga_horaria) VALUES (%s, %s) RETURNING *",
        ("Python", 40),
    )
    assert disciplina["semestre_id"] is None
    db.criar_tabelas()
    db.criar_tabelas()
    assert db.buscar_disciplina(disciplina["id"]) == {**disciplina, "semestre_id": semestre["id"], "professor_nome": None}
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
    assert ativo["nome"] == "2026.2"
    assert ativo["inicio"] == hoje - timedelta(days=63)
    assert ativo["fim"] == hoje + timedelta(days=70)
    assert db.consultar("SELECT * FROM semestres") == [ativo]
    assert db.contar_disciplinas() == 4


def test_criar_semestre_pela_api(cliente, prof):
    db.executar("DELETE FROM semestres")
    lista = cliente.get("/semestres", headers=prof)
    assert lista.status_code == 200
    assert lista.json() == []
    hoje = date.today()
    dados = {"nome": "Novo", "inicio": hoje.isoformat(), "fim": (hoje + timedelta(days=120)).isoformat()}
    resposta = cliente.post("/semestres", json=dados, headers=prof)
    assert resposta.status_code == 201
    criado = resposta.json()
    assert criado == {**dados, "id": criado["id"], "encerrado_em": None}
    ativo = db.semestre_ativo()
    assert ativo["id"] == criado["id"]
    assert ativo["nome"] == "Novo"
    assert ativo["inicio"] == hoje
    assert ativo["fim"] == hoje + timedelta(days=120)


def test_segundo_semestre_ativo_da_409_e_lista_mais_recente_primeiro(cliente, prof, semestre):
    hoje = date.today()
    dados = {"nome": "Novo", "inicio": hoje.isoformat(), "fim": (hoje + timedelta(days=120)).isoformat()}
    resposta = cliente.post("/semestres", json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Já existe um semestre ativo"}
    assert db.semestre_ativo() == semestre
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    resposta = cliente.post("/semestres", json=dados, headers=prof)
    assert resposta.status_code == 201
    criado = resposta.json()
    assert criado["nome"] == "Novo"
    assert criado["encerrado_em"] is None
    lista = cliente.get("/semestres", headers=prof)
    assert lista.status_code == 200
    itens = lista.json()
    assert [item["id"] for item in itens] == [criado["id"], semestre["id"]]
    assert itens[0] == criado
    assert itens[1]["nome"] == semestre["nome"]
    assert itens[1]["encerrado_em"] is not None


@pytest.mark.parametrize("dias", [0, -1])
def test_criar_semestre_rejeita_fim_igual_ou_anterior(cliente, prof, semestre, dias):
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    hoje = date.today()
    dados = {"nome": "Novo", "inicio": hoje.isoformat(), "fim": (hoje + timedelta(days=dias)).isoformat()}
    resposta = cliente.post("/semestres", json=dados, headers=prof)
    assert resposta.status_code == 422
    assert resposta.json()["detail"][0]["type"] == "value_error"
    assert db.semestre_ativo() is None
    dados["fim"] = (hoje + timedelta(days=1)).isoformat()
    resposta = cliente.post("/semestres", json=dados, headers=prof)
    assert resposta.status_code == 201
    assert resposta.json()["inicio"] == dados["inicio"]
    assert resposta.json()["fim"] == dados["fim"]


def test_semestre_atual_404_sem_ativo_e_200_com_ativo(cliente, prof, semestre):
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    resposta = cliente.get("/semestres/atual", headers=prof)
    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Semestre ativo não encontrado"}
    hoje = date.today()
    dados = {"nome": "Novo", "inicio": hoje.isoformat(), "fim": (hoje + timedelta(days=120)).isoformat()}
    criado = cliente.post("/semestres", json=dados, headers=prof)
    assert criado.status_code == 201
    resposta = cliente.get("/semestres/atual", headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == criado.json()


@pytest.mark.parametrize("metodo, caminho, codigo_aluno", [
    ("POST", "/semestres", 403),
    ("GET", "/semestres", 403),
    ("GET", "/semestres/atual", 200),
])
def test_aluno_nao_acessa_semestres(cliente, prof, criar_aluno_logado, semestre, metodo, caminho, codigo_aluno):
    _, aluno_headers = criar_aluno_logado()
    hoje = date.today()
    argumentos = {}
    if metodo == "POST":
        db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
        argumentos["json"] = {
            "nome": "Novo", "inicio": hoje.isoformat(), "fim": (hoje + timedelta(days=120)).isoformat(),
        }
    resposta = cliente.request(metodo, caminho, headers=aluno_headers, **argumentos)
    assert resposta.status_code == codigo_aluno
    if codigo_aluno == 403:
        assert resposta.json() == {"detail": "Sem permissão"}
    else:
        assert resposta.json()["id"] == semestre["id"]
    resposta = cliente.request(metodo, caminho, headers=prof, **argumentos)
    assert resposta.status_code == (201 if metodo == "POST" else 200)
    if caminho == "/semestres" and metodo == "GET":
        assert resposta.json()[0]["id"] == semestre["id"]
    else:
        assert resposta.json()["nome"] == ("Novo" if metodo == "POST" else semestre["nome"])


def test_inserir_disciplina_exige_e_grava_semestre_ativo(semestre):
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    with pytest.raises(ValueError, match="^Crie um semestre antes$"):
        db.inserir_disciplina("Python", 40)
    assert db.consultar("SELECT * FROM disciplinas") == []
    hoje = date.today()
    novo = db.inserir_semestre("Novo", hoje, hoje + timedelta(days=120))
    disciplina = db.inserir_disciplina("Python", 40)
    assert disciplina["nome"] == "Python"
    assert disciplina["carga_horaria"] == 40
    assert disciplina["semestre_id"] == novo["id"]
    assert db.buscar_disciplina(disciplina["id"])["semestre_id"] == novo["id"]


def test_criar_disciplina_sem_semestre_da_409_e_com_semestre_grava_vinculo(cliente, prof, semestre):
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    dados = {"nome": "Python", "carga_horaria": 40}
    resposta = cliente.post("/disciplinas", json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Crie um semestre antes"}
    assert db.consultar("SELECT * FROM disciplinas") == []
    hoje = date.today()
    novo = cliente.post("/semestres", headers=prof, json={
        "nome": "Novo", "inicio": hoje.isoformat(), "fim": (hoje + timedelta(days=120)).isoformat(),
    })
    assert novo.status_code == 201
    resposta = cliente.post("/disciplinas", json=dados, headers=prof)
    assert resposta.status_code == 201
    assert resposta.json()["nome"] == "Python"
    assert resposta.json()["carga_horaria"] == 40
    assert db.buscar_disciplina(resposta.json()["id"])["semestre_id"] == novo.json()["id"]


def test_grade_segunda_e_quarta_gera_datas_e_horarios_do_semestre(cliente, prof, semestre):
    hoje = date.today()
    fim = hoje + timedelta(days=20)
    db.executar("UPDATE semestres SET inicio = %s, fim = %s WHERE id = %s", (
        hoje - timedelta(days=14), fim, semestre["id"],
    ))
    disciplina = db.inserir_disciplina("Python", 40)
    caminho = f"/disciplinas/{disciplina['id']}/grade"
    segunda = {"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:00", "sala_id": None}
    quarta = {"dia_semana": 3, "hora_inicio": "10:00", "hora_fim": "11:00", "sala_id": None}
    dados = {"itens": [quarta, segunda]}
    datas = [hoje + timedelta(days=dias) for dias in range(21)
             if (hoje + timedelta(days=dias)).isoweekday() in (1, 3)]

    resposta = cliente.put(caminho, json=dados, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == {"itens": [segunda, quarta], "aulas_geradas": len(datas)}
    grade = cliente.get(caminho, headers=prof)
    assert grade.status_code == 200
    assert grade.json() == [segunda, quarta]
    aulas = db.listar_aulas(disciplina["id"])
    assert [aula["data"] for aula in aulas] == datas
    for aula in aulas:
        assert aula["origem"] == "grade"
        assert aula["status"] == "agendada"
        assert aula["hora_inicio"] == (time(8) if aula["data"].isoweekday() == 1 else time(10))
        assert aula["hora_fim"] == (time(9) if aula["data"].isoweekday() == 1 else time(11))

    repetida = cliente.put(caminho, json=dados, headers=prof)
    assert repetida.status_code == 200
    assert repetida.json() == resposta.json()
    assert [aula["data"] for aula in db.listar_aulas(disciplina["id"])] == datas


def test_grade_respeita_inicio_futuro_e_inclui_fim_do_semestre(cliente, prof, semestre):
    hoje = date.today()
    inicio = dia_util(hoje + timedelta(days=7))
    fim = inicio + timedelta(days=7)
    db.executar("UPDATE semestres SET inicio = %s, fim = %s WHERE id = %s", (inicio, fim, semestre["id"]))
    disciplina = db.inserir_disciplina("Python", 40)
    item = {"dia_semana": inicio.isoweekday(), "hora_inicio": "08:00", "hora_fim": "09:00", "sala_id": None}
    resposta = cliente.put(f"/disciplinas/{disciplina['id']}/grade", json={"itens": [item]}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == {"itens": [item], "aulas_geradas": 2}
    assert [aula["data"] for aula in db.listar_aulas(disciplina["id"])] == [inicio, fim]


def test_remover_dia_preserva_aulas_passadas_com_presenca_e_extras(cliente, prof, semestre):
    hoje = date.today()
    db.executar("UPDATE semestres SET inicio = %s, fim = %s WHERE id = %s", (
        hoje - timedelta(days=14), hoje + timedelta(days=20), semestre["id"],
    ))
    disciplina = db.inserir_disciplina("Python", 40)
    outra = db.inserir_disciplina("Redes", 30)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], disciplina["id"])
    caminho = f"/disciplinas/{disciplina['id']}/grade"
    segunda = {"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:00", "sala_id": None}
    quarta = {"dia_semana": 3, "hora_inicio": "10:00", "hora_fim": "11:00", "sala_id": None}
    extra_data = hoje + timedelta(days=(7 - hoje.isoweekday()) % 7)
    extra = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data, hora_inicio, hora_fim) VALUES (%s, %s, %s, %s) RETURNING *",
        (disciplina["id"], extra_data, "14:00", "15:00"),
    )
    outra_aula = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data, origem) VALUES (%s, %s, 'grade') RETURNING *",
        (outra["id"], hoje),
    )
    passada = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data, origem) VALUES (%s, %s, 'grade') RETURNING *",
        (disciplina["id"], hoje - timedelta(days=1)),
    )
    resposta = cliente.put(caminho, json={"itens": [segunda, quarta]}, headers=prof)
    assert resposta.status_code == 200
    quartas = [aula for aula in db.listar_aulas(disciplina["id"])
               if aula["data"] >= hoje and aula["data"].isoweekday() == 3]
    assert len(quartas) >= 2
    protegida, removida = quartas[:2]
    chamada = cliente.put(f"/disciplinas/{disciplina['id']}/chamada", headers=prof, json={
        "data": protegida["data"].isoformat(), "presencas": [{"aluno_id": aluno["id"], "presente": False}],
    })
    assert chamada.status_code == 204

    resposta = cliente.put(caminho, json={"itens": [segunda]}, headers=prof)
    segundas = [hoje + timedelta(days=dias) for dias in range(21)
                if (hoje + timedelta(days=dias)).isoweekday() == 1]
    assert resposta.status_code == 200
    assert resposta.json() == {"itens": [segunda], "aulas_geradas": len(segundas)}
    grade = cliente.get(caminho, headers=prof)
    assert grade.status_code == 200
    assert grade.json() == [segunda]
    aulas = db.listar_aulas(disciplina["id"])
    assert [aula["data"] for aula in aulas] == sorted([passada["data"], protegida["data"], extra_data] + segundas)
    assert removida["data"] not in [aula["data"] for aula in aulas]
    assert protegida in aulas
    assert passada in aulas
    assert extra in aulas
    assert db.listar_aulas(outra["id"]) == [outra_aula]
    assert db.presencas_do_dia(disciplina["id"], protegida["data"]) == [{"aluno_id": aluno["id"], "presente": False}]

    limpa = cliente.put(caminho, json={"itens": []}, headers=prof)
    assert limpa.status_code == 200
    assert limpa.json() == {"itens": [], "aulas_geradas": 0}
    grade = cliente.get(caminho, headers=prof)
    assert grade.status_code == 200
    assert grade.json() == []
    assert db.listar_aulas(disciplina["id"]) == sorted([passada, protegida, extra], key=lambda aula: aula["data"])


def test_grade_ignora_data_com_aula_extra_e_gera_uma_aula_por_dia(cliente, prof, semestre):
    hoje = dia_util(date.today())
    db.executar("UPDATE semestres SET inicio = %s, fim = %s WHERE id = %s", (
        hoje, hoje + timedelta(days=7), semestre["id"],
    ))
    disciplina = db.inserir_disciplina("Python", 40)
    extra = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data, hora_inicio, hora_fim) VALUES (%s, %s, %s, %s) RETURNING *",
        (disciplina["id"], hoje, "14:00", "15:00"),
    )
    itens = [
        {"dia_semana": hoje.isoweekday(), "hora_inicio": "08:00", "hora_fim": "09:00", "sala_id": None},
    ]
    resposta = cliente.put(f"/disciplinas/{disciplina['id']}/grade", json={"itens": itens}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == {"itens": itens, "aulas_geradas": 1}
    aulas = db.listar_aulas(disciplina["id"])
    assert aulas[0] == extra
    assert len(aulas) == 2
    assert aulas[1]["data"] == hoje + timedelta(days=7)
    assert aulas[1]["origem"] == "grade"
    assert aulas[1]["hora_inicio"] == time(8)
    assert aulas[1]["hora_fim"] == time(9)


@pytest.mark.parametrize("dia, inicio, fim", [
    (0, "08:00", "09:00"),
    (8, "08:00", "09:00"),
    (1, "08:00", "08:00"),
    (1, "08:00", "07:00"),
    (1, "24:00", "25:00"),
    (1, "8:00", "9:00"),
    (1, "08:00:00", "09:00:00"),
])
def test_grade_api_rejeita_dia_e_horario_invalidos(cliente, prof, dia, inicio, fim):
    disciplina = db.inserir_disciplina("Python", 40)
    caminho = f"/disciplinas/{disciplina['id']}/grade"
    valido = {"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:00", "sala_id": None}
    salva = cliente.put(caminho, json={"itens": [valido]}, headers=prof)
    assert salva.status_code == 200
    aulas = db.listar_aulas(disciplina["id"])
    assert len(aulas) > 0
    invalido = {"dia_semana": dia, "hora_inicio": inicio, "hora_fim": fim, "sala_id": None}
    resposta = cliente.put(caminho, json={"itens": [invalido]}, headers=prof)
    assert resposta.status_code == 422
    grade = cliente.get(caminho, headers=prof)
    assert grade.status_code == 200
    assert grade.json() == [valido]
    assert db.listar_aulas(disciplina["id"]) == aulas
    corrigida = cliente.put(caminho, json={"itens": [valido]}, headers=prof)
    assert corrigida.status_code == 200
    assert corrigida.json() == salva.json()


@pytest.mark.parametrize("fim", ["09:00", "10:00"])
def test_grade_api_rejeita_itens_duplicados_pelo_dia_e_inicio(cliente, prof, fim):
    disciplina = db.inserir_disciplina("Python", 40)
    caminho = f"/disciplinas/{disciplina['id']}/grade"
    primeiro = {"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:00", "sala_id": None}
    segundo = {"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": fim, "sala_id": None}
    resposta = cliente.put(caminho, json={"itens": [primeiro, segundo]}, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Uma disciplina só pode ter uma aula por dia na grade."}
    segundo["dia_semana"] = 2
    resposta = cliente.put(caminho, json={"itens": [primeiro, segundo]}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["itens"] == [primeiro, segundo]
    assert resposta.json()["aulas_geradas"] > 0


def test_grade_semestre_encerrado_bloqueia_put_e_mantem_get(cliente, prof, semestre):
    disciplina = db.inserir_disciplina("Python", 40)
    caminho = f"/disciplinas/{disciplina['id']}/grade"
    item = {"dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:00", "sala_id": None}
    inicial = cliente.put(caminho, json={"itens": [item]}, headers=prof)
    assert inicial.status_code == 200
    aulas = db.listar_aulas(disciplina["id"])
    assert len(aulas) > 0
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    hoje = date.today()
    novo = db.inserir_semestre("Novo", hoje, hoje + timedelta(days=30))
    assert db.semestre_ativo() == novo
    resposta = cliente.put(caminho, json={"itens": []}, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Semestre encerrado"}
    grade = cliente.get(caminho, headers=prof)
    assert grade.status_code == 200
    assert grade.json() == [item]
    assert db.listar_aulas(disciplina["id"]) == aulas
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (novo["id"],))
    db.executar("UPDATE semestres SET encerrado_em = NULL WHERE id = %s", (semestre["id"],))
    resposta = cliente.put(caminho, json={"itens": []}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == {"itens": [], "aulas_geradas": 0}
    assert db.listar_aulas(disciplina["id"]) == []


@pytest.mark.parametrize("metodo", ["PUT", "GET"])
def test_grade_disciplina_inexistente_da_404(cliente, prof, metodo):
    disciplina = db.inserir_disciplina("Python", 40)
    argumentos = {"json": {"itens": []}} if metodo == "PUT" else {}
    resposta = cliente.request(metodo, "/disciplinas/999/grade", headers=prof, **argumentos)
    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Disciplina não encontrada"}
    resposta = cliente.request(metodo, f"/disciplinas/{disciplina['id']}/grade", headers=prof, **argumentos)
    assert resposta.status_code == 200
    assert resposta.json() == ({"itens": [], "aulas_geradas": 0} if metodo == "PUT" else [])


def test_grade_aluno_le_mas_so_professor_escreve(cliente, prof, criar_aluno_logado):
    aluno, aluno_headers = criar_aluno_logado()
    disciplina = db.inserir_disciplina("Python", 40)
    db.matricular(aluno["id"], disciplina["id"])
    caminho = f"/disciplinas/{disciplina['id']}/grade"
    item = {"dia_semana": 5, "hora_inicio": "08:00", "hora_fim": "09:00", "sala_id": None}
    dados = {"itens": [item]}
    resposta = cliente.put(caminho, json=dados, headers=aluno_headers)
    assert resposta.status_code == 403
    assert resposta.json() == {"detail": "Sem permissão"}
    resposta = cliente.put(caminho, json=dados, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["itens"] == [item]
    assert resposta.json()["aulas_geradas"] > 0
    grade = cliente.get(caminho, headers=aluno_headers)
    assert grade.status_code == 200
    assert grade.json() == [item]


@pytest.mark.parametrize("metodo", ["PUT", "GET"])
def test_grade_exige_autenticacao(cliente, prof, metodo):
    disciplina = db.inserir_disciplina("Python", 40)
    caminho = f"/disciplinas/{disciplina['id']}/grade"
    argumentos = {"json": {"itens": []}} if metodo == "PUT" else {}
    resposta = cliente.request(metodo, caminho, **argumentos)
    assert resposta.status_code == 401
    assert resposta.json() == {"detail": "Não autenticado"}
    resposta = cliente.request(metodo, caminho, headers=prof, **argumentos)
    assert resposta.status_code == 200
    assert resposta.json() == ({"itens": [], "aulas_geradas": 0} if metodo == "PUT" else [])


def test_agenda_do_dia_ordena_horarios_e_conta_chamada_e_matriculados(cliente, prof):
    hoje = date.today()
    redes = db.inserir_disciplina("Redes", 30)
    python = db.inserir_disciplina("Python", 40)
    algebra = db.inserir_disciplina("Algebra", 40)
    sem_hora = db.inserir_disciplina("Sem horario", 20)
    outra_sem_hora = db.inserir_disciplina("Outra sem horario", 20)
    ana = db.inserir_aluno("Ana", 20, "1", 0)
    bia = db.inserir_aluno("Bia", 21, "2", 0)
    db.matricular(ana["id"], redes["id"])
    db.matricular(bia["id"], redes["id"])
    db.matricular(bia["id"], python["id"])
    inserir = "INSERT INTO aulas (disciplina_id, data, hora_inicio, hora_fim, origem, status) VALUES (%s, %s, %s, %s, %s, %s) RETURNING *"
    tarde = db.executar_retornando(inserir, (redes["id"], hoje, "10:00", "11:00", "grade", "agendada"))
    cedo = db.executar_retornando(inserir, (python["id"], hoje, "08:00", "09:00", "extra", "agendada"))
    empate = db.executar_retornando(inserir, (algebra["id"], hoje, "08:00", "09:00", "grade", "agendada"))
    sem = db.executar_retornando(inserir, (sem_hora["id"], hoje, None, None, "extra", "cancelada"))
    outra = db.executar_retornando(inserir, (outra_sem_hora["id"], hoje, None, None, "extra", "agendada"))
    db.registrar_chamada(redes["id"], hoje, [
        {"aluno_id": ana["id"], "presente": True}, {"aluno_id": bia["id"], "presente": False},
    ])
    db.registrar_chamada(python["id"], hoje, [{"aluno_id": bia["id"], "presente": False}])
    amanha = hoje + timedelta(days=1)
    db.executar_retornando(inserir, (redes["id"], amanha, "07:00", "08:00", "extra", "agendada"))

    resposta = cliente.get("/agenda", params={"data": hoje.isoformat()}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == [
        {"aula_id": empate["id"], "disciplina_id": algebra["id"], "disciplina_nome": "Algebra",
         "data": hoje.isoformat(), "hora_inicio": "08:00", "hora_fim": "09:00", "status": "agendada",
         "origem": "grade", "remarcada_de": None, "chamada_feita": False, "presentes": 0, "total": 0},
        {"aula_id": cedo["id"], "disciplina_id": python["id"], "disciplina_nome": "Python",
         "data": hoje.isoformat(), "hora_inicio": "08:00", "hora_fim": "09:00", "status": "agendada",
         "origem": "extra", "remarcada_de": None, "chamada_feita": True, "presentes": 0, "total": 1},
        {"aula_id": tarde["id"], "disciplina_id": redes["id"], "disciplina_nome": "Redes",
         "data": hoje.isoformat(), "hora_inicio": "10:00", "hora_fim": "11:00", "status": "agendada",
         "origem": "grade", "remarcada_de": None, "chamada_feita": True, "presentes": 1, "total": 2},
        {"aula_id": outra["id"], "disciplina_id": outra_sem_hora["id"], "disciplina_nome": "Outra sem horario",
         "data": hoje.isoformat(), "hora_inicio": None, "hora_fim": None, "status": "agendada",
         "origem": "extra", "remarcada_de": None, "chamada_feita": False, "presentes": 0, "total": 0},
        {"aula_id": sem["id"], "disciplina_id": sem_hora["id"], "disciplina_nome": "Sem horario",
         "data": hoje.isoformat(), "hora_inicio": None, "hora_fim": None, "status": "cancelada",
         "origem": "extra", "remarcada_de": None, "chamada_feita": False, "presentes": 0, "total": 0},
    ]
    outro_dia = cliente.get("/agenda", params={"data": amanha.isoformat()}, headers=prof)
    assert outro_dia.status_code == 200
    assert len(outro_dia.json()) == 1
    assert outro_dia.json()[0]["disciplina_id"] == redes["id"]
    vazio = cliente.get("/agenda", params={"data": (amanha + timedelta(days=1)).isoformat()}, headers=prof)
    assert vazio.status_code == 200
    assert vazio.json() == []


def test_agenda_mes_agrupa_dias_e_filtra_limites_do_mes(cliente, prof):
    inicio = date.today().replace(day=1)
    proximo = (inicio + timedelta(days=32)).replace(day=1)
    fim = proximo - timedelta(days=1)
    python = db.inserir_disciplina("Python", 40)
    redes = db.inserir_disciplina("Redes", 30)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    inserir = "INSERT INTO aulas (disciplina_id, data, hora_inicio, status) VALUES (%s, %s, %s, %s) RETURNING *"
    ultima = db.executar_retornando(inserir, (python["id"], fim, None, "cancelada"))
    tarde = db.executar_retornando(inserir, (redes["id"], inicio, "10:00", "agendada"))
    cedo = db.executar_retornando(inserir, (python["id"], inicio, "08:00", "agendada"))
    anterior = db.executar_retornando(inserir, (python["id"], inicio - timedelta(days=1), None, "agendada"))
    seguinte = db.executar_retornando(inserir, (python["id"], proximo, None, "agendada"))
    db.registrar_chamada(python["id"], inicio, [{"aluno_id": aluno["id"], "presente": False}])
    resposta = cliente.get("/agenda/mes", params={"mes": inicio.strftime("%Y-%m")}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == [
        {"data": inicio.isoformat(), "aulas": [
            {"aula_id": cedo["id"], "disciplina_id": python["id"], "disciplina_nome": "Python",
             "status": "agendada", "chamada_feita": True},
            {"aula_id": tarde["id"], "disciplina_id": redes["id"], "disciplina_nome": "Redes",
             "status": "agendada", "chamada_feita": False},
        ]},
        {"data": fim.isoformat(), "aulas": [
            {"aula_id": ultima["id"], "disciplina_id": python["id"], "disciplina_nome": "Python",
             "status": "cancelada", "chamada_feita": False},
        ]},
    ]
    for dia, aula in [(inicio - timedelta(days=1), anterior), (proximo, seguinte)]:
        outro = cliente.get("/agenda/mes", params={"mes": dia.strftime("%Y-%m")}, headers=prof)
        assert outro.status_code == 200
        assert outro.json() == [{"data": dia.isoformat(), "aulas": [
            {"aula_id": aula["id"], "disciplina_id": python["id"], "disciplina_nome": "Python",
             "status": "agendada", "chamada_feita": False},
        ]}]
    vazio = cliente.get("/agenda/mes", params={"mes": (proximo + timedelta(days=32)).strftime("%Y-%m")}, headers=prof)
    assert vazio.status_code == 200
    assert vazio.json() == []


@pytest.mark.parametrize("mes", ["2026-00", "2026-13", "2026-1", "26-10", "2026-10-01", "texto", "0000-01"])
def test_agenda_mes_invalido_da_422_e_valido_da_200(cliente, prof, mes):
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = date.today()
    aula = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) RETURNING *", (disciplina["id"], hoje),
    )
    resposta = cliente.get("/agenda/mes", params={"mes": mes}, headers=prof)
    assert resposta.status_code == 422
    resposta = cliente.get("/agenda/mes", params={"mes": hoje.strftime("%Y-%m")}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == [{"data": hoje.isoformat(), "aulas": [
        {"aula_id": aula["id"], "disciplina_id": disciplina["id"], "disciplina_nome": "Python",
         "status": "agendada", "chamada_feita": False},
    ]}]


@pytest.mark.parametrize("horarios", [{}, {"hora_inicio": "08:00", "hora_fim": "09:00"}])
def test_criar_aula_extra_dentro_do_semestre(cliente, prof, horarios):
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = dia_util(date.today())
    dados = {"data": hoje.isoformat(), **horarios}
    resposta = cliente.post(f"/disciplinas/{disciplina['id']}/aulas", json=dados, headers=prof)
    assert resposta.status_code == 201
    aula = resposta.json()
    assert aula == {
        "id": aula["id"], "disciplina_id": disciplina["id"], "data": hoje.isoformat(),
        "hora_inicio": horarios.get("hora_inicio"), "hora_fim": horarios.get("hora_fim"),
        "status": "agendada", "origem": "extra", "remarcada_de": None,
    }
    gravada = db.listar_aulas(disciplina["id"])
    assert len(gravada) == 1
    assert gravada[0]["id"] == aula["id"]
    assert gravada[0]["origem"] == "extra"
    assert gravada[0]["data"] == hoje
    assert gravada[0]["hora_inicio"] == (time(8) if horarios else None)
    assert gravada[0]["hora_fim"] == (time(9) if horarios else None)


@pytest.mark.parametrize("limite, dias", [("inicio", -1), ("fim", 1)])
def test_extra_fora_do_semestre_da_409_e_no_limite_cria(cliente, prof, semestre, limite, dias):
    disciplina = db.inserir_disciplina("Python", 40)
    caminho = f"/disciplinas/{disciplina['id']}/aulas"
    data = semestre[limite] + timedelta(days=dias)
    while data.weekday() > 4:
        data += timedelta(days=dias)
    dados = {"data": data.isoformat(), "hora_inicio": "08:00", "hora_fim": "09:00"}
    resposta = cliente.post(caminho, json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": f"Fora do semestre ({semestre['inicio']:%d/%m} a {semestre['fim']:%d/%m})."}
    assert db.listar_aulas(disciplina["id"]) == []
    db.executar(f"UPDATE semestres SET {limite} = %s WHERE id = %s", (data, semestre["id"]))
    resposta = cliente.post(caminho, json=dados, headers=prof)
    assert resposta.status_code == 201
    assert resposta.json()["data"] == dados["data"]
    assert resposta.json()["hora_inicio"] == "08:00"
    assert db.listar_aulas(disciplina["id"])[0]["data"] == data


def test_extra_duplicada_da_409_e_cria_quando_data_fica_livre(cliente, prof):
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = dia_util(date.today())
    grade = db.salvar_grade(disciplina["id"], [
        {"dia_semana": hoje.isoweekday(), "hora_inicio": "08:00", "hora_fim": "09:00"},
    ])
    assert grade > 0
    aulas = db.listar_aulas(disciplina["id"])
    caminho = f"/disciplinas/{disciplina['id']}/aulas"
    dados = {"data": hoje.isoformat(), "hora_inicio": "10:00", "hora_fim": "11:00"}
    resposta = cliente.post(caminho, json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Já existe aula nessa data"}
    assert db.listar_aulas(disciplina["id"]) == aulas
    db.executar("DELETE FROM aulas WHERE id = %s", (aulas[0]["id"],))
    resposta = cliente.post(caminho, json=dados, headers=prof)
    assert resposta.status_code == 201
    assert resposta.json()["origem"] == "extra"
    assert resposta.json()["hora_inicio"] == "10:00"


def test_extra_semestre_encerrado_da_409_e_aberto_cria(cliente, prof, semestre):
    disciplina = db.inserir_disciplina("Python", 40)
    caminho = f"/disciplinas/{disciplina['id']}/aulas"
    dados = {"data": dia_util(date.today()).isoformat()}
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    resposta = cliente.post(caminho, json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Semestre encerrado"}
    assert db.listar_aulas(disciplina["id"]) == []
    db.executar("UPDATE semestres SET encerrado_em = NULL WHERE id = %s", (semestre["id"],))
    resposta = cliente.post(caminho, json=dados, headers=prof)
    assert resposta.status_code == 201
    assert resposta.json()["data"] == dados["data"]


def test_extra_disciplina_inexistente_da_404_e_existente_cria(cliente, prof):
    disciplina = db.inserir_disciplina("Python", 40)
    dados = {"data": dia_util(date.today()).isoformat()}
    resposta = cliente.post("/disciplinas/999/aulas", json=dados, headers=prof)
    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Disciplina não encontrada"}
    resposta = cliente.post(f"/disciplinas/{disciplina['id']}/aulas", json=dados, headers=prof)
    assert resposta.status_code == 201
    assert resposta.json()["disciplina_id"] == disciplina["id"]


def test_patch_aula_cancela_reativa_e_atualiza_horarios_sem_apagar(cliente, prof):
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = dia_util(date.today())
    aula = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data, hora_inicio, hora_fim, origem) VALUES (%s, %s, '08:00', '09:00', 'grade') RETURNING *",
        (disciplina["id"], hoje),
    )
    caminho = f"/aulas/{aula['id']}"
    resposta = cliente.patch(caminho, json={"status": "cancelada"}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == {
        "id": aula["id"], "disciplina_id": disciplina["id"], "data": hoje.isoformat(),
        "hora_inicio": "08:00", "hora_fim": "09:00", "status": "cancelada", "origem": "grade", "remarcada_de": None,
    }
    assert db.listar_aulas(disciplina["id"]) == [{**aula, "status": "cancelada"}]
    resposta = cliente.patch(caminho, json={"status": "agendada", "hora_inicio": "10:00", "hora_fim": "11:00"}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == {
        "id": aula["id"], "disciplina_id": disciplina["id"], "data": hoje.isoformat(),
        "hora_inicio": "10:00", "hora_fim": "11:00", "status": "agendada", "origem": "grade", "remarcada_de": None,
    }
    assert db.listar_aulas(disciplina["id"])[0]["hora_inicio"] == time(10)
    resposta = cliente.patch(caminho, json={"hora_inicio": None, "hora_fim": None}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["hora_inicio"] is None
    assert resposta.json()["hora_fim"] is None
    assert resposta.json()["status"] == "agendada"
    assert db.listar_aulas(disciplina["id"]) == [{**aula, "hora_inicio": None, "hora_fim": None}]


@pytest.mark.parametrize("dados", [{}, {"status": "invalido"}, {"status": None}, {"data": None}])
def test_patch_aula_rejeita_corpo_vazio_e_campos_invalidos(cliente, prof, dados):
    disciplina = db.inserir_disciplina("Python", 40)
    aula = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) RETURNING *", (disciplina["id"], date.today()),
    )
    caminho = f"/aulas/{aula['id']}"
    resposta = cliente.patch(caminho, json=dados, headers=prof)
    assert resposta.status_code == 422
    assert db.listar_aulas(disciplina["id"]) == [aula]
    resposta = cliente.patch(caminho, json={"status": "cancelada"}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "cancelada"
    assert db.listar_aulas(disciplina["id"]) == [{**aula, "status": "cancelada"}]


@pytest.mark.parametrize("presente", [False, True])
def test_cancelar_com_presenca_da_409_e_sem_presenca_da_200(cliente, prof, presente):
    disciplina = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], disciplina["id"])
    hoje = dia_util(date.today())
    aula = db.inserir_aula(disciplina["id"], hoje)
    caminho = f"/aulas/{aula['id']}"
    resposta = cliente.patch(caminho, json={"status": "cancelada"}, headers=prof)
    assert resposta.status_code == 200
    assert db.buscar_aula(aula["id"])["status"] == "cancelada"
    resposta = cliente.patch(caminho, json={"status": "agendada"}, headers=prof)
    assert resposta.status_code == 200
    presencas = [{"aluno_id": aluno["id"], "presente": presente}]
    db.registrar_chamada(disciplina["id"], hoje, presencas)
    resposta = cliente.patch(caminho, json={"status": "cancelada"}, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Aula já tem presenças"}
    assert db.buscar_aula(aula["id"])["status"] == "agendada"
    assert db.presencas_do_dia(disciplina["id"], hoje) == presencas
    resposta = cliente.patch(caminho, json={"status": "agendada"}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "agendada"


def test_remarcar_com_presenca_da_409_e_sem_presenca_da_200(cliente, prof):
    disciplina = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], disciplina["id"])
    hoje = dia_util(date.today())
    db.registrar_chamada(disciplina["id"], hoje, [{"aluno_id": aluno["id"], "presente": False}])
    aula = db.listar_aulas(disciplina["id"])[0]
    caminho = f"/aulas/{aula['id']}"
    dados = {"data": (dia_util(hoje + timedelta(days=1))).isoformat(), "hora_inicio": "10:00", "hora_fim": "11:00"}
    resposta = cliente.patch(caminho, json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Aula já tem presenças"}
    assert db.listar_aulas(disciplina["id"]) == [aula]
    assert db.presencas_do_dia(disciplina["id"], hoje) == [{"aluno_id": aluno["id"], "presente": False}]
    db.executar("DELETE FROM presencas WHERE aula_id = %s", (aula["id"],))
    resposta = cliente.patch(caminho, json=dados, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json() == {
        "id": aula["id"], "disciplina_id": disciplina["id"], "data": dados["data"],
        "hora_inicio": "10:00", "hora_fim": "11:00", "status": "agendada", "origem": "extra", "remarcada_de": hoje.isoformat(),
    }
    assert db.listar_aulas(disciplina["id"]) == [{**aula, "data": dia_util(hoje + timedelta(days=1)), "hora_inicio": time(10), "hora_fim": time(11), "remarcada_de": hoje}]


def test_remarcar_data_ocupada_da_409_e_livre_da_200(cliente, prof):
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = dia_util(date.today())
    inserir = "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) RETURNING *"
    aula = db.executar_retornando(inserir, (disciplina["id"], hoje))
    outra = db.executar_retornando(inserir, (disciplina["id"], dia_util(hoje + timedelta(days=1))))
    caminho = f"/aulas/{aula['id']}"
    dados = {"data": outra["data"].isoformat(), "status": "cancelada"}
    resposta = cliente.patch(caminho, json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Já existe aula nessa data"}
    assert db.listar_aulas(disciplina["id"]) == [aula, outra]
    db.executar("DELETE FROM aulas WHERE id = %s", (outra["id"],))
    resposta = cliente.patch(caminho, json=dados, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["data"] == dados["data"]
    assert resposta.json()["status"] == "cancelada"
    assert db.listar_aulas(disciplina["id"]) == [{**aula, "data": outra["data"], "status": "cancelada", "remarcada_de": hoje}]


def test_patch_aula_inexistente_da_404_e_existente_da_200(cliente, prof):
    disciplina = db.inserir_disciplina("Python", 40)
    aula = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) RETURNING *", (disciplina["id"], date.today()),
    )
    resposta = cliente.patch("/aulas/999", json={"status": "cancelada"}, headers=prof)
    assert resposta.status_code == 404
    assert resposta.json() == {"detail": "Aula não encontrada"}
    resposta = cliente.patch(f"/aulas/{aula['id']}", json={"status": "cancelada"}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["id"] == aula["id"]
    assert resposta.json()["status"] == "cancelada"


def test_patch_semestre_encerrado_da_409_e_aberto_da_200(cliente, prof, semestre):
    disciplina = db.inserir_disciplina("Python", 40)
    aula = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) RETURNING *", (disciplina["id"], date.today()),
    )
    caminho = f"/aulas/{aula['id']}"
    dados = {"status": "cancelada"}
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    resposta = cliente.patch(caminho, json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Semestre encerrado"}
    assert db.listar_aulas(disciplina["id"]) == [aula]
    db.executar("UPDATE semestres SET encerrado_em = NULL WHERE id = %s", (semestre["id"],))
    resposta = cliente.patch(caminho, json=dados, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "cancelada"


def test_cancelar_bloqueia_chamada_e_reativar_permite_mesma_chamada(cliente, prof):
    disciplina = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], disciplina["id"])
    hoje = dia_util(date.today())
    criada = cliente.post(f"/disciplinas/{disciplina['id']}/aulas", json={"data": hoje.isoformat()}, headers=prof)
    assert criada.status_code == 201
    aula_id = criada.json()["id"]
    cancelada = cliente.patch(f"/aulas/{aula_id}", json={"status": "cancelada"}, headers=prof)
    assert cancelada.status_code == 200
    assert cancelada.json()["status"] == "cancelada"
    caminho = f"/disciplinas/{disciplina['id']}/chamada"
    dados = {"data": hoje.isoformat(), "presencas": [{"aluno_id": aluno["id"], "presente": True}]}
    resposta = cliente.put(caminho, json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Aula cancelada"}
    assert db.presencas_do_dia(disciplina["id"], hoje) == []
    assert db.listar_aulas(disciplina["id"])[0]["status"] == "cancelada"
    reativada = cliente.patch(f"/aulas/{aula_id}", json={"status": "agendada"}, headers=prof)
    assert reativada.status_code == 200
    assert reativada.json()["status"] == "agendada"
    resposta = cliente.put(caminho, json=dados, headers=prof)
    assert resposta.status_code == 204
    assert db.presencas_do_dia(disciplina["id"], hoje) == dados["presencas"]
    assert len(db.listar_aulas(disciplina["id"])) == 1
    assert db.listar_aulas(disciplina["id"])[0]["id"] == aula_id


@pytest.mark.parametrize("aula_existente", [False, True])
def test_chamada_semestre_encerrado_da_409_e_aberto_da_204(cliente, prof, semestre, aula_existente):
    disciplina = db.inserir_disciplina("Python", 40)
    aluno = db.inserir_aluno("Ana", 20, "1", 0)
    db.matricular(aluno["id"], disciplina["id"])
    hoje = date.today()
    if aula_existente:
        db.executar("INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s)", (disciplina["id"], hoje))
    aulas = db.listar_aulas(disciplina["id"])
    caminho = f"/disciplinas/{disciplina['id']}/chamada"
    dados = {"data": hoje.isoformat(), "presencas": [{"aluno_id": aluno["id"], "presente": True}]}
    db.executar("UPDATE semestres SET encerrado_em = CURRENT_TIMESTAMP WHERE id = %s", (semestre["id"],))
    resposta = cliente.put(caminho, json=dados, headers=prof)
    assert resposta.status_code == 409
    assert resposta.json() == {"detail": "Semestre encerrado"}
    assert db.listar_aulas(disciplina["id"]) == aulas
    assert db.presencas_do_dia(disciplina["id"], hoje) == []
    db.executar("UPDATE semestres SET encerrado_em = NULL WHERE id = %s", (semestre["id"],))
    resposta = cliente.put(caminho, json=dados, headers=prof)
    if not aula_existente:
        # Sem aula prevista na data, a chamada nao cria aula: 409 e nada muda.
        assert resposta.status_code == 409
        assert resposta.json() == {"detail": "Não há aula prevista nessa data."}
        assert db.listar_aulas(disciplina["id"]) == []
        assert db.presencas_do_dia(disciplina["id"], hoje) == []
        return
    assert resposta.status_code == 204
    assert db.presencas_do_dia(disciplina["id"], hoje) == dados["presencas"]
    assert len(db.listar_aulas(disciplina["id"])) == 1
    assert db.listar_aulas(disciplina["id"])[0]["origem"] == "extra"


@pytest.mark.parametrize("metodo, rota", [
    ("GET", "dia"), ("GET", "mes"), ("POST", "extra"), ("PATCH", "aula"),
])
@pytest.mark.parametrize("perfil", ["aluno", None])
def test_rotas_agenda_exigem_professor(cliente, prof, criar_aluno_logado, metodo, rota, perfil):
    _, aluno_headers = criar_aluno_logado()
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = date.today()
    aula = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) RETURNING *", (disciplina["id"], hoje),
    )
    caminhos = {
        "dia": "/agenda", "mes": "/agenda/mes",
        "extra": f"/disciplinas/{disciplina['id']}/aulas", "aula": f"/aulas/{aula['id']}",
    }
    argumentos = {
        "dia": {"params": {"data": hoje.isoformat()}},
        "mes": {"params": {"mes": hoje.strftime("%Y-%m")}},
        "extra": {"json": {"data": dia_util(hoje + timedelta(days=1)).isoformat()}},
        "aula": {"json": {"status": "cancelada"}},
    }
    resposta = cliente.request(metodo, caminhos[rota], headers=aluno_headers if perfil else {}, **argumentos[rota])
    assert resposta.status_code == (403 if perfil else 401)
    assert resposta.json() == {"detail": "Sem permissão" if perfil else "Não autenticado"}
    assert db.listar_aulas(disciplina["id"]) == [aula]
    resposta = cliente.request(metodo, caminhos[rota], headers=prof, **argumentos[rota])
    assert resposta.status_code == (201 if metodo == "POST" else 200)
    if rota == "dia":
        assert resposta.json()[0]["aula_id"] == aula["id"]
    elif rota == "mes":
        assert resposta.json()[0]["aulas"][0]["aula_id"] == aula["id"]
    elif rota == "extra":
        assert resposta.json()["origem"] == "extra"
        assert resposta.json()["data"] == argumentos[rota]["json"]["data"]
    else:
        assert resposta.json()["status"] == "cancelada"


@pytest.mark.parametrize("metodo", ["POST", "PATCH"])
@pytest.mark.parametrize("campo, hora", [("hora_inicio", "8:00"), ("hora_fim", "24:00"), ("hora_inicio", "08:00:00")])
def test_aula_rejeita_hora_fora_do_formato_hh_mm(cliente, prof, metodo, campo, hora):
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = dia_util(date.today())
    dados = {"hora_inicio": "08:00", "hora_fim": "09:00", campo: hora}
    if metodo == "POST":
        caminho = f"/disciplinas/{disciplina['id']}/aulas"
        dados["data"] = hoje.isoformat()
    else:
        aula = db.executar_retornando(
            "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) RETURNING *", (disciplina["id"], hoje),
        )
        caminho = f"/aulas/{aula['id']}"
    aulas = db.listar_aulas(disciplina["id"])
    resposta = cliente.request(metodo, caminho, json=dados, headers=prof)
    assert resposta.status_code == 422
    assert db.listar_aulas(disciplina["id"]) == aulas
    dados[campo] = "08:00" if campo == "hora_inicio" else "09:00"
    resposta = cliente.request(metodo, caminho, json=dados, headers=prof)
    assert resposta.status_code == (201 if metodo == "POST" else 200)
    assert resposta.json()[campo] == dados[campo]
    assert db.listar_aulas(disciplina["id"])[0][campo] == (time(8) if campo == "hora_inicio" else time(9))


def test_agenda_data_invalida_da_422_e_valida_da_200(cliente, prof):
    disciplina = db.inserir_disciplina("Python", 40)
    hoje = date.today()
    aula = db.executar_retornando(
        "INSERT INTO aulas (disciplina_id, data) VALUES (%s, %s) RETURNING *", (disciplina["id"], hoje),
    )
    resposta = cliente.get("/agenda", params={"data": "texto"}, headers=prof)
    assert resposta.status_code == 422
    resposta = cliente.get("/agenda", params={"data": hoje.isoformat()}, headers=prof)
    assert resposta.status_code == 200
    assert resposta.json()[0]["aula_id"] == aula["id"]
