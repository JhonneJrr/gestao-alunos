import json
import os

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError

import auth
import db
import gemini
import regras
from schemas import IAGradeEntrada, IAGradeGerada, IAGradeSaida

router = APIRouter(tags=["assistente"])
escola = [Depends(auth.exige_escola)]


@router.post("/ia/grade", response_model=IAGradeSaida, dependencies=escola)
def sugerir_grade(dados: IAGradeEntrada):
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="O assistente não está configurado neste servidor.")
    semestre = db.semestre_ativo()
    if semestre is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Não há semestre ativo.")
    disciplinas = db.consultar(
        """SELECT d.id, d.nome, d.carga_horaria, d.professor_id, d.turma_id, d.sala_id,
                  t.nome AS turma_nome, sa.nome AS sala_nome
           FROM disciplinas d
           LEFT JOIN turmas t ON t.id = d.turma_id
           LEFT JOIN salas sa ON sa.id = d.sala_id
           WHERE d.semestre_id = %s ORDER BY d.id""",
        (semestre["id"],),
    )
    turmas = db.listar_turmas()
    salas = db.listar_salas()
    professores = db.consultar("SELECT id, nome FROM usuarios WHERE perfil = 'professor' ORDER BY id")
    ocupacoes = db.ocupacoes_dos_professores([p["id"] for p in professores])
    por_professor = {}
    professores_contexto = []
    for professor in professores:
        professor["nome"] = regras.sem_emails(professor["nome"] if professor["nome"] is not None else f"Professor {professor['id']}")
        professor["ocupacoes"] = ocupacoes[professor["id"]]
        por_professor[professor["id"]] = professor
        professores_contexto.append({
            "id": professor["id"],
            "nome": professor["nome"] if professor["nome"] is not None else f"Professor {professor['id']}",
            "ocupacoes": professor["ocupacoes"],
        })
    nomes_contexto = {p["id"]: p["nome"] for p in professores_contexto}
    grades = {d["id"]: db.listar_grade(d["id"]) for d in disciplinas}
    contexto = {
        "semestre": {"nome": semestre["nome"], "inicio": str(semestre["inicio"]), "fim": str(semestre["fim"])},
        "disciplinas": [{
            "id": d["id"], "nome": d["nome"], "carga_horaria": d["carga_horaria"], "professor_id": d["professor_id"],
            "professor_nome": nomes_contexto.get(d["professor_id"]), "turma": d["turma_nome"], "sala": d["sala_nome"],
            "grade": grades[d["id"]],
        } for d in disciplinas],
        "professores": professores_contexto,
        "turmas": [t["nome"] for t in turmas],
        "salas": salas,
    }
    sistema = (
        "Você é o assistente de grade da escola. Responda em português do Brasil, de forma curta. "
        "Janela permitida: segunda a sexta (dias 1 a 5), nos blocos fixos "
        "08:00–09:40, 10:00–11:40, 13:30–15:10, 15:30–17:10. "
        "Só proponha horários dentro desses blocos. Nunca coloque duas disciplinas no mesmo dia e bloco. "
        "Regra de turma e sala: nunca coloque duas disciplinas da mesma turma, nem na mesma sala, no mesmo dia e bloco. "
        "Cada item pode trazer sala_id (id de uma sala da lista); sem sala_id vale a sala da disciplina. "
        "Nunca use horário ocupado do professor. Não mexa em disciplina que já tem grade, "
        "a não ser que a escola peça. proposta traz só as disciplinas cuja grade muda, "
        "cada uma com a lista COMPLETA de horários dela. Se não der para encaixar, explique na resposta. "
        "Use os ids das disciplinas do semestre ativo. Contexto: "
        + json.dumps(contexto, ensure_ascii=False)
    )
    sistema = regras.sem_emails(sistema)
    mensagens = [{"papel": m.papel, "texto": regras.sem_emails(m.texto)} for m in dados.mensagens]
    modelos = None
    try:
        for tentativa in range(2):
            resultado, modelo = gemini.gerar(sistema, mensagens, modelos=modelos)
            gerada = IAGradeGerada.model_validate(resultado)
            proposta, recusados = regras.conferir_proposta(
                [p.model_dump() for p in gerada.proposta], disciplinas, grades, por_professor,
                {s["id"]: s["nome"] for s in salas},
            )
            for recusado in recusados:
                recusado["motivo"] = regras.sem_emails(recusado["motivo"])
            if not recusados or tentativa == 1:
                break
            mensagens.append({"papel": "ia", "texto": regras.sem_emails(json.dumps(resultado, ensure_ascii=False))})
            mensagens.append({"papel": "usuario", "texto": "Corrija a proposta pelos motivos abaixo: "
                              + regras.sem_emails(json.dumps(recusados, ensure_ascii=False))})
            modelos = [modelo]
    except gemini.NaoConfigurado as erro:
        if tentativa == 0:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(erro)) from None
    except gemini.LimiteDeUso as erro:
        if tentativa == 0:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(erro)) from None
    except gemini.FalhaAssistente as erro:
        if tentativa == 0:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(erro)) from None
    except ValidationError:
        if tentativa == 0:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY,
                                detail="Não consegui falar com o assistente. Tente de novo.") from None
    por_disciplina = {d["id"]: d for d in disciplinas}
    for item in proposta:
        disciplina = por_disciplina[item["disciplina_id"]]
        item["disciplina_nome"] = disciplina["nome"]
        professor = por_professor.get(disciplina["professor_id"])
        item["professor_nome"] = professor["nome"] if professor else None
    return {"resposta": gerada.resposta, "proposta": proposta, "recusados": recusados}
