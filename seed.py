"""DADOS DE DEMONSTRACAO. ATENCAO: apaga todas as tabelas antes de popular.

    python seed.py --apagar-tudo
"""

import os
import sys
from datetime import date, timedelta

import auth
import db

ALUNOS = [  # nome, idade, matricula, email, turma
    ("Ana Souza", 20, "2026001", "ana@escola.com", "1º A"),
    ("Bruno Lima", 22, "2026002", "bruno@escola.com", "1º A"),
    ("Carla Dias", 19, "2026003", "carla@escola.com", "1º A"),
    ("Diego Alves", 21, "2026004", "diego@escola.com", "2º A"),
    ("Eva Rocha", 23, "2026005", "eva@escola.com", "3º A"),
    ("Fabio Neri", 20, "2026006", "fabio@escola.com", "2º A"),
]
DISCIPLINAS = [("Python", 40), ("Banco de Dados", 60), ("Algoritmos", 80), ("Redes", 30)]
TURMAS = ["1º A", "2º A", "3º A"]
SALAS = ["Sala 101", "Sala 102", "Lab. de Informática", "Auditório"]
# turma e sala de cada disciplina, na ordem de DISCIPLINAS
TURMA_E_SALA = [("1º A", "Lab. de Informática"), ("1º A", "Lab. de Informática"), ("2º A", "Sala 101"), ("3º A", "Sala 102")]
# notas de P1 e P2 do primeiro período por aluno; no segundo variam meio ponto
NOTAS = {0: (9.5, 8.5), 1: (7.0, 5.0), 2: (4.0, 3.5), 3: (8.0, 9.0), 4: (6.0, 6.5), 5: (5.0, 4.5)}
GRADES = [
    [(2, "08:00", "09:40"), (4, "08:00", "09:40")],
    [(2, "10:00", "11:40"), (3, "08:00", "09:40")],
    [(3, "10:00", "11:40"), (4, "10:00", "11:40")],
]


def evento(tipo, titulo, data, fim=None, horario=None, turmas=None, disciplina_id=None, descricao=""):
    # turmas None = todas as turmas; horario = ("08:00", "09:40") ou None
    return {
        "tipo": tipo, "titulo": titulo, "data": date.fromisoformat(data),
        "fim": date.fromisoformat(fim) if fim else None,
        "hora_inicio": horario[0] if horario else None, "hora_fim": horario[1] if horario else None,
        "todas_turmas": turmas is None, "turma_ids": turmas or [], "disciplina_id": disciplina_id,
        "descricao": descricao,
    }


def criar_eventos(turmas, disciplinas):
    # Datas fixas de 2026. turmas: nome -> turma; disciplinas: lista na ordem de DISCIPLINAS.
    python, banco, algoritmos, redes = disciplinas
    primeira, segunda, terceira = (turmas[nome]["id"] for nome in TURMAS)
    eventos = [
        evento("bimestre", "1º bimestre", "2026-02-02", "2026-04-17"),
        evento("bimestre", "2º bimestre", "2026-04-20", "2026-07-03"),
        evento("bimestre", "3º bimestre", "2026-08-03", "2026-09-25"),
        evento("bimestre", "4º bimestre", "2026-09-28", "2026-12-11"),
        evento("feriado", "Carnaval", "2026-02-16", "2026-02-18"),
        evento("feriado", "Sexta-feira Santa", "2026-04-03"),
        evento("feriado", "Tiradentes", "2026-04-21"),
        evento("feriado", "Dia do Trabalho", "2026-05-01"),
        evento("feriado", "Corpus Christi", "2026-06-04"),
        evento("feriado", "Recesso escolar", "2026-07-06", "2026-07-31"),
        evento("feriado", "Independência do Brasil", "2026-09-07"),
        evento("feriado", "Nossa Senhora Aparecida", "2026-10-12"),
        evento("feriado", "Finados", "2026-11-02"),
        evento("feriado", "Consciência Negra", "2026-11-20"),
        evento("prova", "P1 de Python", "2026-09-15", horario=("08:00", "09:40"), turmas=[primeira],
               disciplina_id=python["id"], descricao="Conteúdo: variáveis, condições e laços."),
        evento("prova", "P2 de Python", "2026-10-13", horario=("08:00", "09:40"), turmas=[primeira],
               disciplina_id=python["id"], descricao="Conteúdo: funções, listas e dicionários."),
        evento("prova", "Prova de Banco de Dados", "2026-10-14", horario=("08:00", "09:40"), turmas=[primeira],
               disciplina_id=banco["id"], descricao="Conteúdo: SELECT, JOIN e GROUP BY."),
        evento("prova", "Prova de Algoritmos", "2026-10-15", horario=("10:00", "11:40"), turmas=[segunda],
               disciplina_id=algoritmos["id"], descricao="Conteúdo: ordenação e busca."),
        evento("entrega", "Entrega do projeto de Redes", "2026-10-30", turmas=[terceira],
               disciplina_id=redes["id"], descricao="Mapa da rede da escola, em grupo."),
        evento("gincana", "Gincana da escola", "2026-09-18", horario=("13:30", "17:10")),
        evento("evento", "Feira de ciências", "2026-10-23", horario=("08:00", "12:00"),
               descricao="Os projetos ficam expostos no Auditório."),
        evento("reuniao", "Reunião de pais", "2026-08-22", horario=("09:00", "11:00")),
        evento("conselho", "Conselho de classe", "2026-07-03", horario=("14:00", "17:00"), turmas=[primeira, segunda]),
    ]
    for item in eventos:
        db.salvar_evento(item)
    return [e for e in eventos if e["tipo"] == "feriado"]


