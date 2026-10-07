from datetime import date
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg2.errors import UniqueViolation

import auth
import db
from routers.pedidos import conferir_data
from routers.semestres import exigir_semestre_aberto
from schemas import AgendaDiaMes, AgendaItem, AulaAtualizacao, AulaDetalheSaida, AulaEntrada

router = APIRouter(tags=["agenda"])
professor = [Depends(auth.exige_equipe)]


@router.get("/agenda", response_model=List[AgendaItem], dependencies=professor)
def agenda_do_dia(data: date, usuario=Depends(auth.exige_equipe)):
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    return db.agenda_do_dia(data, professor_id)


@router.get("/agenda/mes", response_model=List[AgendaDiaMes], dependencies=professor)
def agenda_do_mes(mes: str = Query(pattern=r"^[0-9]{4}-(?:0[1-9]|1[0-2])$"), usuario=Depends(auth.exige_equipe)):
    try:
        inicio = date.fromisoformat(f"{mes}-01")
    except ValueError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Mês inválido")
    dias = []
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    for linha in db.agenda_do_mes(inicio, professor_id):
        data = linha.pop("data")
        if not dias or dias[-1]["data"] != data:
            dias.append({"data": data, "aulas": []})
        dias[-1]["aulas"].append(linha)
    return dias


@router.post(
    "/disciplinas/{disciplina_id}/aulas", response_model=AulaDetalheSaida,
    status_code=status.HTTP_201_CREATED, dependencies=professor,
)
def criar_aula(disciplina_id: int, dados: AulaEntrada, usuario=Depends(auth.exige_equipe)):
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    semestre = exigir_semestre_aberto(disciplina_id)
    disciplina = db.buscar_disciplina(disciplina_id)
    mensagem = conferir_data(disciplina, dados.data, dados.hora_inicio, dados.hora_fim, disciplina["sala_id"], semestre)
    if mensagem is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=mensagem)
    try:
        return db.inserir_aula(disciplina_id, dados.data, dados.hora_inicio, dados.hora_fim)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe aula nessa data")


@router.patch("/aulas/{aula_id}", response_model=AulaDetalheSaida, dependencies=professor)
def atualizar_aula(aula_id: int, dados: AulaAtualizacao, usuario=Depends(auth.exige_equipe)):
    aula = db.buscar_aula(aula_id)
    if aula is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aula não encontrada")
    auth.exigir_professor_da_disciplina(aula["disciplina_id"], usuario)
    semestre = exigir_semestre_aberto(aula["disciplina_id"])
    campos = dados.model_dump(exclude_unset=True)
    if campos.get("status") == "cancelada" or ("data" in campos and campos["data"] != aula["data"]):
        if db.presencas_do_dia(aula["disciplina_id"], aula["data"]):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Aula já tem presenças")
    atuais = {c: aula[c].strftime("%H:%M") if aula[c] is not None else None for c in ("hora_inicio", "hora_fim")}
    if (campos.get("status") == "agendada" and aula["status"] == "cancelada") or ("data" in campos and campos["data"] != aula["data"]) or any(
        c in campos and campos[c] != atuais[c] for c in atuais
    ):
        # Remarcacao ou reativacao: mesma conferencia dos pedidos, ignorando esta aula.
        novos = {c: campos[c] if c in campos else atuais[c] for c in atuais}
        mensagem = conferir_data(
            db.buscar_disciplina(aula["disciplina_id"]), campos.get("data", aula["data"]),
            novos["hora_inicio"], novos["hora_fim"], db.sala_efetiva_da_aula(aula_id), semestre, aula_id,
        )
        if mensagem is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=mensagem)
    try:
        return db.atualizar_aula(aula_id, **campos)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe aula nessa data")
