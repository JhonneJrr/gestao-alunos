from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

import auth
import db
from routers.semestres import exigir_semestre_aberto
from schemas import AvisoEntrada, AvisoAtualizacao, AvisoSaida, Pagina

router = APIRouter(tags=["avisos"])


@router.get("/avisos", response_model=Pagina[AvisoSaida])
def listar_avisos(q: Optional[str] = None, pagina: int = Query(1, ge=1), tamanho: int = Query(10, ge=1, le=100), usuario=Depends(auth.usuario_atual)):
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    aluno_id = usuario["aluno_id"] if usuario["perfil"] == "aluno" else None
    return db.listar_avisos(q, pagina, tamanho, professor_id, aluno_id)


@router.post("/avisos", response_model=AvisoSaida, status_code=status.HTTP_201_CREATED)
def criar_aviso(dados: AvisoEntrada, usuario=Depends(auth.exige_equipe)):
    if usuario["perfil"] == "professor" and dados.disciplina_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão para esta disciplina")
    if dados.disciplina_id is not None:
        auth.exigir_professor_da_disciplina(dados.disciplina_id, usuario)
        exigir_semestre_aberto(dados.disciplina_id)
    return db.inserir_aviso(dados.titulo, dados.mensagem, dados.data, dados.disciplina_id, usuario["id"])


@router.patch("/avisos/{aviso_id}", response_model=AvisoSaida)
def atualizar_aviso(aviso_id: int, dados: AvisoAtualizacao, usuario=Depends(auth.exige_equipe)):
    aviso = db.buscar_aviso(aviso_id)
    if aviso is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aviso não encontrado")
    if usuario["perfil"] == "professor" and aviso["autor_id"] != usuario["id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão")
    if aviso["disciplina_id"] is not None:
        exigir_semestre_aberto(aviso["disciplina_id"])
    aviso = db.atualizar_aviso(aviso_id, **dados.model_dump(exclude_unset=True))
    if aviso is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aviso não encontrado")
    return aviso


@router.delete("/avisos/{aviso_id}", status_code=status.HTTP_204_NO_CONTENT)
def excluir_aviso(aviso_id: int, usuario=Depends(auth.exige_equipe)):
    aviso = db.buscar_aviso(aviso_id)
    if aviso is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aviso não encontrado")
    if usuario["perfil"] == "professor" and aviso["autor_id"] != usuario["id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão")
    if aviso["disciplina_id"] is not None:
        exigir_semestre_aberto(aviso["disciplina_id"])
    if not db.excluir_aviso(aviso_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aviso não encontrado")
