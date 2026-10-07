from datetime import date
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg2.errors import UniqueViolation

import auth
import db
import regras
from routers.semestres import exigir_semestre_aberto
from schemas import PedidoEntrada, PedidoRecusaEntrada, PedidoSaida, PedidoSugestaoEntrada

router = APIRouter(tags=["pedidos de aula"])
escola = [Depends(auth.exige_escola)]
JA_RESPONDIDO = "Este pedido já foi respondido."
SEM_SUGESTAO = "Este pedido não tem sugestão da escola."


def conferir_data(disciplina, data, hora_inicio, hora_fim, sala_id, semestre, ignorar_aula_id=None):
    # Conferência de data usada pelos pedidos de aula extra e pela remarcação de aula (PATCH /aulas/{id}).
    professor = db.buscar_usuario(disciplina["professor_id"]) if disciplina["professor_id"] is not None else None
    ocupacoes = db.listar_ocupacoes(professor["id"]) if professor is not None else []
    return regras.conferir_data_extra(
        data, hora_inicio, hora_fim, disciplina, sala_id, professor, semestre,
        db.feriados_do_dia(data), ocupacoes, db.aulas_do_dia_no_semestre(data, semestre["id"]), ignorar_aula_id,
    )


def buscar_pedido_ou_404(pedido_id):
    pedido = db.buscar_pedido(pedido_id)
    if pedido is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido não encontrado")
    return pedido


def exigir_sala(sala_id):
    if sala_id is not None and not db.sala_existe(sala_id):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="sala_id não encontrada")


def exigir_professor_dono(pedido, usuario):
    if pedido["professor_id"] != usuario["id"] or db.professor_da_disciplina(pedido["disciplina_id"]) != usuario["id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão")


def conferir_ou_409(pedido, data, hora_inicio, hora_fim, sala_id, prefixo=""):
    # Refaz a conferência de data de um pedido que já existe; com choque, 409 e nada muda.
    disciplina = db.buscar_disciplina(pedido["disciplina_id"])
    semestre = exigir_semestre_aberto(pedido["disciplina_id"])
    if sala_id is None:
        sala_id = disciplina["sala_id"]
    mensagem = conferir_data(disciplina, data, hora_inicio, hora_fim, sala_id, semestre)
    if mensagem is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=prefixo + mensagem)


@router.get("/pedidos", response_model=List[PedidoSaida])
def listar_pedidos(usuario=Depends(auth.usuario_atual)):
    return db.listar_pedidos(usuario)


@router.post("/pedidos", response_model=PedidoSaida, status_code=status.HTTP_201_CREATED)
def criar_pedido(dados: PedidoEntrada, usuario=Depends(auth.exige_professor)):
    disciplina = db.buscar_disciplina(dados.disciplina_id)
    if disciplina is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")
    if disciplina["professor_id"] != usuario["id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão para esta disciplina")
    semestre = exigir_semestre_aberto(dados.disciplina_id)
    if dados.data < date.today():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Não dá para pedir aula em data que já passou.")
    motivo = dados.motivo.strip()
    if not motivo:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Explique o motivo da aula extra.")
    exigir_sala(dados.sala_id)
    sala_id = dados.sala_id if dados.sala_id is not None else disciplina["sala_id"]
    mensagem = conferir_data(disciplina, dados.data, dados.hora_inicio, dados.hora_fim, sala_id, semestre)
    if mensagem is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=mensagem)
    return db.inserir_pedido(
        usuario["id"], dados.disciplina_id, dados.data, dados.hora_inicio, dados.hora_fim, sala_id, motivo,
    )


@router.post("/pedidos/{pedido_id}/aprovar", response_model=PedidoSaida, dependencies=escola)
def aprovar_pedido(pedido_id: int):
    pedido = buscar_pedido_ou_404(pedido_id)
    if pedido["status"] != "pendente":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=JA_RESPONDIDO)
    conferir_ou_409(pedido, pedido["data"], pedido["hora_inicio"], pedido["hora_fim"], pedido["sala_id"])
    try:
        aprovado = db.aprovar_pedido(pedido_id, "pendente")
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe aula nessa data")
    if aprovado is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=JA_RESPONDIDO)
    return aprovado


@router.post("/pedidos/{pedido_id}/recusar", response_model=PedidoSaida, dependencies=escola)
def recusar_pedido(pedido_id: int, dados: PedidoRecusaEntrada):
    pedido = buscar_pedido_ou_404(pedido_id)
    exigir_semestre_aberto(pedido["disciplina_id"])
    motivo = dados.motivo.strip()
    if not motivo:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Escreva o motivo da recusa. O professor vai ver.",
        )
    if pedido["status"] != "pendente":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=JA_RESPONDIDO)
    recusado = db.responder_pedido(pedido_id, "pendente", "recusada", resposta=motivo)
    if recusado is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=JA_RESPONDIDO)
    return recusado


@router.post("/pedidos/{pedido_id}/sugerir", response_model=PedidoSaida, dependencies=escola)
def sugerir_pedido(pedido_id: int, dados: PedidoSugestaoEntrada):
    pedido = buscar_pedido_ou_404(pedido_id)
    exigir_sala(dados.sala_id)
    if pedido["status"] != "pendente":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=JA_RESPONDIDO)
    conferir_ou_409(
        pedido, dados.data, dados.hora_inicio, dados.hora_fim, dados.sala_id, "Esse horário também tem choque. ",
    )
    sugerido = db.responder_pedido(
        pedido_id, "pendente", "sugestao", sug_data=dados.data, sug_hora_inicio=dados.hora_inicio,
        sug_hora_fim=dados.hora_fim, sug_sala_id=dados.sala_id,
    )
    if sugerido is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=JA_RESPONDIDO)
    return sugerido


@router.post("/pedidos/{pedido_id}/aceitar-sugestao", response_model=PedidoSaida)
def aceitar_sugestao(pedido_id: int, usuario=Depends(auth.exige_professor)):
    pedido = buscar_pedido_ou_404(pedido_id)
    exigir_professor_dono(pedido, usuario)
    if pedido["status"] != "sugestao":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=SEM_SUGESTAO)
    sugestao = pedido["sugestao"]
    conferir_ou_409(
        pedido, sugestao["data"], sugestao["hora_inicio"], sugestao["hora_fim"], sugestao["sala_id"],
        "A sugestão deixou de estar livre: ",
    )
    try:
        aprovado = db.aprovar_pedido(pedido_id, "sugestao", aceitar_sugestao=True)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe aula nessa data")
    if aprovado is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=SEM_SUGESTAO)
    return aprovado


@router.post("/pedidos/{pedido_id}/recusar-sugestao", response_model=PedidoSaida)
def recusar_sugestao(pedido_id: int, usuario=Depends(auth.exige_professor)):
    pedido = buscar_pedido_ou_404(pedido_id)
    exigir_professor_dono(pedido, usuario)
    exigir_semestre_aberto(pedido["disciplina_id"])
    if pedido["status"] != "sugestao":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=SEM_SUGESTAO)
    recusado = db.responder_pedido(
        pedido_id, "sugestao", "recusada", resposta="Você recusou a sugestão da escola.",
        sug_data=None, sug_hora_inicio=None, sug_hora_fim=None, sug_sala_id=None,
    )
    if recusado is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=SEM_SUGESTAO)
    return recusado
