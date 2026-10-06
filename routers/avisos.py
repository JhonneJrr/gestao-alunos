from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

import auth
import db
from schemas import AvisoEntrada, AvisoAtualizacao, AvisoSaida, Pagina

router = APIRouter(tags=["avisos"])


@router.get("/avisos", response_model=Pagina[AvisoSaida], dependencies=[Depends(auth.usuario_atual)])
def listar_avisos(q: Optional[str] = None, pagina: int = Query(1, ge=1), tamanho: int = Query(10, ge=1, le=100)):
    return db.listar_avisos(q, pagina, tamanho)


@router.post("/avisos", response_model=AvisoSaida, status_code=status.HTTP_201_CREATED, dependencies=[Depends(auth.exige_professor)])
def criar_aviso(dados: AvisoEntrada):
    return db.inserir_aviso(dados.titulo, dados.mensagem, dados.data)


@router.patch("/avisos/{aviso_id}", response_model=AvisoSaida, dependencies=[Depends(auth.exige_professor)])
def atualizar_aviso(aviso_id: int, dados: AvisoAtualizacao):
    aviso = db.atualizar_aviso(aviso_id, **dados.model_dump(exclude_unset=True))
    if aviso is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aviso não encontrado")
    return aviso


@router.delete("/avisos/{aviso_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(auth.exige_professor)])
def excluir_aviso(aviso_id: int):
    if not db.excluir_aviso(aviso_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aviso não encontrado")
