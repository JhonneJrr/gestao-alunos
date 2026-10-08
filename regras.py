"""REGRAS PURAS (sem banco, sem HTTP): contas de media, frequencia e situacao."""

from datetime import date
import re

import notas_calc


def media_simples(valores):
    validos = [v for v in valores if v is not None]
    if not validos:
        return None
    return sum(validos) / len(validos)


def percentual(presentes, aulas):
    if aulas == 0:
        return None
    return presentes / aulas * 100


def aprovado(media_geral, frequencia_geral, regra):
    resultado = {"m": media_geral, "fin": None} if media_geral is not None else None
    return notas_calc.situacao(regra, resultado, frequencia_geral)["ok"]


def montar_boletim(linhas, regra, so_publicadas=False, frequencias=None, conselho=()):
    # linhas vem do JOIN matriculas x avaliacoes x notas, ordenado por disciplina
    materias = {}
    for linha in linhas:
        materia = materias.setdefault(linha["d_id"], {
            "disciplina": {"id": linha["d_id"], "nome": linha["d_nome"], "carga_horaria": linha["carga_horaria"]},
            "notas": [],
        })
        if linha["a_id"] is not None:
            materia["notas"].append({
                "avaliacao": {
                    "id": linha["a_id"], "disciplina_id": linha["d_id"], "nome": linha["a_nome"], "peso": linha["peso"],
                    "periodo_id": linha["periodo_id"], "tipo": linha["tipo"], "item_id": linha["item_id"],
                    "publicada": linha["publicada"], "prazo": linha["prazo"],
                },
                "valor": linha["valor"],
            })

    for disciplina_id, materia in materias.items():
        avaliacoes = [n["avaliacao"] for n in materia["notas"]]
        # Legadas sem periodo entram no primeiro periodo apenas para o calculo.
        avaliacoes = [
            {**a, "periodo_id": regra["periodos"][0]["id"]}
            if a["tipo"] == "extra" and a["periodo_id"] is None else a
            for a in avaliacoes
        ]
        notas = {n["avaliacao"]["id"]: n["valor"] for n in materia["notas"] if n["valor"] is not None}
        resultado = notas_calc.media_ano(regra, avaliacoes, notas, so_publicadas)
        materia["media"] = resultado["m"] if resultado is not None else None
        materia["parcial"] = resultado["parcial"] if resultado is not None else False
        materia["situacao"] = notas_calc.situacao(
            regra, resultado, (frequencias or {}).get(disciplina_id), disciplina_id in conselho,
            all(p["fechado"] for p in regra["periodos"]),
        )["texto"]
        if so_publicadas:
            materia["notas"] = [n for n in materia["notas"] if n["avaliacao"]["publicada"]]
    return list(materias.values())


def resumo(medias, percentuais, regra):
    # percentuais agora traz pares (presentes, aulas) por disciplina, sem perder o denominador.
    media_geral = media_simples(medias)
    frequencia_geral = percentual(sum(p for p, _ in percentuais), sum(a for _, a in percentuais))
    return {
        "media_geral": media_geral,
        "frequencia_geral": frequencia_geral,
        "aprovado": aprovado(media_geral, frequencia_geral, regra),
    }


def montar_dashboard(alunos, medias_por_aluno, percentuais_por_aluno, regra):
    resumos = []
    for aluno in alunos:
        r = resumo(medias_por_aluno.get(aluno["id"], []), percentuais_por_aluno.get(aluno["id"], []), regra)
        resumos.append({"id": aluno["id"], "nome": aluno["nome"], **r})

    com_media = [r for r in resumos if r["media_geral"] is not None]
    return {
        "total_alunos": len(alunos),
        "media_turma": media_simples([r["media_geral"] for r in resumos]),
        "frequencia_media": media_simples([r["frequencia_geral"] for r in resumos]),
        "alunos_em_risco": [r for r in resumos if r["aprovado"] is False],
        "ranking": sorted(com_media, key=lambda r: r["media_geral"], reverse=True)[:5],
    }


DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
JANELA_INICIO = "08:00"
JANELA_FIM = "17:10"


