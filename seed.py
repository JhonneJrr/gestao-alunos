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
# aluno 2 (Carla) falta bastante; os demais vao bem
FALTAS = {2: {0, 1, 2}, 5: {1}}
DATAS_AULAS = ["2026-09-21", "2026-09-22", "2026-09-23", "2026-09-24"]


def popular():
    db.criar_tabelas()
    nomes = [l["tablename"] for l in db.consultar("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
    db.executar("TRUNCATE " + ", ".join(nomes) + " RESTART IDENTITY CASCADE")

    hoje = date.today()
    db.inserir_semestre("Semestre atual", hoje - timedelta(days=30), hoje + timedelta(days=120))

    senha = os.getenv("SEED_SENHA", "escola123")
    senha_hash = auth.gerar_hash(senha)
    db.inserir_usuario("escola@escola.com", senha_hash, "escola", None, nome="Secretaria")
    carlos = db.inserir_usuario("prof@escola.com", senha_hash, "professor", None, nome="Prof. Carlos")
    marta = db.inserir_usuario("marta@escola.com", senha_hash, "professor", None, nome="Profa. Marta")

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

    for disciplina in disciplinas[:3]:  # Redes fica sem notas/aulas (mostra o estado vazio)
        p1, p2 = db.listar_avaliacoes(disciplina["id"])
        for i, aluno in enumerate(alunos):
            db.lancar_nota(p1["id"], aluno["id"], NOTAS[i][0])
            db.lancar_nota(p2["id"], aluno["id"], NOTAS[i][1])
        for numero, data in enumerate(DATAS_AULAS):
            presencas = [
                {"aluno_id": a["id"], "presente": numero not in FALTAS.get(i, set())}
                for i, a in enumerate(alunos)
            ]
            db.registrar_chamada(disciplina["id"], data, presencas)

    db.inserir_aviso("Bem-vindos ao semestre", "As aulas começam na segunda-feira.", "2026-09-20")
    db.inserir_aviso("Prova de Python", "A P1 de Python será na próxima semana.", "2026-09-28")


if __name__ == "__main__":
    if "--apagar-tudo" not in sys.argv:
        sys.exit("Isto APAGA todas as tabelas do banco apontado por DATABASE_URL. Rode: python seed.py --apagar-tudo")
    popular()
    print("Dados de demonstração criados. Login: escola@escola.com / senha do SEED_SENHA (padrão escola123)")
