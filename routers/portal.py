from fastapi import APIRouter, Depends

import auth
import db
import regras
from routers.auth import quem_sou_eu
from routers.semestres import resumo_semestre
from schemas import PortalEstadoSaida

router = APIRouter(tags=["portal"])


@router.get("/portal/estado", response_model=PortalEstadoSaida)
def estado_do_portal(usuario=Depends(auth.usuario_atual)):
    professor_id = usuario["id"] if usuario["perfil"] == "professor" else None
    aluno_id = usuario["aluno_id"] if usuario["perfil"] == "aluno" else None
    regra = db.buscar_regra_avaliacao()
    so_publicadas = usuario["perfil"] == "aluno"

    semestres = db.listar_semestres()
    encerrados = sorted(
        [s for s in semestres if s["encerrado_em"] is not None],
        key=lambda s: s["encerrado_em"], reverse=True,
    )
    semestre = db.semestre_ativo()
    if semestre is None and encerrados:
        semestre = encerrados[0]
    semestres_por_id = {s["id"]: s for s in semestres}

    if usuario["perfil"] == "aluno" and aluno_id is None:
        return {
            "usuario": quem_sou_eu(usuario), "semestre": semestre,
            "regra": regra, "conselho": [],
            "semestres_encerrados": [], "professores": [], "alunos": [],
            "disciplinas": [], "matriculas": [], "avaliacoes": [], "notas": [],
            "aulas": [], "avisos": [], "metricas": [],
            "turmas": db.listar_turmas(), "salas": db.listar_salas(),
            "eventos": db.listar_eventos(usuario), "pedidos": db.listar_pedidos(usuario),
        }

    pagina = db.listar_disciplinas(professor_id=professor_id, aluno_id=aluno_id)
    disciplinas = pagina["itens"]
    if pagina["total"] > len(disciplinas):
        disciplinas = db.listar_disciplinas(
            tamanho=pagina["total"], professor_id=professor_id, aluno_id=aluno_id,
        )["itens"]
    disciplinas = [d for d in disciplinas if semestre is not None and d["semestre_id"] == semestre["id"]]
    disciplinas_por_id = {d["id"]: d for d in disciplinas}
    avaliacoes = []
    for disciplina in disciplinas:
        if usuario["perfil"] != "aluno":
            auth.exigir_professor_da_disciplina(disciplina["id"], usuario)
        disciplina["grade"] = db.listar_grade(disciplina["id"])
        if semestre["encerrado_em"] is None:
            db.sincronizar_avaliacoes(disciplina["id"])
        avaliacoes.extend(db.listar_avaliacoes(disciplina["id"]))
    if so_publicadas:
        avaliacoes = [a for a in avaliacoes if a["publicada"]]
    conselho = [
        c for c in db.listar_conselho(aluno_id=aluno_id, professor_id=professor_id)
        if c["disciplina_id"] in disciplinas_por_id
    ]

    if usuario["perfil"] == "aluno":
        alunos = [db.buscar_aluno(aluno_id)]
    else:
        pagina = db.listar_alunos(professor_id=professor_id)
        alunos = pagina["itens"]
        if pagina["total"] > len(alunos):
            alunos = db.listar_alunos(tamanho=pagina["total"], professor_id=professor_id)["itens"]
    emails = {u["aluno_id"]: u["email"] for u in db.emails_dos_alunos([a["id"] for a in alunos])}

    matriculas = []
    notas = []
    metricas = []
    for aluno in alunos:
        auth.pode_ver_aluno(aluno["id"], usuario)
        aluno["email"] = emails.get(aluno["id"])
        aluno["semestre_historico"] = None
        materias = regras.montar_boletim([
            l for l in db.linhas_boletim(aluno["id"], professor_id=professor_id) if l["d_id"] in disciplinas_por_id
        ], regra, so_publicadas=so_publicadas)
        if so_publicadas:
            aluno["media"] = regras.media_simples([m["media"] for m in materias]) or 0
        frequencias = {
            l["d_id"]: (l["presentes"], l["aulas"])
            for l in db.linhas_frequencia_aluno(aluno["id"], professor_id=professor_id)
            if l["d_id"] in disciplinas_por_id
        }
        metricas_disciplinas = []
        for materia in materias:
            disciplina_id = materia["disciplina"]["id"]
            matriculas.append({"aluno_id": aluno["id"], "disciplina_id": disciplina_id})
            historico = semestres_por_id.get(disciplinas_por_id[disciplina_id]["semestre_id"])
            if historico is not None and historico["encerrado_em"] is not None and aluno["semestre_historico"] is None:
                aluno["semestre_historico"] = historico["nome"]
            for nota in materia["notas"]:
                if nota["valor"] is not None:
                    notas.append({
                        "aluno_id": aluno["id"], "avaliacao_id": nota["avaliacao"]["id"],
                        "valor": nota["valor"],
                    })
            metricas_disciplinas.append({
                "disciplina_id": disciplina_id, "media": materia["media"],
                "parcial": materia["parcial"], "frequencia": regras.percentual(*frequencias[disciplina_id]),
            })
        metricas.append({
            "aluno_id": aluno["id"], "disciplinas": metricas_disciplinas,
            **regras.resumo([m["media"] for m in materias], list(frequencias.values()), regra),
        })

    aulas = db.aulas_das_disciplinas(disciplinas_por_id)
    presencas_por_aula = {}
    for presenca in db.presencas_das_aulas([a["id"] for a in aulas]):
        if usuario["perfil"] != "aluno" or presenca["aluno_id"] == aluno_id:
            presencas_por_aula.setdefault(presenca["aula_id"], []).append({
                "aluno_id": presenca["aluno_id"], "presente": presenca["presente"],
            })
    for aula in aulas:
        aula["chamada"] = None
        if aula["chamada_feita"]:
            aula["chamada"] = presencas_por_aula.get(aula["id"], [])

    pagina = db.listar_avisos(professor_id=professor_id, aluno_id=aluno_id)
    avisos = pagina["itens"]
    if pagina["total"] > len(avisos):
        avisos = db.listar_avisos(
            tamanho=pagina["total"], professor_id=professor_id, aluno_id=aluno_id,
        )["itens"]

    professores = []
    semestres_encerrados = []
    if usuario["perfil"] == "escola":
        professores = db.listar_professores()
        semestres_encerrados = [{**s, "resumo": resumo_semestre(s["id"])} for s in encerrados]
    elif usuario["perfil"] == "professor":
        ocupacoes = db.ocupacoes_dos_professores([usuario["id"]])
        professores = [{**usuario, "ocupacoes": ocupacoes[usuario["id"]]}]

    return {
        "usuario": quem_sou_eu(usuario), "semestre": semestre,
        "regra": regra, "conselho": conselho,
        "semestres_encerrados": semestres_encerrados, "professores": professores,
        "alunos": alunos, "disciplinas": disciplinas, "matriculas": matriculas,
        "avaliacoes": avaliacoes, "notas": notas, "aulas": aulas,
        "avisos": avisos, "metricas": metricas,
        "turmas": db.listar_turmas(), "salas": db.listar_salas(),
        "eventos": db.listar_eventos(usuario), "pedidos": db.listar_pedidos(usuario),
    }
