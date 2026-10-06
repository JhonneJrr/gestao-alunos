from datetime import date
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg2.errors import UniqueViolation

import auth
import db
from schemas import AgendaDiaMes, AgendaItem, AulaAtualizacao, AulaDetalheSaida, AulaEntrada

router = APIRouter(tags=["agenda"])
professor = [Depends(auth.exige_professor)]


@router.get("/agenda", response_model=List[AgendaItem], dependencies=professor)
def agenda_do_dia(data: date):
    return db.agenda_do_dia(data)


@router.get("/agenda/mes", response_model=List[AgendaDiaMes], dependencies=professor)
def agenda_do_mes(mes: str = Query(pattern=r"^[0-9]{4}-(?:0[1-9]|1[0-2])$")):
    try:
        inicio = date.fromisoformat(f"{mes}-01")
    except ValueError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Mês inválido")
    dias = []
    for linha in db.agenda_do_mes(inicio):
        data = linha.pop("data")
        if not dias or dias[-1]["data"] != data:
            dias.append({"data": data, "aulas": []})
        dias[-1]["aulas"].append(linha)
    return dias


@router.post(
    "/disciplinas/{disciplina_id}/aulas", response_model=AulaDetalheSaida,
    status_code=status.HTTP_201_CREATED, dependencies=professor,
)
def criar_aula(disciplina_id: int, dados: AulaEntrada):
    disciplina = db.buscar_disciplina(disciplina_id)
    if disciplina is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")
    semestre = db.buscar_semestre(disciplina["semestre_id"])
    if semestre["encerrado_em"] is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Semestre encerrado")
    if not semestre["inicio"] <= dados.data <= semestre["fim"]:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Data fora do semestre")
    try:
        return db.inserir_aula(disciplina_id, dados.data, dados.hora_inicio, dados.hora_fim)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe aula nessa data")


@router.patch("/aulas/{aula_id}", response_model=AulaDetalheSaida, dependencies=professor)
def atualizar_aula(aula_id: int, dados: AulaAtualizacao):
    aula = db.buscar_aula(aula_id)
    if aula is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aula não encontrada")
    disciplina = db.buscar_disciplina(aula["disciplina_id"])
    semestre = db.buscar_semestre(disciplina["semestre_id"])
    if semestre["encerrado_em"] is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Semestre encerrado")
    campos = dados.model_dump(exclude_unset=True)
    if "data" in campos and campos["data"] != aula["data"]:
        if db.presencas_do_dia(aula["disciplina_id"], aula["data"]):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Aula já tem presenças")
    try:
        return db.atualizar_aula(aula_id, **campos)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe aula nessa data")
