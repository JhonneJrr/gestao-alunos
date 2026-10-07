from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg2.errors import UniqueViolation

import auth
import db
from schemas import SalaEntrada, SalaSaida, TurmaEntrada, TurmaSaida

router = APIRouter(tags=["turmas e salas"])
escola = [Depends(auth.exige_escola)]
logado = [Depends(auth.usuario_atual)]


@router.get("/turmas", response_model=List[TurmaSaida], dependencies=logado)
def listar_turmas():
    return db.listar_turmas()


@router.post("/turmas", response_model=TurmaSaida, status_code=status.HTTP_201_CREATED, dependencies=escola)
def criar_turma(dados: TurmaEntrada):
    try:
        return db.inserir_turma(dados.nome)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Turma já cadastrada")


@router.get("/salas", response_model=List[SalaSaida], dependencies=logado)
def listar_salas():
    return db.listar_salas()


@router.post("/salas", response_model=SalaSaida, status_code=status.HTTP_201_CREATED, dependencies=escola)
def criar_sala(dados: SalaEntrada):
    try:
        return db.inserir_sala(dados.nome)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Sala já cadastrada")
