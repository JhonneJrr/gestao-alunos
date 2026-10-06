from fastapi import APIRouter, Depends, HTTPException, status

import auth
import db
import regras
from schemas import DashboardSaida, SituacaoSaida

router = APIRouter(tags=["dashboard"])


@router.get("/alunos/{aluno_id}/situacao", response_model=SituacaoSaida)
def situacao_do_aluno(aluno_id: int, usuario=Depends(auth.pode_ver_aluno)):
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    medias = [m["media"] for m in regras.montar_boletim(db.linhas_boletim(aluno_id, professor_id=professor_id))]
    percentuais = [regras.percentual(l["presentes"], l["aulas"]) for l in db.linhas_frequencia_aluno(aluno_id, professor_id=professor_id)]
    return regras.resumo(medias, percentuais)


@router.get("/dashboard", response_model=DashboardSaida, dependencies=[Depends(auth.exige_equipe)])
def dashboard(usuario=Depends(auth.exige_equipe)):
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    painel = regras.montar_dashboard(
        db.todos_alunos_resumo(professor_id), db.medias_por_aluno(professor_id), db.percentuais_por_aluno(professor_id),
    )
    painel["total_disciplinas"] = db.contar_disciplinas(professor_id)
    return painel