def se_sobrepoem(a, b):
    # Horários chegam em HH:MM; encostar no início ou no fim não é choque.
    return a["hora_inicio"] < b["hora_fim"] and b["hora_inicio"] < a["hora_fim"]


def choque_do_aluno(grade, outras_grades, nome):
    for item in grade:
        for outra in outras_grades:
            if item["dia_semana"] == outra["dia_semana"] and se_sobrepoem(item, outra):
                dia = DIAS[outra["dia_semana"] - 1]
                return (f"{nome} já está em {outra['disciplina_nome']} neste horário "
                        f"({dia}, {outra['hora_inicio']}–{outra['hora_fim']}).")
    return None


def fora_do_padrao(dia_semana, hora_inicio, hora_fim):
    # Horário válido da escola: segunda a sexta, de 08:00 às 17:10.
    if hora_fim <= hora_inicio:
        return "O fim precisa ser depois do início."
    if hora_inicio < JANELA_INICIO or hora_fim > JANELA_FIM:
        return f"Fora da janela da escola ({JANELA_INICIO} às {JANELA_FIM})."
    if dia_semana not in range(1, 6):
        return "Escolha um dia de segunda a sexta."
    return None


def horario_da_grade_invalido(grade):
    for item in grade:
        motivo = fora_do_padrao(item["dia_semana"], item["hora_inicio"], item["hora_fim"])
        if motivo is not None:
            return motivo
    return None


def _iguais(a, b):
    return a is not None and a == b


def motivo_de_choque(mesmo_professor, mesma_turma, mesma_sala, nome_professor, outra, quando):
    # O primeiro que valer: professor, depois turma, depois sala. `outra` é a disciplina que já ocupa o horário.
    if mesmo_professor:
        return f"{nome_professor} já dá {outra['disciplina_nome']} neste horário ({quando})."
    if mesma_turma:
        return f"{outra['turma_nome']} já tem {outra['disciplina_nome']} neste horário ({quando})."
    if mesma_sala:
        turma = outra.get("turma_nome") or "sem turma"
        return f"{outra['sala_nome']} já está com {outra['disciplina_nome']} · {turma} neste horário ({quando})."
    return None


def choque_grade(grade, ocupacoes, outras_grades, professor, disciplina=None):
    # grade: itens candidatos (dia_semana, hora_inicio, hora_fim e, se houver, sala_id).
    # outras_grades: itens das outras disciplinas, com disciplina_nome. Se o item não traz professor_id,
    # vale como sendo do próprio professor (é assim que a tela de ocupações chama).
    # disciplina: dona da grade (turma_id, sala_id); sem ela só professor e ocupação são conferidos.
    nome = None
    if professor is not None:
        nome = professor["nome"] if professor["nome"] is not None else f"Professor {professor['id']}"
        for item in grade:
            for ocupado in ocupacoes:
                if item["dia_semana"] == ocupado["dia_semana"] and se_sobrepoem(item, ocupado):
                    dia = DIAS[ocupado["dia_semana"] - 1]
                    intervalo = f"{dia}, {ocupado['hora_inicio']}–{ocupado['hora_fim']}"
                    motivo = f": {ocupado['motivo']}" if ocupado["motivo"] else ""
                    return f"Choca com um horário ocupado de {nome} ({intervalo}{motivo})."
    disciplina = disciplina or {}
    for item in grade:
        sala_do_item = item.get("sala_id") if item.get("sala_id") is not None else disciplina.get("sala_id")
        for outro in outras_grades:
            if item["dia_semana"] != outro["dia_semana"] or not se_sobrepoem(item, outro):
                continue
            mesmo_professor = professor is not None and (
                "professor_id" not in outro or _iguais(professor.get("id"), outro["professor_id"])
            )
            motivo = motivo_de_choque(
                mesmo_professor,
                _iguais(disciplina.get("turma_id"), outro.get("turma_id")),
                _iguais(sala_do_item, outro.get("sala_id")),
                nome, outro, f"{DIAS[outro['dia_semana'] - 1]}, {outro['hora_inicio']}–{outro['hora_fim']}",
            )
            if motivo is not None:
                return motivo
    return None


