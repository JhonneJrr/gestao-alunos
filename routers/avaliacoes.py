import csv
import io
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status

import auth
import db
import regras
from routers.semestres import exigir_semestre_aberto
from schemas import (
    AvaliacaoAtualizacao, AvaliacaoEntrada, AvaliacaoPendente, AvaliacaoSaida, BoletimDaMateria, NotaEntrada, PublicarAvaliacoesEntrada,
)

router = APIRouter(tags=["notas"])
professor = [Depends(auth.exige_equipe)]


def _nao_encontrado(texto):
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=texto)


def exigir_periodo_aberto(avaliacao):
    if avaliacao["periodo_id"] == "final":
        return
    regra = db.buscar_regra_avaliacao()
    if any(p["id"] == avaliacao["periodo_id"] and p["fechado"] for p in regra["periodos"]):
        raise HTTPException(status_code=409, detail="Período fechado pela escola: notas travadas.")


@router.post(
    "/disciplinas/{disciplina_id}/avaliacoes", response_model=AvaliacaoSaida,
    status_code=status.HTTP_201_CREATED, dependencies=professor,
)
def criar_avaliacao(disciplina_id: int, dados: AvaliacaoEntrada, usuario=Depends(auth.exige_equipe)):
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    exigir_semestre_aberto(disciplina_id)
    regra = db.buscar_regra_avaliacao()
    if dados.periodo_id not in {p["id"] for p in regra["periodos"]}:
        raise HTTPException(status_code=422, detail="Período não encontrado na regra de avaliação.")
    try:
        return db.criar_avaliacao_extra(disciplina_id, dados.nome, dados.periodo_id)
    except ValueError as erro:
        raise HTTPException(status_code=409, detail=str(erro))


@router.get(
    "/disciplinas/{disciplina_id}/avaliacoes", response_model=List[AvaliacaoSaida],
)
def listar_avaliacoes(disciplina_id: int, usuario=Depends(auth.usuario_atual)):
    disciplina = db.buscar_disciplina(disciplina_id)
    if disciplina is None:
        raise _nao_encontrado("Disciplina não encontrada")
    if usuario["perfil"] == "aluno":
        if not db.aluno_matriculado(usuario["aluno_id"], disciplina_id):
            raise HTTPException(status_code=403, detail="Sem permissão para esta disciplina")
    else:
        auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    semestre = db.buscar_semestre(disciplina["semestre_id"])
    if semestre is not None and semestre["encerrado_em"] is None:
        db.sincronizar_avaliacoes(disciplina_id)
    avaliacoes = db.listar_avaliacoes(disciplina_id)
    return [a for a in avaliacoes if a["publicada"]] if usuario["perfil"] == "aluno" else avaliacoes


@router.post("/disciplinas/{disciplina_id}/avaliacoes/publicar", dependencies=professor)
def publicar_avaliacoes(disciplina_id: int, dados: PublicarAvaliacoesEntrada = None, usuario=Depends(auth.exige_equipe)):
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    exigir_semestre_aberto(disciplina_id)
    return {"publicadas": db.publicar_avaliacoes(disciplina_id, dados.periodo_id if dados else None)}


@router.patch("/avaliacoes/{avaliacao_id}", response_model=AvaliacaoSaida, dependencies=professor)
def atualizar_avaliacao(avaliacao_id: int, dados: AvaliacaoAtualizacao, usuario=Depends(auth.exige_equipe)):
    avaliacao = db.buscar_avaliacao(avaliacao_id)
    if avaliacao is None:
        raise _nao_encontrado("Avaliação não encontrada")
    auth.exigir_professor_da_disciplina(avaliacao["disciplina_id"], usuario)
    exigir_semestre_aberto(avaliacao["disciplina_id"])
    try:
        return db.atualizar_avaliacao_extra(avaliacao_id, **dados.model_dump(exclude_unset=True))
    except ValueError as erro:
        raise HTTPException(status_code=409, detail=str(erro))


@router.delete("/avaliacoes/{avaliacao_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def excluir_avaliacao(avaliacao_id: int, usuario=Depends(auth.exige_equipe)):
    avaliacao = db.buscar_avaliacao(avaliacao_id)
    if avaliacao is None:
        raise _nao_encontrado("Avaliação não encontrada")
    auth.exigir_professor_da_disciplina(avaliacao["disciplina_id"], usuario)
    exigir_semestre_aberto(avaliacao["disciplina_id"])
    if avaliacao["tipo"] != "extra":
        raise HTTPException(status_code=409, detail="Só dá para excluir atividade extra.")
    if db.excluir_avaliacao(avaliacao_id) == 0:
        if db.buscar_avaliacao(avaliacao_id) is None:
            raise _nao_encontrado("Avaliação não encontrada")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Só dá para excluir atividade sem notas.",
        )


