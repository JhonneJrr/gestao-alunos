"""
CAMADA DE ROTAS (main.py)  —  ESQUELETO, implemente você mesmo
==============================================================

É o "cardápio" da API: cada rota é um endpoint. Mantenha as rotas FINAS —
elas só devem:
  1. receber/validar a entrada (via schemas do Pydantic);
  2. chamar UMA função do db.py;
  3. traduzir o resultado em resposta HTTP (status code + corpo).

Nenhuma regra de negócio ou SQL mora aqui.

Depois de implementar, rode (com o venv ativado e o PostgreSQL no ar):
    uvicorn main:app --reload
E explore em: http://127.0.0.1:8000/docs
"""

import os
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from psycopg2.errors import UniqueViolation

import auth
import db
import regras
from routers import auth as rota_auth, avaliacoes as rota_avaliacoes, frequencia as rota_frequencia, avisos as rota_avisos, dashboard as rota_dashboard
from routers import semestres as rota_semestres
from routers import agenda as rota_agenda
from routers import professores as rota_professores
from routers import portal as rota_portal
from routers import ia as rota_ia
from routers import turmas_salas as rota_turmas_salas
from routers import eventos as rota_eventos
from routers import pedidos as rota_pedidos
from routers import regra as rota_regra
from routers.semestres import choque_da_grade, exigir_semestre_aberto
from routers.pedidos import conferir_data
from schemas import AlunoEntrada, AlunoAtualizacao, AlunoSaida, AlunoCriacaoSaida, AlunoAtualizacaoSaida, DisciplinaEntrada, DisciplinaAtualizacao, DisciplinaSaida, Pagina, SenhaProvisoriaSaida

app = FastAPI(title="Gestão de Alunos")

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(rota_auth.router)
app.include_router(rota_avaliacoes.router)
app.include_router(rota_frequencia.router)
app.include_router(rota_avisos.router)
app.include_router(rota_dashboard.router)
app.include_router(rota_semestres.router)
app.include_router(rota_agenda.router)
app.include_router(rota_professores.router)
app.include_router(rota_portal.router)
app.include_router(rota_ia.router)
app.include_router(rota_turmas_salas.router)
app.include_router(rota_eventos.router)
app.include_router(rota_pedidos.router)
app.include_router(rota_regra.router)

professor = [Depends(auth.exige_escola)]
equipe = [Depends(auth.exige_equipe)]


@app.on_event("startup")
def ao_iniciar():
    db.criar_tabelas()


@app.get("/")
def raiz():
    return {"mensagem": "API de Gestão de Alunos. Veja /docs para os endpoints."}


# ========================= ALUNOS =========================

@app.post("/alunos", response_model=AlunoCriacaoSaida, response_model_exclude_unset=True, status_code=status.HTTP_201_CREATED, dependencies=professor)
def criar_aluno(aluno: AlunoEntrada):
    validar_turma_e_sala(aluno.turma_id, None)
    senha = auth.gerar_senha_provisoria() if aluno.email is not None else None
    try:
        criado = db.inserir_aluno(
            aluno.nome, aluno.idade, aluno.matricula, aluno.media,
            aluno.email, auth.gerar_hash(senha) if senha is not None else None,
            turma_id=aluno.turma_id,
        )
    except UniqueViolation as erro:
        if erro.diag.constraint_name == "usuarios_email_key":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail já cadastrado")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Matrícula já cadastrada")
    if senha is not None:
        criado["senha_provisoria_texto"] = senha
    return criado


@app.post("/alunos/{aluno_id}/redefinir-senha", response_model=SenhaProvisoriaSaida, dependencies=professor)
def redefinir_senha_aluno(aluno_id: int):
    senha = auth.gerar_senha_provisoria()
    if db.redefinir_senha_aluno(aluno_id, auth.gerar_hash(senha)) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno sem login")
    return {"senha_provisoria_texto": senha}


