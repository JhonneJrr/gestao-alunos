from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg2.errors import UniqueViolation

import auth
import db
from schemas import ProfessorCriacaoSaida, ProfessorEntrada, ProfessorSaida, SenhaProvisoriaSaida

router = APIRouter(tags=["professores"])
escola = [Depends(auth.exige_escola)]


@router.post("/professores", response_model=ProfessorCriacaoSaida, status_code=status.HTTP_201_CREATED, dependencies=escola)
def criar_professor(dados: ProfessorEntrada):
    senha = auth.gerar_senha_provisoria()
    try:
        criado = db.inserir_usuario(
            dados.email, auth.gerar_hash(senha), "professor", None,
            nome=dados.nome, senha_provisoria=True,
        )
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail já cadastrado")
    criado["senha_provisoria_texto"] = senha
    return criado


@router.get("/professores", response_model=List[ProfessorSaida], dependencies=escola)
def listar_professores():
    return db.listar_professores()


@router.post("/professores/{professor_id}/redefinir-senha", response_model=SenhaProvisoriaSaida, dependencies=escola)
def redefinir_senha_professor(professor_id: int):
    senha = auth.gerar_senha_provisoria()
    if db.redefinir_senha_professor(professor_id, auth.gerar_hash(senha)) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Professor não encontrado")
    return {"senha_provisoria_texto": senha}
