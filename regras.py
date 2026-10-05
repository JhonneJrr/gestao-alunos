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
