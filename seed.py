"""DADOS DE DEMONSTRACAO. ATENCAO: apaga todas as tabelas antes de popular.

    python seed.py --apagar-tudo
"""

import os
import sys
from datetime import date, timedelta

import auth
import db

ALUNOS = [  # nome, idade, matricula, email
    ("Ana Souza", 20, "2026001", "ana@escola.com"),
    ("Bruno Lima", 22, "2026002", "bruno@escola.com"),
    ("Carla Dias", 19, "2026003", "carla@escola.com"),
    ("Diego Alves", 21, "2026004", "diego@escola.com"),
    ("Eva Rocha", 23, "2026005", "eva@escola.com"),
    ("Fabio Neri", 20, "2026006", "fabio@escola.com"),
]
DISCIPLINAS = [("Python", 40), ("Banco de Dados", 60), ("Algoritmos", 80), ("Redes", 30)]
# notas das duas avaliacoes (P1, P2) por aluno, na ordem das disciplinas matriculadas
NOTAS = {0: (9.5, 8.5), 1: (7.0, 5.0), 2: (4.0, 3.5), 3: (8.0, 9.0), 4: (6.0, 6.5), 5: (5.0, 4.5)}
GRADES = [
    [(2, "08:00", "09:40"), (4, "08:00", "09:40")],
    [(2, "10:00", "11:40"), (3, "08:00", "09:40")],
    [(3, "10:00", "11:40"), (4, "10:00", "11:40")],
]


def popular():
    db.criar_tabelas()
    nomes = [l["tablename"] for l in db.consultar("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
    db.executar("TRUNCATE " + ", ".join(nomes) + " RESTART IDENTITY CASCADE")

    hoje = date.today()
    inicio = hoje - timedelta(days=63)
    db.inserir_semestre("2026.2", inicio, hoje + timedelta(days=70))

    senha = os.getenv("SEED_SENHA", "escola123")
    senha_hash = auth.gerar_hash(senha)
    db.inserir_usuario("escola@escola.com", senha_hash, "escola", None, nome="Secretaria")
    carlos = db.inserir_usuario("prof@escola.com", senha_hash, "professor", None, nome="Prof. Carlos")
    marta = db.inserir_usuario("marta@escola.com", senha_hash, "professor", None, nome="Profa. Marta")
    # A limpeza acima inclui professor_ocupacoes, como todas as tabelas públicas.
    db.salvar_ocupacoes(carlos["id"], [{
        "dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "12:00", "motivo": "Outra escola",
    }])

    alunos = []
    for nome, idade, matricula, email in ALUNOS:
        aluno = db.inserir_aluno(nome, idade, matricula, 0)
        db.inserir_usuario(email, senha_hash, "aluno", aluno["id"])
        alunos.append(aluno)

    professores = [carlos["id"], carlos["id"], marta["id"], None]
    disciplinas = [
        db.inserir_disciplina(nome, carga, professor_id)
        for (nome, carga), professor_id in zip(DISCIPLINAS, professores)
    ]
    for disciplina in disciplinas:
        db.inserir_avaliacao(disciplina["id"], "P1", 50)
        db.inserir_avaliacao(disciplina["id"], "P2", 50)
        for aluno in alunos:
            db.matricular(aluno["id"], disciplina["id"])

    for disciplina, grade in zip(disciplinas[:3], GRADES):  # Redes fica sem notas/aulas (mostra o estado vazio)
        p1, p2 = db.listar_avaliacoes(disciplina["id"])
        for i, aluno in enumerate(alunos):
            db.lancar_nota(p1["id"], aluno["id"], NOTAS[i][0])
            db.lancar_nota(p2["id"], aluno["id"], NOTAS[i][1])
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
                for i, a in enumerate(alunos)
            ]
            db.registrar_chamada(disciplina["id"], aula["data"], presencas)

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