def proximo_dia_livre(a_partir, dias_da_semana, feriados):
    # Primeiro dia a partir de a_partir, com o dia da semana pedido e fora dos feriados.
    dia = a_partir
    while dia.isoweekday() not in dias_da_semana or any(
        f["data"] <= dia <= (f["fim"] or f["data"]) for f in feriados
    ):
        dia += timedelta(days=1)
    return dia


def criar_pedidos(hoje, feriados, professores, disciplinas, salas):
    # Pedidos de aula extra à tarde: as grades do seed são todas de manhã.
    carlos, marta = professores
    python, banco, algoritmos, _ = disciplinas
    pendente = proximo_dia_livre(hoje + timedelta(days=3), (1, 2, 5), feriados)
    db.inserir_pedido(
        marta["id"], algoritmos["id"], pendente, "13:30", "15:10", salas["Sala 101"]["id"],
        "Revisão de ordenação antes da prova.",
    )
    aprovado = proximo_dia_livre(hoje + timedelta(days=2), (1, 3, 5), feriados)
    pedido = db.inserir_pedido(
        carlos["id"], python["id"], aprovado, "13:30", "15:10", salas["Lab. de Informática"]["id"],
        "Reposição da aula do feriado.",
    )
    db.aprovar_pedido(pedido["id"], "pendente")
    recusado = proximo_dia_livre(hoje + timedelta(days=5), (1, 5), feriados)
    pedido = db.inserir_pedido(
        carlos["id"], banco["id"], recusado, "15:30", "17:10", salas["Sala 102"]["id"],
        "Aula de exercícios extras.",
    )
    db.responder_pedido(pedido["id"], "pendente", "recusada", resposta="A sala está reservada para a Feira de ciências.")


