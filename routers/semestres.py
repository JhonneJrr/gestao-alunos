from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg2.errors import UniqueViolation

import auth
import db
from schemas import SemestreEntrada, SemestreSaida

router = APIRouter(tags=["semestres"])
professor = [Depends(auth.exige_professor)]


@router.post(
    "/semestres", response_model=SemestreSaida,
    status_code=status.HTTP_201_CREATED, dependencies=professor,
)
def criar_semestre(dados: SemestreEntrada):
    try:
        return db.inserir_semestre(dados.nome, dados.inicio, dados.fim)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe um semestre ativo")


@router.get("/semestres", response_model=List[SemestreSaida], dependencies=professor)
def listar_semestres():
    return db.listar_semestres()


@router.get("/semestres/atual", response_model=SemestreSaida, dependencies=professor)
def semestre_atual():
    ativo = db.semestre_ativo()
    if ativo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Semestre ativo não encontrado")
    return ativo
