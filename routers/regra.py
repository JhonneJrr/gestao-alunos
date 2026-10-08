from fastapi import APIRouter, Depends, HTTPException

import auth
import db
from schemas import RegraAvaliacao

router = APIRouter(tags=["regra de avaliação"])


@router.get("/regra-avaliacao", response_model=RegraAvaliacao)
def buscar_regra(usuario=Depends(auth.usuario_atual)):
    return db.buscar_regra_avaliacao()


@router.put("/regra-avaliacao", response_model=RegraAvaliacao)
def gravar_regra(dados: RegraAvaliacao, usuario=Depends(auth.exige_escola)):
    try:
        return db.gravar_regra_avaliacao(dados.model_dump(mode="json"))
    except ValueError as erro:
        raise HTTPException(status_code=409, detail=str(erro))
