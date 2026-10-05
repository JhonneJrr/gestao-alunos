from fastapi import APIRouter, Depends, HTTPException, status

import auth
import db
import regras
from schemas import DashboardSaida, SituacaoSaida

router = APIRouter(tags=["dashboard"])


@router.get("/alunos/{aluno_id}/situacao", response_model=SituacaoSaida, dependencies=[Depends(auth.pode_ver_aluno)])
def situacao_do_aluno(aluno_id: int):
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
    medias = [m["media"] for m in regras.montar_boletim(db.linhas_boletim(aluno_id))]
    percentuais = [regras.percentual(l["presentes"], l["aulas"]) for l in db.linhas_frequencia_aluno(aluno_id)]
    return regras.resumo(medias, percentuais)


@router.get("/dashboard", response_model=DashboardSaida, dependencies=[Depends(auth.exige_professor)])
def dashboard():
    painel = regras.montar_dashboard(db.todos_alunos_resumo(), db.medias_por_aluno(), db.percentuais_por_aluno())
    painel["total_disciplinas"] = db.contar_disciplinas()
    return painel
