import csv
import io
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status

import auth
import db
import regras
from routers.semestres import exigir_semestre_aberto
from schemas import (
    AvaliacaoAtualizacao, AvaliacaoEntrada, AvaliacaoPendente, AvaliacaoSaida, BoletimDaMateria, NotaEntrada,
)

router = APIRouter(tags=["notas"])
professor = [Depends(auth.exige_equipe)]


def _nao_encontrado(texto):
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=texto)


@router.post(
    "/disciplinas/{disciplina_id}/avaliacoes", response_model=AvaliacaoSaida,
    status_code=status.HTTP_201_CREATED, dependencies=professor,
)
def criar_avaliacao(disciplina_id: int, dados: AvaliacaoEntrada, usuario=Depends(auth.exige_equipe)):
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    exigir_semestre_aberto(disciplina_id)
    resultado = db.inserir_avaliacao_se_couber(disciplina_id, dados.nome, dados.peso)
    if resultado is None:
        raise _nao_encontrado("Disciplina não encontrada")
    if "soma" in resultado:
        soma = resultado["soma"]
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A soma dos pesos não pode passar de 100 (já soma {soma})",
        )
    return resultado["avaliacao"]


@router.get(
    "/disciplinas/{disciplina_id}/avaliacoes", response_model=List[AvaliacaoSaida],
    dependencies=professor,
)
def listar_avaliacoes(disciplina_id: int, usuario=Depends(auth.exige_equipe)):
    if db.buscar_disciplina(disciplina_id) is None:
        raise _nao_encontrado("Disciplina não encontrada")
    auth.exigir_professor_da_disciplina(disciplina_id, usuario)
    return db.listar_avaliacoes(disciplina_id)


@router.patch("/avaliacoes/{avaliacao_id}", response_model=AvaliacaoSaida, dependencies=professor)
def atualizar_avaliacao(avaliacao_id: int, dados: AvaliacaoAtualizacao, usuario=Depends(auth.exige_equipe)):
    avaliacao = db.buscar_avaliacao(avaliacao_id)
    if avaliacao is None:
        raise _nao_encontrado("Avaliação não encontrada")
    auth.exigir_professor_da_disciplina(avaliacao["disciplina_id"], usuario)
    exigir_semestre_aberto(avaliacao["disciplina_id"])
    resultado = db.atualizar_avaliacao_se_couber(avaliacao_id, avaliacao["disciplina_id"], **dados.model_dump(exclude_unset=True))
    if resultado is None:
        raise _nao_encontrado("Avaliação não encontrada")
    if "soma" in resultado:
        soma = resultado["soma"]
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"A soma dos pesos não pode passar de 100 (já soma {soma})")
    return resultado["avaliacao"]


@router.delete("/avaliacoes/{avaliacao_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def excluir_avaliacao(avaliacao_id: int, usuario=Depends(auth.exige_equipe)):
    avaliacao = db.buscar_avaliacao(avaliacao_id)
    if avaliacao is None:
        raise _nao_encontrado("Avaliação não encontrada")
    auth.exigir_professor_da_disciplina(avaliacao["disciplina_id"], usuario)
    exigir_semestre_aberto(avaliacao["disciplina_id"])
    if db.excluir_avaliacao(avaliacao_id) == 0:
        if db.buscar_avaliacao(avaliacao_id) is None:
            raise _nao_encontrado("Avaliação não encontrada")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Não é possível excluir: já existem notas lançadas nessa avaliação",
        )


@router.put("/avaliacoes/{avaliacao_id}/notas/{aluno_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=professor)
def lancar_nota(avaliacao_id: int, aluno_id: int, dados: NotaEntrada, usuario=Depends(auth.exige_equipe)):
    avaliacao = db.buscar_avaliacao(avaliacao_id)
    if avaliacao is None:
        raise _nao_encontrado("Avaliação não encontrada")
    auth.exigir_professor_da_disciplina(avaliacao["disciplina_id"], usuario)
    exigir_semestre_aberto(avaliacao["disciplina_id"])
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
    if not db.apagar_nota(avaliacao_id, aluno_id):
        raise _nao_encontrado("Nota não encontrada")


@router.get("/alunos/{aluno_id}/boletim", response_model=List[BoletimDaMateria])
def boletim(aluno_id: int, usuario=Depends(auth.pode_ver_aluno)):
    if db.buscar_aluno(aluno_id) is None:
        raise _nao_encontrado("Aluno não encontrado")
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    return regras.montar_boletim(db.linhas_boletim(aluno_id, professor_id=professor_id))


@router.get("/alunos/{aluno_id}/boletim.csv")
def boletim_csv(aluno_id: int, usuario=Depends(auth.pode_ver_aluno)):
    materias = boletim(aluno_id, usuario)
    arquivo = io.StringIO()
    escritor = csv.writer(arquivo, delimiter=";")
    escritor.writerow(["Disciplina", "Avaliação", "Peso", "Nota", "Média", "Parcial"])
    for materia in materias:
        nome = materia["disciplina"]["nome"]
        parcial = "Sim" if materia["parcial"] else "Não"
        if not materia["notas"]:
            escritor.writerow([nome, "", "", "", materia["media"], parcial])
        for nota in materia["notas"]:
            escritor.writerow([
                nome, nota["avaliacao"]["nome"], nota["avaliacao"]["peso"],
                nota["valor"], materia["media"], parcial,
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
            "avaliacao": {"id": l["a_id"], "disciplina_id": l["d_id"], "nome": l["a_nome"], "peso": l["peso"]},
        }
        for l in db.avaliacoes_pendentes(professor_id)
    ]
