from fastapi import APIRouter, Depends, HTTPException, status
from psycopg2.errors import ForeignKeyViolation, UniqueViolation

import auth
import db
from schemas import LoginEntrada, TokenSaida, TrocaSenhaEntrada, UsuarioEntrada, UsuarioSaida

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=TokenSaida)
def login(dados: LoginEntrada):
    usuario = db.buscar_usuario_por_email(dados.email)
    if usuario is None or not auth.senha_confere(dados.senha, usuario["senha_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="E-mail ou senha incorretos")
    return {
        "access_token": auth.criar_token(usuario),
        "token_type": "bearer",
        "perfil": usuario["perfil"],
        "aluno_id": usuario["aluno_id"],
    }


@router.get("/auth/me", response_model=UsuarioSaida)
def quem_sou_eu(usuario=Depends(auth.usuario_atual)):
    if usuario["perfil"] == "aluno" and usuario["aluno_id"] is not None:
        return {**usuario, "nome": db.buscar_aluno(usuario["aluno_id"])["nome"]}
    return usuario


@router.post("/auth/trocar-senha")
def trocar_senha(dados: TrocaSenhaEntrada, usuario=Depends(auth.usuario_atual)):
    if not auth.senha_confere(dados.senha_atual, usuario["senha_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Senha atual incorreta")
    db.trocar_senha(usuario["id"], auth.gerar_hash(dados.senha_nova))
    return {"mensagem": "Senha alterada"}


@router.post(
    "/usuarios", response_model=UsuarioSaida, status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth.exige_escola)],
)
def criar_usuario(dados: UsuarioEntrada):
    if dados.perfil == "aluno" and dados.aluno_id is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Usuário aluno precisa de aluno_id")
    if dados.perfil != "aluno" and dados.aluno_id is not None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Somente usuário aluno pode ter aluno_id")
    try:
        return db.inserir_usuario(dados.email, auth.gerar_hash(dados.senha), dados.perfil, dados.aluno_id)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail ou aluno já possuem login")
    except ForeignKeyViolation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
