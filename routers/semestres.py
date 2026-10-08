from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from psycopg2.errors import UniqueViolation

import auth
import db
import regras
from schemas import GradeEntrada, GradeItem, GradeSaida, SemestreEntrada, SemestreSaida

router = APIRouter(tags=["semestres"])
professor = [Depends(auth.exige_escola)]


def exigir_semestre_aberto(disciplina_id):
    disciplina = db.buscar_disciplina(disciplina_id)
    if disciplina is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")
    semestre = db.buscar_semestre(disciplina["semestre_id"])
    if semestre is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A disciplina não tem semestre.")
    if semestre["encerrado_em"] is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Semestre encerrado")
    return semestre


def choque_da_grade(disciplina, itens):
    # Confere a grade candidata da disciplina: ocupações e grade do professor, turma e sala.
    professor = db.buscar_usuario(disciplina["professor_id"]) if disciplina["professor_id"] is not None else None
    ocupacoes = db.listar_ocupacoes(professor["id"]) if professor is not None else []
    outras = db.grades_do_semestre(disciplina["semestre_id"], disciplina["id"])
    choque = regras.choque_grade(itens, ocupacoes, outras, professor, disciplina)
    if choque is not None:
        return choque
    semestre = db.buscar_semestre(disciplina["semestre_id"])
    protegidas = set()
    for aula in db.aulas_das_disciplinas([disciplina["id"]]):
        if aula["origem"] == "extra" or aula["status"] == "cancelada" or aula["remarcada_de"] is not None or aula["chamada_feita"]:
            protegidas.add(aula["data"])
            if aula["remarcada_de"] is not None:
                protegidas.add(aula["remarcada_de"])
    for aula in db.aulas_futuras_do_semestre(disciplina["semestre_id"]):
        if (aula["disciplina_id"] == disciplina["id"] or aula["hora_inicio"] is None
                or aula["hora_fim"] is None or aula["data"] in protegidas
                or not semestre["inicio"] <= aula["data"] <= semestre["fim"]):
            continue
        choque = regras.choque_grade(itens, [], [aula], professor, disciplina)
        if choque is not None:
            return choque
    return None


@router.post(
    "/semestres", response_model=SemestreSaida,
    status_code=status.HTTP_201_CREATED, dependencies=professor,
)
def criar_semestre(dados: SemestreEntrada):
    try:
        return db.inserir_semestre(dados.nome, dados.inicio, dados.fim)
    except UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe um semestre ativo")


@router.get("/semestres", response_model=List[SemestreSaida], dependencies=professor)
def listar_semestres():
    return db.listar_semestres()


@router.get("/semestres/atual", response_model=SemestreSaida, dependencies=[Depends(auth.usuario_atual)])
def semestre_atual():
    ativo = db.semestre_ativo()
    if ativo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Semestre ativo não encontrado")
    return ativo


@router.post("/semestres/{semestre_id}/encerrar", response_model=SemestreSaida, dependencies=professor)
def encerrar_semestre(semestre_id: int):
    if db.buscar_semestre(semestre_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Semestre não encontrado")
    encerrado = db.encerrar_semestre(semestre_id)
    if encerrado is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Semestre encerrado")
    return encerrado


@router.get("/semestres/{semestre_id}/resumo", dependencies=professor)
def resumo_semestre(semestre_id: int):
    if db.buscar_semestre(semestre_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Semestre não encontrado")
    disciplinas = {}
    regra = db.buscar_regra_avaliacao()
    for linha in db.linhas_resumo_semestre(semestre_id):
        resumo = disciplinas.setdefault(linha["d_id"], {
            "disciplina": {"id": linha["d_id"], "nome": linha["d_nome"], "carga_horaria": linha["carga_horaria"]},
            "total_alunos": 0, "medias": [], "percentuais": [], "aprovados": 0, "reprovados": 0,
        })
        if linha["aluno_id"] is not None:
            percentual = regras.percentual(linha["presentes"], linha["aulas"])
            resumo["total_alunos"] += 1
            resumo["medias"].append(linha["media"])
            resumo["percentuais"].append(percentual)
            aprovado = regras.aprovado(linha["media"], percentual, regra)
            if aprovado is True:
                resumo["aprovados"] += 1
            elif aprovado is False:
                resumo["reprovados"] += 1
    for resumo in disciplinas.values():
        resumo["media_turma"] = regras.media_simples(resumo.pop("medias"))
        resumo["frequencia_media"] = regras.media_simples(resumo.pop("percentuais"))
    return list(disciplinas.values())


@router.put("/disciplinas/{disciplina_id}/grade", response_model=GradeSaida, dependencies=professor)
def salvar_grade(disciplina_id: int, dados: GradeEntrada):
    exigir_semestre_aberto(disciplina_id)
    disciplina = db.buscar_disciplina(disciplina_id)
    itens = [item.model_dump() for item in dados.itens]
    dias = [item["dia_semana"] for item in itens]
    if len(dias) != len(set(dias)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Uma disciplina só pode ter uma aula por dia na grade.")
    for sala_id in {item["sala_id"] for item in itens if item["sala_id"] is not None}:
        if not db.sala_existe(sala_id):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="sala_id não encontrada")
    invalido = regras.horario_da_grade_invalido(itens)
    if invalido is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=invalido)
    choque = choque_da_grade(disciplina, itens)
    if choque is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=choque)
    aulas_geradas = db.salvar_grade(disciplina_id, itens)
    return {"itens": db.listar_grade(disciplina_id), "aulas_geradas": aulas_geradas}


@router.get("/disciplinas/{disciplina_id}/grade", response_model=List[GradeItem])
def listar_grade(disciplina_id: int, usuario=Depends(auth.usuario_atual)):
    if db.buscar_disciplina(disciplina_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Disciplina não encontrada")
    if usuario["perfil"] == "aluno":
        if not db.aluno_matriculado(usuario["aluno_id"], disciplina_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sem permissão para esta disciplina")
    else:
        auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    return db.listar_grade(disciplina_id)