@app.get("/alunos", response_model=Pagina[AlunoSaida])
def listar_alunos(
    idade_minima: Optional[int] = None,
    media_minima: Optional[float] = None,
    q: Optional[str] = None,
    pagina: int = Query(1, ge=1),
    tamanho: int = Query(10, ge=1, le=100),
    usuario=Depends(auth.exige_equipe),
):
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    return db.listar_alunos(idade_minima, media_minima, q, pagina, tamanho, professor_id=professor_id)


@app.get("/alunos/{aluno_id}", response_model=AlunoSaida)
def buscar_aluno(aluno_id: int, usuario=Depends(auth.pode_ver_aluno)):
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    aluno = db.buscar_aluno(aluno_id, professor_id=professor_id)
    if aluno is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
    return aluno


@app.patch("/alunos/{aluno_id}", response_model=AlunoAtualizacaoSaida, response_model_exclude_unset=True, dependencies=professor)
def atualizar_aluno(aluno_id: int, aluno: AlunoAtualizacao):
    campos = aluno.model_dump(exclude_unset=True)
    if not campos:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Informe ao menos um campo")
    if "email" in campos and campos["email"] is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Informe um e-mail valido.")
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")

    validar_turma_e_sala(aluno.turma_id, None)
    email = campos.pop("email", None)
    senha = None
    if email is not None:
        email = email.lower()
        usuarios = db.emails_dos_alunos([aluno_id])
        if usuarios and usuarios[0]["email"] == email:
            email = None
        else:
            senha = auth.gerar_senha_provisoria()
    try:
        atualizado = db.atualizar_aluno(
            aluno_id, email=email, senha_hash=auth.gerar_hash(senha) if senha is not None else None, **campos,
        )
    except UniqueViolation as erro:
        if erro.diag.constraint_name == "usuarios_email_key":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail já cadastrado")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Matrícula já cadastrada")
    except ValueError as erro:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(erro))
    if senha is not None:
        atualizado["senha_provisoria_texto"] = senha
    return atualizado


@app.delete("/alunos/{aluno_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def excluir_aluno(aluno_id: int):
    historico = db.historico_do_aluno(aluno_id)
    if historico["tem_historico"]:
        mensagem = "O aluno tem notas ou presenças lançadas e não pode ser excluído."
        if historico["encerrado"]:
            mensagem = "Aluno tem historico em semestre encerrado"
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=mensagem)
    excluido = db.excluir_aluno(aluno_id)
    if not excluido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")


# ========================= DISCIPLINAS (Desafio 2) =========================

def validar_professor(professor_id):
    usuario = db.buscar_usuario(professor_id)
    if usuario is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Professor não encontrado")
    if usuario["perfil"] != "professor":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Usuário não é professor")


def validar_turma_e_sala(turma_id, sala_id):
    if turma_id is not None and not db.turma_existe(turma_id):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="turma_id não encontrada")
    if sala_id is not None and not db.sala_existe(sala_id):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="sala_id não encontrada")


@app.post("/disciplinas", response_model=DisciplinaSaida, status_code=status.HTTP_201_CREATED, dependencies=professor)
def criar_disciplina(disciplina: DisciplinaEntrada):
    if disciplina.professor_id is not None:
        validar_professor(disciplina.professor_id)
    validar_turma_e_sala(disciplina.turma_id, disciplina.sala_id)
    try:
        criada = db.inserir_disciplina(
            disciplina.nome, disciplina.carga_horaria, disciplina.professor_id,
            disciplina.turma_id, disciplina.sala_id,
        )
        db.sincronizar_avaliacoes(criada["id"])
        return criada
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Disciplina já cadastrada")
    except ValueError as erro:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(erro))


@app.get("/disciplinas", response_model=Pagina[DisciplinaSaida])
def listar_disciplinas(q: Optional[str] = None, pagina: int = Query(1, ge=1), tamanho: int = Query(10, ge=1, le=100), usuario=Depends(auth.usuario_atual)):
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    aluno_id = usuario["aluno_id"] if usuario["perfil"] == "aluno" else None
    return db.listar_disciplinas(q, pagina, tamanho, professor_id=professor_id, aluno_id=aluno_id)


