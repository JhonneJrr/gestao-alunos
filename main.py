"""
CAMADA DE ROTAS (main.py)  —  ESQUELETO, implemente você mesmo
==============================================================

É o "cardápio" da API: cada rota é um endpoint. Mantenha as rotas FINAS —
elas só devem:
  1. receber/validar a entrada (via schemas do Pydantic);
  2. chamar UMA função do db.py;
  3. traduzir o resultado em resposta HTTP (status code + corpo).

Nenhuma regra de negócio ou SQL mora aqui.

Depois de implementar, rode (com o venv ativado e o PostgreSQL no ar):
    uvicorn main:app --reload
E explore em: http://127.0.0.1:8000/docs
"""

from typing import List, Optional

from fastapi import FastAPI, HTTPException, status
from psycopg2.errors import UniqueViolation

import db
from schemas import AlunoEntrada, AlunoAtualizacao, AlunoSaida, DisciplinaEntrada, DisciplinaSaida

app = FastAPI(title="Gestão de Alunos")


@app.on_event("startup")
def ao_iniciar():
    db.criar_tabelas()


@app.get("/")
def raiz():
    return {"mensagem": "API de Gestão de Alunos. Veja /docs para os endpoints."}


# ========================= ALUNOS =========================

@app.post("/alunos", response_model=AlunoSaida, status_code=status.HTTP_201_CREATED)
def criar_aluno(aluno: AlunoEntrada):
    try:
        return db.inserir_aluno(aluno.nome, aluno.idade, aluno.matricula, aluno.media)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Matrícula já cadastrada")


@app.get("/alunos", response_model=List[AlunoSaida])
def listar_alunos(idade_minima: Optional[int] = None, media_minima: Optional[float] = None, q: Optional[str] = None):
    return db.listar_alunos(idade_minima, media_minima, q)


@app.get("/alunos/{aluno_id}", response_model=AlunoSaida)
def buscar_aluno(aluno_id: int):
    aluno = db.buscar_aluno(aluno_id)
    if aluno is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
    return aluno


@app.patch("/alunos/{aluno_id}", response_model=AlunoSaida)
def atualizar_aluno(aluno_id: int, aluno: AlunoAtualizacao):
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")

    campos = aluno.model_dump(exclude_unset=True)
    return db.atualizar_aluno(aluno_id, **campos)


@app.delete("/alunos/{aluno_id}", status_code=status.HTTP_204_NO_CONTENT)
def excluir_aluno(aluno_id: int):
    excluido = db.excluir_aluno(aluno_id)
    if not excluido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")


# ========================= DISCIPLINAS (Desafio 2) =========================

@app.post("/disciplinas", response_model=DisciplinaSaida, status_code=status.HTTP_201_CREATED)
def criar_disciplina(disciplina: DisciplinaEntrada):
    try:
        return db.inserir_disciplina(disciplina.nome, disciplina.carga_horaria)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Disciplina já cadastrada")


@app.get("/disciplinas", response_model=List[DisciplinaSaida])
def listar_disciplinas():
    return db.listar_disciplinas()


@app.delete("/disciplinas/{disciplina_id}", status_code=status.HTTP_204_NO_CONTENT)
def excluir_disciplina(disciplina_id: int):
    excluido = db.excluir_disciplina(disciplina_id)
    if not excluido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")


# ========================= MATRÍCULAS (Desafio 3) =========================

@app.post("/alunos/{aluno_id}/matricular/{disciplina_id}", status_code=status.HTTP_201_CREATED)
def matricular(aluno_id: int, disciplina_id: int):
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
    if db.buscar_disciplina(disciplina_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")

    db.matricular(aluno_id, disciplina_id)
    return {"mensagem": "Matrícula realizada"}


@app.get("/alunos/{aluno_id}/disciplinas", response_model=List[DisciplinaSaida])
def disciplinas_do_aluno(aluno_id: int):
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")

    return db.disciplinas_do_aluno(aluno_id)