def _motivo_com_outra_disciplina(itens, horarios, disciplina, outra, professor, salas):
    # Motivo do primeiro choque entre os itens candidatos e a grade (horarios) de outra disciplina.
    # Professor, turma e sala em comum têm texto próprio; sem nada em comum vale o aviso geral,
    # porque o assistente não coloca duas disciplinas no mesmo dia e bloco.
    nome = None
    if professor is not None:
        nome = professor["nome"] if professor["nome"] is not None else f"Professor {professor['id']}"
    for outro in horarios:
        for item in itens:
            if item["dia_semana"] != outro["dia_semana"] or not se_sobrepoem(item, outro):
                continue
            quando = f"{DIAS[outro['dia_semana'] - 1]}, {outro['hora_inicio']}–{outro['hora_fim']}"
            sala_do_outro = outro.get("sala_id") if outro.get("sala_id") is not None else outra.get("sala_id")
            motivo = motivo_de_choque(
                _iguais(disciplina["professor_id"], outra["professor_id"]),
                _iguais(disciplina.get("turma_id"), outra.get("turma_id")),
                _iguais(item.get("sala_id"), sala_do_outro),
                nome, {
                    "disciplina_nome": outra["nome"], "turma_nome": outra.get("turma_nome"),
                    "sala_nome": salas.get(sala_do_outro) or outra.get("sala_nome"),
                }, quando,
            )
            return motivo if motivo is not None else f"Choca com {outra['nome']} ({quando})."
    return None


def _com_sala_resolvida(itens, disciplina):
    # Item sem sala_id vale a sala da disciplina; a saída sempre mostra a sala que valeu.
    resolvidos = []
    for item in itens:
        sala_id = item.get("sala_id") if item.get("sala_id") is not None else disciplina.get("sala_id")
        resolvidos.append({**item, "sala_id": sala_id} if "sala_id" in item or sala_id is not None else item)
    return resolvidos


def conferir_proposta(proposta, disciplinas, grades, professores, salas=None):
    # salas: {id: nome}, para recusar sala que não existe e citar o nome da sala nos motivos.
    # Sem salas (None), o sala_id proposto não é conferido.
    blocos = [("08:00", "09:40"), ("10:00", "11:40"), ("13:30", "15:10"), ("15:30", "17:10")]
    conferir_salas = salas is not None
    salas = salas or {}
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
            itens = _com_sala_resolvida(candidata["itens"], disciplina)
            professor = professores[disciplina["professor_id"]] if disciplina["professor_id"] is not None else None
            motivo = None
            for item in itens:
                if (item["dia_semana"] not in range(1, 6)
                        or (item["hora_inicio"], item["hora_fim"]) not in blocos):
                    motivo = "Horário fora da janela da escola (segunda a sexta, 08:00–17:10)."
                    break
            if motivo is None and conferir_salas:
                for item in itens:
                    if item.get("sala_id") is not None and item["sala_id"] not in salas:
                        motivo = "Sala não encontrada."
                        break
            if motivo is None and professor is not None:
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
                    motivo = _motivo_com_outra_disciplina(itens, horarios, disciplina, outra, professor, salas)
                    if motivo is not None:
                        break
            if motivo is not None:
                recusadas.append({"disciplina_id": disciplina_id, "disciplina_nome": disciplina["nome"], "motivo": motivo})
            else:
                aceitas.append({**candidata, "itens": itens})
                grades_aceitas[disciplina_id] = itens
        novos_recusados = {r["disciplina_id"] for r in recusadas} - ids_recusados
        if not novos_recusados:
            return aceitas, recusadas
        # A grade atual das recusadas volta à comparação na próxima passada.
        ids_recusados.update(novos_recusados)


def sem_emails(texto):
    return re.sub(r"[\w.+%-]+@[\w.-]+", "[e-mail omitido]", texto)