@app.get("/disciplinas/{disciplina_id}/alunos", response_model=List[AlunoSaida])
def alunos_da_disciplina(disciplina_id: int, usuario=Depends(auth.exige_equipe)):
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    return db.alunos_da_disciplina(disciplina_id, professor_id=professor_id)


@app.patch("/disciplinas/{disciplina_id}", response_model=DisciplinaSaida, dependencies=professor)
def atualizar_disciplina(disciplina_id: int, disciplina: DisciplinaAtualizacao):
    semestre = exigir_semestre_aberto(disciplina_id)
    validar_turma_e_sala(disciplina.turma_id, disciplina.sala_id)
    if disciplina.professor_id is not None:
        validar_professor(disciplina.professor_id)
    campos = disciplina.model_dump(exclude_unset=True)
    atual = db.buscar_disciplina(disciplina_id)
    novos = {**atual, **{c: campos[c] for c in ("professor_id", "turma_id", "sala_id") if c in campos}}
    if any(novos[c] != atual[c] for c in ("professor_id", "turma_id", "sala_id")):
        choque = choque_da_grade(novos, db.listar_grade(disciplina_id))
        if choque is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=choque)
        for aula in db.aulas_futuras_do_semestre(semestre["id"], disciplina_id=disciplina_id):
            # Aula da grade segue a grade (ja conferida acima); so extras e remarcadas sao revalidadas.
            if aula["origem"] != "extra" and aula["remarcada_de"] is None:
                continue
            sala_id = aula["sala_pedido_id"] if aula["sala_pedido_id"] is not None else aula["sala_grade_id"]
            if sala_id is None or novos["sala_id"] != atual["sala_id"]:
                sala_id = novos["sala_id"]
            choque = conferir_data(novos, aula["data"], aula["hora_inicio"], aula["hora_fim"], sala_id, semestre, aula["id"])
            if choque is not None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=choque)
    try:
        return db.atualizar_disciplina(disciplina_id, **campos)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Disciplina já cadastrada")


@app.delete("/disciplinas/{disciplina_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def excluir_disciplina(disciplina_id: int):
    if db.disciplina_tem_historico(disciplina_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="A disciplina tem notas ou chamadas lançadas e não pode ser excluída.")
    exigir_semestre_aberto(disciplina_id)
    excluido = db.excluir_disciplina(disciplina_id)
    if not excluido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")


# ========================= MATRÍCULAS (Desafio 3) =========================

@app.post("/alunos/{aluno_id}/matricular/{disciplina_id}", status_code=status.HTTP_201_CREATED, dependencies=professor)
def matricular(aluno_id: int, disciplina_id: int):
    aluno = db.buscar_aluno(aluno_id)
    if aluno is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")
    semestre = exigir_semestre_aberto(disciplina_id)
    if db.aluno_matriculado(aluno_id, disciplina_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="O aluno já está matriculado nessa disciplina.")
    choque = regras.choque_do_aluno(
        db.listar_grade(disciplina_id), db.grades_do_aluno(aluno_id, semestre["id"], disciplina_id), aluno["nome"],
    )
    if choque is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=choque)

    db.matricular(aluno_id, disciplina_id)
    return {"mensagem": "Matrícula realizada"}


@app.delete("/alunos/{aluno_id}/matricular/{disciplina_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def desmatricular(aluno_id: int, disciplina_id: int):
    exigir_semestre_aberto(disciplina_id)
    try:
        excluido = db.desmatricular(aluno_id, disciplina_id)
    except ValueError as erro:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(erro))
    if not excluido:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não matriculado")


@app.get("/alunos/{aluno_id}/disciplinas", response_model=List[DisciplinaSaida])
def disciplinas_do_aluno(aluno_id: int, usuario=Depends(auth.pode_ver_aluno)):
    if db.buscar_aluno(aluno_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aluno não encontrado")

    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    return db.disciplinas_do_aluno(aluno_id, professor_id=professor_id)