@router.put("/avaliacoes/{avaliacao_id}/notas/{aluno_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def lancar_nota(avaliacao_id: int, aluno_id: int, dados: NotaEntrada, usuario=Depends(auth.exige_equipe)):
    avaliacao = db.buscar_avaliacao(avaliacao_id)
    if avaliacao is None:
        raise _nao_encontrado("Avaliação não encontrada")
    auth.exigir_professor_da_disciplina(avaliacao["disciplina_id"], usuario)
    exigir_semestre_aberto(avaliacao["disciplina_id"])
    exigir_periodo_aberto(avaliacao)
    if db.buscar_aluno(aluno_id) is None:
        raise _nao_encontrado("Aluno não encontrado")
    if not db.aluno_matriculado(aluno_id, avaliacao["disciplina_id"]):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="O aluno não está matriculado nessa disciplina")
    db.lancar_nota(avaliacao_id, aluno_id, dados.valor)


@router.delete("/avaliacoes/{avaliacao_id}/notas/{aluno_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def apagar_nota(avaliacao_id: int, aluno_id: int, usuario=Depends(auth.exige_equipe)):
    avaliacao = db.buscar_avaliacao(avaliacao_id)
    if avaliacao is None:
        raise _nao_encontrado("Nota não encontrada")
    auth.exigir_professor_da_disciplina(avaliacao["disciplina_id"], usuario)
    exigir_semestre_aberto(avaliacao["disciplina_id"])
    exigir_periodo_aberto(avaliacao)
    if not db.apagar_nota(avaliacao_id, aluno_id):
        raise _nao_encontrado("Nota não encontrada")


@router.post("/disciplinas/{disciplina_id}/conselho/{aluno_id}", status_code=204)
def aprovar_conselho(disciplina_id: int, aluno_id: int, usuario=Depends(auth.exige_escola)):
    exigir_semestre_aberto(disciplina_id)
    if not db.buscar_regra_avaliacao()["conselho"]:
        raise HTTPException(status_code=409, detail="Conselho de classe desligado.")
    if not db.aluno_matriculado(aluno_id, disciplina_id):
        raise _nao_encontrado("Aluno não matriculado nessa disciplina")
    db.inserir_conselho(aluno_id, disciplina_id)


@router.delete("/disciplinas/{disciplina_id}/conselho/{aluno_id}", status_code=204)
def remover_conselho(disciplina_id: int, aluno_id: int, usuario=Depends(auth.exige_escola)):
    exigir_semestre_aberto(disciplina_id)
    db.excluir_conselho(aluno_id, disciplina_id)


@router.get("/alunos/{aluno_id}/boletim", response_model=List[BoletimDaMateria])
def boletim(aluno_id: int, usuario=Depends(auth.pode_ver_aluno)):
    if db.buscar_aluno(aluno_id) is None:
        raise _nao_encontrado("Aluno não encontrado")
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    frequencias = {
        l["d_id"]: regras.percentual(l["presentes"], l["aulas"])
        for l in db.linhas_frequencia_aluno(aluno_id, professor_id=professor_id)
    }
    conselho = [c["disciplina_id"] for c in db.listar_conselho(aluno_id=aluno_id, professor_id=professor_id)]
    return regras.montar_boletim(
        db.linhas_boletim(aluno_id, professor_id=professor_id), db.buscar_regra_avaliacao(),
        so_publicadas=usuario["perfil"] == "aluno", frequencias=frequencias, conselho=conselho,
    )


@router.get("/alunos/{aluno_id}/boletim.csv")
def boletim_csv(aluno_id: int, usuario=Depends(auth.pode_ver_aluno)):
    materias = boletim(aluno_id, usuario)
    arquivo = io.StringIO()
    escritor = csv.writer(arquivo, delimiter=";")
    escritor.writerow(["Disciplina", "Avaliação", "Peso", "Nota", "Média", "Parcial", "Situação"])
    for materia in materias:
        nome = materia["disciplina"]["nome"]
        parcial = "Sim" if materia["parcial"] else "Não"
        if not materia["notas"]:
            escritor.writerow([nome, "", "", "", materia["media"], parcial, materia["situacao"]])
        for nota in materia["notas"]:
            escritor.writerow([
                nome, nota["avaliacao"]["nome"], nota["avaliacao"]["peso"],
                nota["valor"], materia["media"], parcial, materia["situacao"],
            ])
    return Response(
        content=arquivo.getvalue().encode("utf-8-sig"), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="boletim-{aluno_id}.csv"'},
    )


@router.get("/avaliacoes/pendentes", response_model=List[AvaliacaoPendente], dependencies=professor)
def avaliacoes_pendentes(usuario=Depends(auth.exige_equipe)):
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    return [
        {
            "disciplina": {"id": l["d_id"], "nome": l["d_nome"], "carga_horaria": l["carga_horaria"]},
            "avaliacao": {
                "id": l["a_id"], "disciplina_id": l["d_id"], "nome": l["a_nome"], "peso": l["peso"],
                "periodo_id": l["periodo_id"], "tipo": l["tipo"], "item_id": l["item_id"],
                "publicada": l["publicada"], "prazo": l["prazo"],
            },
        }
        for l in db.avaliacoes_pendentes(professor_id)
    ]
