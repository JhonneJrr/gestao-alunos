from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg2.errors import ForeignKeyViolation, UniqueViolation

import auth
import db
import regras
from schemas import OcupacaoItem, OcupacoesEntrada, ProfessorCriacaoSaida, ProfessorEntrada, ProfessorSaida, SenhaProvisoriaSaida

router = APIRouter(tags=["professores"])
escola = [Depends(auth.exige_escola)]


@router.post("/professores", response_model=ProfessorCriacaoSaida, status_code=status.HTTP_201_CREATED, dependencies=escola)
def criar_professor(dados: ProfessorEntrada):
    senha = auth.gerar_senha_provisoria()
    try:
        criado = db.inserir_usuario(
            dados.email, auth.gerar_hash(senha), "professor", None,
            nome=dados.nome, senha_provisoria=True,
        )
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail já cadastrado")
    criado["senha_provisoria_texto"] = senha
    return criado


@router.get("/professores", response_model=List[ProfessorSaida], dependencies=escola)
def listar_professores():
    return db.listar_professores()


@router.delete("/professores/{professor_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=escola)
def excluir_professor(professor_id: int):
    try:
        if not db.excluir_professor(professor_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Professor não encontrado")
    except ValueError as erro:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(erro))
    except ForeignKeyViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Professor tem pedidos de aula ou avisos; não é possível excluir.")


def buscar_professor(professor_id):
    professor = db.buscar_usuario(professor_id)
    if professor is None or professor["perfil"] != "professor":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Professor não encontrado")
    return professor


@router.get("/professores/{professor_id}/ocupacoes", response_model=List[OcupacaoItem])
def listar_ocupacoes(professor_id: int, usuario=Depends(auth.usuario_atual)):
    if usuario["perfil"] == "aluno" or (usuario["perfil"] == "professor" and usuario["id"] != professor_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão")
    buscar_professor(professor_id)
    return db.listar_ocupacoes(professor_id)


@router.put("/professores/{professor_id}/ocupacoes", response_model=List[OcupacaoItem], dependencies=escola)
def salvar_ocupacoes(professor_id: int, dados: OcupacoesEntrada):
    professor = buscar_professor(professor_id)
    itens = [item.model_dump() for item in dados.itens]
    semestre = db.semestre_ativo()
    if semestre is not None:
        choque = regras.choque_grade(
            itens, [], db.grades_do_professor(professor_id, semestre["id"]), professor,
        )
        if choque is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=choque)
    concretas = [a for a in db.aulas_futuras_do_semestre(None, professor_id=professor_id)
                 if a["hora_inicio"] is not None and a["hora_fim"] is not None]
    choque = regras.choque_grade(itens, [], concretas, professor)
    if choque is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=choque)
    return db.salvar_ocupacoes(professor_id, itens)


@router.post("/professores/{professor_id}/redefinir-senha", response_model=SenhaProvisoriaSaida, dependencies=escola)
def redefinir_senha_professor(professor_id: int):
    senha = auth.gerar_senha_provisoria()
    if db.redefinir_senha_professor(professor_id, auth.gerar_hash(senha)) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Professor não encontrado")
    return {"senha_provisoria_texto": senha}
