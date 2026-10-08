"""Cálculo puro de notas e situação conforme o contrato update 4."""

from decimal import Decimal
from math import floor


def arred(x, modo):
    if modo == "0,5":
        fator = 2
    elif modo == "inteiro":
        fator = 1
    else:
        fator = 10
    return floor(Decimal(str(x)) * fator + Decimal("0.5")) / fator


def nota(aval, notas, so_publicadas=False):
    if so_publicadas and not aval["publicada"]:
        return None
    return notas.get(aval["id"])


def media_periodo(periodo_id, regra, avaliacoes, notas, so_publicadas=False):
    do_periodo = [
        aval for aval in avaliacoes
        if aval["periodo_id"] == periodo_id
        and aval["tipo"] in ("obrigatoria", "participacao", "extra")
    ]
    pares = []
    for aval in do_periodo:
        valor = nota(aval, notas, so_publicadas)
        if valor is not None:
            pares.append((aval["peso"], valor))
    if not pares:
        return None

    rec = None
    if regra["recuperacao"]["ativo"]:
        rec = next((
            nota(aval, notas, so_publicadas) for aval in avaliacoes
            if aval["periodo_id"] == periodo_id and aval["tipo"] == "recuperacao"
        ), None)

    if rec is not None and regra["recuperacao"]["modo"] == "menor":
        menor = min(range(len(pares)), key=lambda i: pares[i][1])
        peso, valor = pares[menor]
        if rec > valor:
            pares[menor] = (peso, rec)

    m = sum(peso * valor for peso, valor in pares) / sum(peso for peso, _ in pares)
    if rec is not None and regra["recuperacao"]["modo"] == "media" and rec > m:
        m = rec
    return {"m": arred(m, regra["arred"]), "parcial": len(pares) < len(do_periodo), "rec": rec is not None}


def media_ano(regra, avaliacoes, notas, so_publicadas=False):
    periodos = [
        media_periodo(periodo["id"], regra, avaliacoes, notas, so_publicadas)
        for periodo in regra["periodos"]
    ]
    com_nota = [periodo for periodo in periodos if periodo is not None]
    if not com_nota:
        return None
    ano = arred(sum(periodo["m"] for periodo in com_nota) / len(com_nota), regra["arred"])

    fin = None
    if regra["final"]["ativo"]:
        fin = next((
            nota(aval, notas, so_publicadas) for aval in avaliacoes
            if aval["tipo"] == "final"
        ), None)
    m = ano
    if fin is not None and ano < regra["mediaMin"]:
        m = arred((ano + fin) / 2, regra["arred"])
    parcial = any(periodo is None or periodo["parcial"] for periodo in periodos)
    return {"ano": ano, "fin": fin, "m": m, "parcial": parcial, "periodos": periodos}


def situacao(regra, resultado_ano, freq_pct, conselho=False, periodos_fechados=False):
    if conselho:
        return {"texto": "Aprovado pelo conselho", "ok": True, "conselho": True}
    if resultado_ano is None:
        return {"texto": "Sem nota", "ok": None}
    if freq_pct is not None and freq_pct < regra["freqMin"]:
        return {"texto": "Abaixo da frequência", "ok": False}
    if resultado_ano["m"] >= regra["mediaMin"]:
        return {"texto": "Aprovado" if periodos_fechados else "Na média", "ok": True}
    if regra["final"]["ativo"] and resultado_ano["fin"] is None:
        return {"texto": "Prova final", "ok": False, "final": True}
    return {"texto": "Reprovado" if periodos_fechados else "Abaixo da média", "ok": False}