def popular():
    db.criar_tabelas()
    nomes = [l["tablename"] for l in db.consultar("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
    db.executar("TRUNCATE " + ", ".join(nomes) + " RESTART IDENTITY CASCADE")

    hoje = date.today()
    inicio = hoje - timedelta(days=63)
    db.inserir_semestre("2026.2", inicio, hoje + timedelta(days=70))
    regra = db.gravar_regra_avaliacao(db.buscar_regra_avaliacao())

    senha = os.getenv("SEED_SENHA", "escola123")
    senha_hash = auth.gerar_hash(senha)
    db.inserir_usuario("escola@escola.com", senha_hash, "escola", None, nome="Secretaria")
    carlos = db.inserir_usuario("prof@escola.com", senha_hash, "professor", None, nome="Prof. Carlos")
    marta = db.inserir_usuario("marta@escola.com", senha_hash, "professor", None, nome="Profa. Marta")
    # A limpeza acima inclui professor_ocupacoes, como todas as tabelas públicas.
    db.salvar_ocupacoes(carlos["id"], [{
        "dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "12:00", "motivo": "Outra escola",
    }])

    turmas = {nome: db.inserir_turma(nome) for nome in TURMAS}
    alunos = []
    for nome, idade, matricula, email, turma in ALUNOS:
        aluno = db.inserir_aluno(nome, idade, matricula, 0, turma_id=turmas[turma]["id"])
        db.inserir_usuario(email, senha_hash, "aluno", aluno["id"])
        alunos.append(aluno)

    salas = {nome: db.inserir_sala(nome) for nome in SALAS}
    professores = [carlos["id"], carlos["id"], marta["id"], None]
    disciplinas = [
        db.inserir_disciplina(nome, carga, professor_id, turmas[turma]["id"], salas[sala]["id"])
        for (nome, carga), professor_id, (turma, sala) in zip(DISCIPLINAS, professores, TURMA_E_SALA)
    ]
    for disciplina in disciplinas:
        db.sincronizar_avaliacoes(disciplina["id"])
        avaliacoes = db.listar_avaliacoes(disciplina["id"])
        matriculados = [(i, a) for i, a in enumerate(alunos) if a["turma_id"] == disciplina["turma_id"]]
        for avaliacao in avaliacoes:
            if avaliacao["tipo"] != "obrigatoria":
                continue
            item = 0 if avaliacao["item_id"] == "i1" else 1
            for i, aluno in matriculados:
                valor = NOTAS[i][item]
                if avaliacao["periodo_id"] == "p2":
                    valor += -0.5 if item == 0 else 0.5
                db.lancar_nota(avaliacao["id"], aluno["id"], valor)
            if avaliacao["periodo_id"] == "p2" and item == 1:
                db.atualizar_avaliacao_extra(avaliacao["id"], prazo=hoje + timedelta(days=14))
        if disciplina == disciplinas[0]:
            recuperacao = next(a for a in avaliacoes if a["tipo"] == "recuperacao" and a["periodo_id"] == "p1")
            db.lancar_nota(recuperacao["id"], alunos[2]["id"], 8)
            db.inserir_conselho(alunos[2]["id"], disciplina["id"])
        for avaliacao in avaliacoes:
            if avaliacao["periodo_id"] == regra["periodos"][0]["id"]:
                db.atualizar_avaliacao_extra(avaliacao["id"], publicada=True)

    for disciplina, grade in zip(disciplinas[:3], GRADES):  # Redes fica sem aulas.
        matriculados = [(i, a) for i, a in enumerate(alunos) if a["turma_id"] == disciplina["turma_id"]]
        itens = [
            {"dia_semana": dia_semana, "hora_inicio": hora_inicio, "hora_fim": hora_fim}
            for dia_semana, hora_inicio, hora_fim in grade
        ]
        db.salvar_grade(disciplina["id"], itens)
        dia = inicio
        while dia < hoje:
            for item in itens:
                if dia.isoweekday() == item["dia_semana"]:
                    db.executar(
                        """
                        INSERT INTO aulas (disciplina_id, data, hora_inicio, hora_fim, origem, status)
                        VALUES (%s, %s, %s, %s, 'grade', 'agendada')
                        ON CONFLICT (disciplina_id, data) DO NOTHING
                        """,
                        (disciplina["id"], dia, item["hora_inicio"], item["hora_fim"]),
                    )
            dia += timedelta(days=1)
        passadas = [a for a in db.listar_aulas(disciplina["id"]) if a["data"] < hoje]
        for numero, aula in enumerate(passadas):
            presencas = [
                {"aluno_id": a["id"], "presente": (
                    numero % 3 == 0 if i == 2 else numero % 4 != 1 if i == 5 else True
                )}
                for i, a in matriculados
            ]
            db.registrar_chamada(disciplina["id"], aula["data"], presencas)

    feriados = criar_eventos(turmas, disciplinas)
    criar_pedidos(hoje, feriados, (carlos, marta), disciplinas, salas)

    db.inserir_aviso("Bem-vindos ao semestre", "As aulas começam na segunda-feira.", hoje - timedelta(days=16))
    db.inserir_aviso("Prova de Python", "A P1 de Python será na próxima semana.", hoje - timedelta(days=8))
    db.inserir_aviso(
        "Atividades de Algoritmos", "Confiram os exercícios de Algoritmos para a próxima aula.",
        hoje, disciplinas[2]["id"], marta["id"],
    )
    db.inserir_aviso(
        "Atividades de Python", "Confiram os exercícios de Python para a próxima aula.",
        hoje, disciplinas[0]["id"], carlos["id"],
    )


if __name__ == "__main__":
    if "--apagar-tudo" not in sys.argv:
        sys.exit("Isto APAGA todas as tabelas do banco apontado por DATABASE_URL. Rode: python seed.py --apagar-tudo")
    popular()
    print("Dados de demonstração criados. Login: escola@escola.com / senha do SEED_SENHA (padrão escola123)")
