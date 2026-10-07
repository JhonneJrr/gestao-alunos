import csv
import io
from datetime import date
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from psycopg2.errors import ForeignKeyViolation

import auth
import db
import regras
from routers.semestres import exigir_semestre_aberto
from schemas import AlunoComFrequencia, AulaSaida, ChamadaEntrada, FrequenciaDaMateria, PresencaItem

router = APIRouter(tags=["frequencia"])
professor = [Depends(auth.exige_equipe)]


def _exige_disciplina(disciplina_id):
    disciplina = db.buscar_disciplina(disciplina_id)
    if disciplina is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")
    return disciplina


@router.put("/disciplinas/{disciplina_id}/chamada", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def registrar_chamada(disciplina_id: int, dados: ChamadaEntrada, usuario=Depends(auth.exige_equipe)):
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    semestre = exigir_semestre_aberto(disciplina_id)
    if not semestre["inicio"] <= dados.data <= semestre["fim"]:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Fora do semestre ({semestre['inicio']:%d/%m} a {semestre['fim']:%d/%m}).")
    aula = db.buscar_aula_do_dia(disciplina_id, dados.data)
    if aula is not None and aula["status"] == "cancelada":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Aula cancelada")
    if aula is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Não há aula prevista nessa data.")
    feriados = db.feriados_do_dia(dados.data)
    if feriados:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Dia sem aula: {feriados[0]['titulo']}.")
    for presenca in dados.presencas:
        if not db.aluno_matriculado(presenca.aluno_id, disciplina_id):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail=f"O aluno {presenca.aluno_id} não está matriculado nessa disciplina.")
    try:
        db.registrar_chamada(disciplina_id, dados.data, [p.model_dump() for p in dados.presencas])
    except ForeignKeyViolation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")


@router.get("/disciplinas/{disciplina_id}/chamada", response_model=List[PresencaItem], dependencies=professor)
def chamada_do_dia(disciplina_id: int, data: date, usuario=Depends(auth.exige_equipe)):
    _exige_disciplina(disciplina_id)
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    return db.presencas_do_dia(disciplina_id, data)


@router.get("/disciplinas/{disciplina_id}/aulas", response_model=List[AulaSaida], dependencies=professor)
def aulas_da_disciplina(disciplina_id: int, usuario=Depends(auth.exige_equipe)):
    _exige_disciplina(disciplina_id)
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    return db.listar_aulas(disciplina_id)


@router.get("/disciplinas/{disciplina_id}/frequencia", response_model=List[AlunoComFrequencia], dependencies=professor)
def frequencia_da_turma(disciplina_id: int, usuario=Depends(auth.exige_equipe)):
    _exige_disciplina(disciplina_id)
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    turma = []
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    for linha in db.frequencia_da_turma(disciplina_id, professor_id=professor_id):
        turma.append({**linha, "percentual": regras.percentual(linha["presentes"], linha["aulas"])})
    return turma


@router.get("/disciplinas/{disciplina_id}/frequencia.csv", dependencies=professor)
def frequencia_csv(disciplina_id: int, usuario=Depends(auth.exige_equipe)):
    turma = frequencia_da_turma(disciplina_id, usuario)
    arquivo = io.StringIO()
    escritor = csv.writer(arquivo, delimiter=";")
    escritor.writerow(["Matrícula", "Nome", "Presenças", "Aulas", "Frequência (%)"])
    for aluno in turma:
        escritor.writerow([
            aluno["matricula"], aluno["nome"], aluno["presentes"], aluno["aulas"], aluno["percentual"],
        ])
    return Response(
        content=arquivo.getvalue().encode("utf-8-sig"), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="frequencia-{disciplina_id}.csv"'},
    )


@router.get("/alunos/{aluno_id}/frequencia", response_model=List[FrequenciaDaMateria])
def frequencia_do_aluno(aluno_id: int, usuario=Depends(auth.pode_ver_aluno)):
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    return [
        {
            "disciplina": {"id": l["d_id"], "nome": l["d_nome"], "carga_horaria": l["carga_horaria"]},
            "percentual": regras.percentual(l["presentes"], l["aulas"]),
        }
        for l in db.linhas_frequencia_aluno(aluno_id, professor_id=professor_id)
    ]
