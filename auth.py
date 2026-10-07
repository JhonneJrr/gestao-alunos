"""AUTENTICACAO: senha com bcrypt, token JWT e as 'portas' (dependencias) das rotas."""

import datetime
import os
import secrets

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import db

esquema = HTTPBearer(auto_error=False)  # auto_error=False: quem responde 401 somos nos


def gerar_senha_provisoria():
    caracteres = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(caracteres) for _ in range(8))


def gerar_hash(senha):
    return bcrypt.hashpw(senha.encode(), bcrypt.gensalt()).decode()


def senha_confere(senha, senha_hash):
    if len(senha.encode()) > 72:
        return False
    return bcrypt.checkpw(senha.encode(), senha_hash.encode())


def criar_token(usuario):
    validade = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)
    return jwt.encode({"sub": str(usuario["id"]), "exp": validade}, os.environ["SECRET_KEY"], algorithm="HS256")


def _nao_autenticado():
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Não autenticado",
        headers={"WWW-Authenticate": "Bearer"},
    )


def usuario_atual(credenciais: HTTPAuthorizationCredentials = Depends(esquema)):
    if credenciais is None:
        raise _nao_autenticado()
    try:
        dados = jwt.decode(credenciais.credentials, os.environ["SECRET_KEY"], algorithms=["HS256"])
        usuario = db.buscar_usuario(int(dados["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        raise _nao_autenticado()
    if usuario is None:
        raise _nao_autenticado()
    return usuario


def exige_escola(usuario=Depends(usuario_atual)):
    if usuario["perfil"] != "escola":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão")
    return usuario


def exige_professor(usuario=Depends(usuario_atual)):
    if usuario["perfil"] != "professor":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão")
    return usuario


def exige_equipe(usuario=Depends(usuario_atual)):
    if usuario["perfil"] not in ("escola", "professor"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão")
    return usuario


def exigir_professor_da_disciplina(disciplina_id, usuario):
    if db.buscar_disciplina(disciplina_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")
    if usuario["perfil"] == "escola":
        return usuario
    if usuario["perfil"] == "professor" and db.professor_da_disciplina(disciplina_id) == usuario["id"]:
        return usuario
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão para esta disciplina")


def pode_ver_aluno(aluno_id: int, usuario=Depends(usuario_atual)):
    if usuario["perfil"] == "escola" or (usuario["perfil"] == "aluno" and usuario["aluno_id"] == aluno_id):
        return usuario
    if usuario["perfil"] == "professor":
        if db.buscar_aluno(aluno_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
        if any(disciplina["professor_id"] == usuario["id"] for disciplina in db.disciplinas_do_aluno(aluno_id)):
            return usuario
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão")