def validar_evento(evento, semestre=None):
    # evento já traz o conjunto completo: titulo, data, fim, hora_inicio, hora_fim, todas_turmas, turma_ids.
    # Devolve o texto do primeiro problema ou None.
    if not evento["titulo"].strip():
        return "Dê um título ao evento."
    ano_inicio = semestre["inicio"].year if semestre is not None else date.today().year
    ano_fim = semestre["fim"].year if semestre is not None else ano_inicio
    inicio, fim = date(ano_inicio, 1, 1), date(ano_fim, 12, 31)
    anos = str(ano_inicio) if ano_inicio == ano_fim else f"{ano_inicio} a {ano_fim}"
    if not inicio <= evento["data"] <= fim:
        return f"A data precisa estar no ano letivo de {anos}."
    if evento["fim"] is not None:
        if evento["fim"] < evento["data"]:
            return "O fim precisa ser no mesmo dia ou depois do início."
        if evento["fim"] > fim:
            return f"A data precisa estar no ano letivo de {anos}."
    if (evento["hora_inicio"] is None) != (evento["hora_fim"] is None):
        return "Preencha os dois horários ou deixe os dois em branco."
    if evento["hora_inicio"] is not None and evento["hora_fim"] <= evento["hora_inicio"]:
        return "O horário de fim precisa ser depois do início."
    if not evento["todas_turmas"] and not evento["turma_ids"]:
        return "Escolha pelo menos uma turma."
    return None


def conferir_data_extra(data, hora_inicio, hora_fim, disciplina, sala_id, professor, semestre,
                        feriados, ocupacoes, aulas_do_dia, ignorar_aula_id=None):
    # Confere uma data e um horário para uma aula avulsa (pedido de aula extra ou remarcação).
    # Devolve o texto do primeiro problema ou None. Sem horário (None), só a data é conferida.
    # disciplina: id, professor_id, turma_id. aulas_do_dia: todas as aulas da data, no semestre da disciplina,
    # cada uma com id, disciplina_id, status, hora_inicio/hora_fim (HH:MM ou None), disciplina_nome,
    # professor_id, turma_id, turma_nome, sala_id (efetiva) e sala_nome.
    if not semestre["inicio"] <= data <= semestre["fim"]:
        return f"Fora do semestre ({semestre['inicio']:%d/%m} a {semestre['fim']:%d/%m})."
    for feriado in feriados:
        if feriado["data"] <= data <= (feriado["fim"] or feriado["data"]):
            return f"Dia sem aula: {feriado['titulo']}."
    if hora_inicio is None and hora_fim is None and data.isoweekday() not in range(1, 6):
        return "Escolha um dia de segunda a sexta."
    outras_aulas = [a for a in aulas_do_dia if a["id"] != ignorar_aula_id]
    if hora_inicio is not None and hora_fim is not None:
        motivo = fora_do_padrao(data.isoweekday(), hora_inicio, hora_fim)
        if motivo is not None:
            return motivo
        item = {"dia_semana": data.isoweekday(), "hora_inicio": hora_inicio, "hora_fim": hora_fim}
        if professor is not None:
            motivo = choque_grade([item], ocupacoes, [], professor)
            if motivo is not None:
                return motivo
        nome = None
        if professor is not None:
            nome = professor["nome"] if professor["nome"] is not None else f"Professor {professor['id']}"
        quando_dia = f"{DIAS[data.weekday()]} {data:%d/%m}"
        for aula in outras_aulas:
            if aula["status"] == "cancelada" or aula["hora_inicio"] is None or aula["hora_fim"] is None:
                continue
            if not se_sobrepoem(item, aula):
                continue
            motivo = motivo_de_choque(
                _iguais(disciplina["professor_id"], aula["professor_id"]),
                _iguais(disciplina["turma_id"], aula["turma_id"]),
                _iguais(sala_id, aula["sala_id"]),
                nome, aula, f"{quando_dia}, {aula['hora_inicio']}–{aula['hora_fim']}",
            )
            if motivo is not None:
                return motivo
    # Só existe uma aula por disciplina e dia (mesmo texto de POST /disciplinas/{id}/aulas).
    if any(a["disciplina_id"] == disciplina["id"] for a in outras_aulas):
        return "Já existe aula nessa data"
    return None
