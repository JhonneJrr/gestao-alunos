"""REGRAS PURAS (sem banco, sem HTTP): contas de media, frequencia e situacao."""


def media_ponderada(pares):
    # pares = [(valor, peso), ...] so das notas ja lancadas
    if not pares:
        return None
    return sum(valor * peso for valor, peso in pares) / sum(peso for _, peso in pares)


def media_simples(valores):
    validos = [v for v in valores if v is not None]
    if not validos:
        return None
    return sum(validos) / len(validos)


def percentual(presentes, aulas):
    if aulas == 0:
        return None
    return presentes / aulas * 100


def aprovado(media_geral, frequencia_geral):
    if media_geral is None or frequencia_geral is None:
        return None
    return media_geral >= 6 and frequencia_geral >= 75


def montar_boletim(linhas):
    # linhas vem do JOIN matriculas x avaliacoes x notas, ordenado por disciplina
    materias = {}
    for linha in linhas:
        materia = materias.setdefault(linha["d_id"], {
            "disciplina": {"id": linha["d_id"], "nome": linha["d_nome"], "carga_horaria": linha["carga_horaria"]},
            "notas": [],
        })
        if linha["a_id"] is not None:
            materia["notas"].append({
                "avaliacao": {"id": linha["a_id"], "disciplina_id": linha["d_id"], "nome": linha["a_nome"], "peso": linha["peso"]},
                "valor": linha["valor"],
            })

    for materia in materias.values():
        lancadas = [(n["valor"], n["avaliacao"]["peso"]) for n in materia["notas"] if n["valor"] is not None]
        materia["media"] = media_ponderada(lancadas)
        materia["parcial"] = 0 < len(lancadas) < len(materia["notas"])
    return list(materias.values())


def resumo(medias, percentuais):
    media_geral = media_simples(medias)
    frequencia_geral = media_simples(percentuais)
    return {
        "media_geral": media_geral,
        "frequencia_geral": frequencia_geral,
        "aprovado": aprovado(media_geral, frequencia_geral),
    }


def montar_dashboard(alunos, medias_por_aluno, percentuais_por_aluno):
    resumos = []
    for aluno in alunos:
        r = resumo(medias_por_aluno.get(aluno["id"], []), percentuais_por_aluno.get(aluno["id"], []))
        resumos.append({"id": aluno["id"], "nome": aluno["nome"], **r})

    com_media = [r for r in resumos if r["media_geral"] is not None]
    return {
        "total_alunos": len(alunos),
        "media_turma": media_simples([r["media_geral"] for r in resumos]),
        "frequencia_media": media_simples([r["frequencia_geral"] for r in resumos]),
        "alunos_em_risco": [r for r in resumos if r["aprovado"] is False],
        "ranking": sorted(com_media, key=lambda r: r["media_geral"], reverse=True)[:5],
    }


def choque_grade(grade, ocupacoes, outras_grades, professor):
    # Horários chegam em HH:MM; encostar no início ou no fim não é choque.
    dias = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
    nome = professor["nome"] if professor["nome"] is not None else professor["email"]
    for horarios, ocupado in ((ocupacoes, True), (outras_grades, False)):
        for item in grade:
            for outro in horarios:
                if (item["dia_semana"] == outro["dia_semana"]
                        and item["hora_inicio"] < outro["hora_fim"] and outro["hora_inicio"] < item["hora_fim"]):
                    dia = dias[outro["dia_semana"] - 1]
                    intervalo = f"{dia}, {outro['hora_inicio']}–{outro['hora_fim']}"
                    if ocupado:
                        motivo = f": {outro['motivo']}" if outro["motivo"] else ""
                        return f"Choca com um horário ocupado de {nome} ({intervalo}{motivo})."
                    return f"{nome} já dá {outro['disciplina_nome']} neste horário ({intervalo})."
    return None


def conferir_proposta(proposta, disciplinas, grades, professores):
    blocos = [("08:00", "09:40"), ("10:00", "11:40"), ("13:30", "15:10"), ("15:30", "17:10")]
    dias = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
    por_id = {d["id"]: d for d in disciplinas}
    ultimas = {p["disciplina_id"]: i for i, p in enumerate(proposta)}
    normalizada = []
    for i, candidata in enumerate(proposta):
        if ultimas[candidata["disciplina_id"]] != i:
            continue
        itens, vistos = [], set()
        for item in candidata["itens"]:
            chave = (item["dia_semana"], item["hora_inicio"], item["hora_fim"])
            if chave not in vistos:
                itens.append(item)
                vistos.add(chave)
        normalizada.append({**candidata, "itens": itens})
    ids_propostos = {p["disciplina_id"] for p in normalizada}
    ids_recusados = set()
    while True:
        grades_aceitas = {}
        aceitas, recusadas = [], []
        for candidata in normalizada:
            disciplina_id = candidata["disciplina_id"]
            if disciplina_id not in por_id:
                continue
            disciplina = por_id[disciplina_id]
            itens = candidata["itens"]
            motivo = None
            for item in itens:
                if (item["dia_semana"] not in range(1, 6)
                        or (item["hora_inicio"], item["hora_fim"]) not in blocos):
                    motivo = "Horário fora da janela da escola (segunda a sexta, 08:00–17:10)."
                    break
            if motivo is None and disciplina["professor_id"] is not None:
                professor = professores[disciplina["professor_id"]]
                motivo = choque_grade(itens, professor["ocupacoes"], [], professor)
            if motivo is None:
                for outra in disciplinas:
                    if outra["id"] == disciplina_id:
                        continue
                    if outra["id"] not in ids_propostos or outra["id"] in ids_recusados:
                        horarios = grades[outra["id"]]
                    elif outra["id"] in grades_aceitas:
                        horarios = grades_aceitas[outra["id"]]
                    else:
                        # Propostas posteriores sairão da grade atual.
                        continue
                    for outro in horarios:
                        # Reutiliza a comparação de horários da organização manual.
                        if choque_grade(itens, [], [{**outro, "disciplina_nome": outra["nome"]}],
                                        {"nome": "", "email": ""}) is not None:
                            dia = dias[outro["dia_semana"] - 1]
                            motivo = f"Choca com {outra['nome']} ({dia}, {outro['hora_inicio']}–{outro['hora_fim']})."
                            break
                    if motivo is not None:
                        break
            if motivo is not None:
                recusadas.append({"disciplina_id": disciplina_id, "disciplina_nome": disciplina["nome"], "motivo": motivo})
            else:
                aceitas.append(candidata)
                grades_aceitas[disciplina_id] = itens
        novos_recusados = {r["disciplina_id"] for r in recusadas} - ids_recusados
        if not novos_recusados:
            return aceitas, recusadas
        # A grade atual das recusadas volta à comparação na próxima passada.
        ids_recusados.update(novos_recusados)
