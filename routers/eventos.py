from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status

import auth
import db
import regras
from schemas import EventoAtualizacao, EventoEntrada, EventoSaida

router = APIRouter(tags=["eventos"])
escola = [Depends(auth.exige_escola)]


def conferir_evento(evento):
    # Normaliza o conjunto final do evento e confere tudo; os textos de 422 são strings no detail.
    evento["titulo"] = evento["titulo"].strip()
    if evento["fim"] == evento["data"]:
        evento["fim"] = None
    if evento["todas_turmas"]:
        evento["turma_ids"] = []
    mensagem = regras.validar_evento(evento, db.semestre_ativo())
    if mensagem is None and not evento["todas_turmas"] and not db.turmas_existem(evento["turma_ids"]):
        mensagem = "turma_ids com turma inexistente"
    if mensagem is None and evento["disciplina_id"] is not None and not db.disciplina_existe(evento["disciplina_id"]):
        mensagem = "disciplina_id inexistente"
    if mensagem is not None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=mensagem)
    return evento


@router.get("/eventos", response_model=List[EventoSaida])
def listar_eventos(de: Optional[date] = None, ate: Optional[date] = None, usuario=Depends(auth.usuario_atual)):
    return db.listar_eventos(usuario, de, ate)


@router.post("/eventos", response_model=EventoSaida, status_code=status.HTTP_201_CREATED, dependencies=escola)
def criar_evento(dados: EventoEntrada):
    return db.salvar_evento(conferir_evento(dados.model_dump()))


@router.patch("/eventos/{evento_id}", response_model=EventoSaida, dependencies=escola)
def atualizar_evento(evento_id: int, dados: EventoAtualizacao):
    atual = db.buscar_evento(evento_id)
    if atual is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evento não encontrado")
    # O conjunto resultante (o evento de hoje + o que veio no PATCH) é revalidado inteiro.
    conjunto = {**atual, **dados.model_dump(exclude_unset=True)}
    return db.salvar_evento(conferir_evento(conjunto), evento_id)


@router.delete("/eventos/{evento_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=escola)
def excluir_evento(evento_id: int):
    if not db.excluir_evento(evento_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evento não encontrado")
