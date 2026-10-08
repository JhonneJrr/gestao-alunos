from copy import deepcopy
from decimal import Decimal

import pytest

from notas_calc import arred, media_ano, media_periodo, nota, situacao


@pytest.fixture
def regra():
    return {
        "tipo": "Semestre",
        "periodos": [
            {"id": "p1", "nome": "1º semestre", "inicio": "2026-02-02", "fim": "2026-07-03", "fechado": False},
            {"id": "p2", "nome": "2º semestre", "inicio": "2026-07-20", "fim": "2026-12-18", "fechado": False},
        ],
        "itens": [
            {"id": "i1", "nome": "P1", "tipo": "Prova", "peso": 1},
            {"id": "i2", "nome": "P2", "tipo": "Prova", "peso": 1},
        ],
        "extras": {"permitido": True, "max": 2, "peso": 1},
        "participacao": {"ativo": False, "peso": 1},
        "recuperacao": {"ativo": True, "modo": "menor"},
        "final": {"ativo": True},
        "arred": "0,1",
        "mediaMin": 6,
        "freqMin": 75,
        "conselho": True,
    }


def avaliacao(id, periodo_id="p1", tipo="obrigatoria", peso=1, publicada=True):
    return {"id": id, "periodo_id": periodo_id, "tipo": tipo, "peso": peso, "publicada": publicada}


@pytest.mark.parametrize("modo, valor, esperado", [
    ("0,1", 0, 0.0),
    ("0,1", 6.04, 6.0),
    ("0,1", 6.05, 6.1),  # Meio: 6,05 sobe para 6,1.
    ("0,1", 6.06, 6.1),
    ("0,1", 7.25, 7.3),  # Meio: 7,25 sobe para 7,3.
    ("0,1", 5.95, 6.0),  # Meio: 5,95 sobe para 6,0.
    ("0,1", 0.15, 0.2),
    ("0,1", 10, 10.0),
    ("0,5", 6.24, 6.0),
    ("0,5", 6.25, 6.5),  # Meio: 6,25 sobe para 6,5.
    ("0,5", 6.26, 6.5),
    ("0,5", 7.25, 7.5),  # Meio: 7,25 sobe para 7,5.
    ("0,5", 5.75, 6.0),
    ("inteiro", 6.49, 6.0),
    ("inteiro", 6.5, 7.0),  # Meio: 6,5 sobe para 7.
    ("inteiro", 6.51, 7.0),
    ("inteiro", 7.5, 8.0),
    ("inteiro", 5.5, 6.0),
])
def test_arred_meios_sempre_para_cima(modo, valor, esperado):
    resultado = arred(valor, modo)
    assert resultado == esperado
    assert isinstance(resultado, float)


@pytest.mark.parametrize("numero", [float, Decimal])
@pytest.mark.parametrize("modo, valor, esperado", [
    ("0,1", "3.3499999999999996", 3.4),  # Em float64, x * 10 vira 33.5.
    ("0,1", "2.3499999999999996", 2.3),  # x * 10 fica abaixo de 23.5.
    ("0,5", "0.24999999999999997", 0.5),  # x * 2 + 0.5 vira 1.0.
    ("0,5", "0.24999999999999994", 0.0),
    ("inteiro", "0.49999999999999994", 1.0),  # x + 0.5 vira 1.0.
    ("inteiro", "0.4999999999999999", 0.0),
])
def test_arred_paridade_float64_com_js(numero, modo, valor, esperado):
    resultado = arred(numero(valor), modo)
    assert resultado == esperado
    assert isinstance(resultado, float)


def test_nota_ausente_zero_e_publicacao():
    publicada = avaliacao(1)
    rascunho = avaliacao(2, publicada=False)
    notas = {1: 0, 2: 8}
    assert nota(publicada, notas, True) == 0
    assert nota(publicada, {}, False) is None
    assert nota(publicada, {1: None}, False) is None
    assert nota(rascunho, notas, False) == 8
    assert nota(rascunho, notas, True) is None


def test_nota_decimal_sai_como_float():
    resultado = nota(avaliacao(1), {1: Decimal("6.3")})
    assert resultado == 6.3
    assert isinstance(resultado, float)


@pytest.mark.parametrize("numero", [float, Decimal])
def test_media_periodo_meio_em_float64_com_pesos_iguais(regra, numero):
    avaliacoes = [avaliacao(1, peso=numero("1")), avaliacao(2, peso=numero("1"))]
    # (3.8 + 2.9) / 2 = 3.3499999999999996; multiplicar por 10 vira 33.5.
    resultado = media_periodo("p1", regra, avaliacoes, {1: numero("3.8"), 2: numero("2.9")})
    assert resultado == {"m": 3.4, "parcial": False, "rec": False}
    assert isinstance(resultado["m"], float)


@pytest.mark.parametrize("numero", [float, Decimal])
def test_media_periodo_soma_em_float64_na_ordem_do_js(regra, numero):
    avaliacoes = [avaliacao(i, peso=numero("1")) for i in range(10)]
    notas = {i: numero("0.6") for i in range(9)}
    notas[9] = numero("0.1")
    # Soma sequencial: 5.499999999999999; média: 0.5499999999999999.
    resultado = media_periodo("p1", regra, avaliacoes, notas)
    assert resultado == {"m": 0.5, "parcial": False, "rec": False}
    assert isinstance(resultado["m"], float)


@pytest.mark.parametrize("modo", ["menor", "media"])
def test_media_periodo_recuperacao_decimal_em_float64(regra, modo):
    regra["recuperacao"]["modo"] = modo
    avaliacoes = [
        avaliacao(1, peso=Decimal("1")), avaliacao(2, peso=Decimal("1")),
        avaliacao(3, tipo="recuperacao", peso=Decimal("0")),
    ]
    notas = {1: Decimal("2.9"), 2: Decimal("2.9"), 3: Decimal("3.8")}
    resultado = media_periodo("p1", regra, avaliacoes, notas)
    assert resultado == {"m": 3.4 if modo == "menor" else 3.8, "parcial": False, "rec": True}
    assert isinstance(resultado["m"], float)


def test_media_periodo_pondera_pesos_e_isola_periodo(regra):
    avaliacoes = [
        avaliacao(1, peso=3), avaliacao(2),
        avaliacao(3, periodo_id="p2", peso=10),
        avaliacao(4, periodo_id="final", tipo="final", peso=0),
    ]
    assert media_periodo("p1", regra, avaliacoes, {1: 4, 2: 8, 3: 10, 4: 10}) == {
        "m": 5, "parcial": False, "rec": False,
    }


def test_media_periodo_sem_nota_e_zero_lancado(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, tipo="recuperacao", peso=0)]
    assert media_periodo("p1", regra, avaliacoes, {1: 0}) == {
        "m": 0, "parcial": False, "rec": False,
    }
    assert media_periodo("p1", regra, avaliacoes, {}) is None
    assert media_periodo("p1", regra, avaliacoes, {2: 10}) is None
    assert media_periodo("p1", regra, [], {}) is None


def test_media_periodo_parcial_so_pondera_notas_lancadas(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, peso=3)]
    assert media_periodo("p1", regra, avaliacoes, {1: 8}) == {
        "m": 8, "parcial": True, "rec": False,
    }
    assert media_periodo("p1", regra, avaliacoes, {1: 8, 2: 4}) == {
        "m": 5, "parcial": False, "rec": False,
    }


@pytest.mark.parametrize("rec, esperado", [(6, 6.5), (2, 5), (4, 5), (0, 5)])
def test_recuperacao_menor_so_troca_se_maior_e_preserva_peso(regra, rec, esperado):
    avaliacoes = [avaliacao(1, peso=3), avaliacao(2), avaliacao(3, tipo="recuperacao", peso=0)]
    assert media_periodo("p1", regra, avaliacoes, {1: 4, 2: 8}) == {
        "m": 5, "parcial": False, "rec": False,
    }
    assert media_periodo("p1", regra, avaliacoes, {1: 4, 2: 8, 3: rec}) == {
        "m": esperado, "parcial": False, "rec": True,
    }


def test_recuperacao_menor_troca_apenas_uma_nota_empatada(regra):
    avaliacoes = [avaliacao(1), avaliacao(2), avaliacao(3, tipo="recuperacao", peso=0)]
    assert media_periodo("p1", regra, avaliacoes, {1: 4, 2: 4, 3: 8}) == {
        "m": 6, "parcial": False, "rec": True,
    }


def test_recuperacao_nao_preenche_nota_ausente(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, peso=3), avaliacao(3, tipo="recuperacao", peso=0)]
    assert media_periodo("p1", regra, avaliacoes, {1: 4, 3: 8}) == {
        "m": 8, "parcial": True, "rec": True,
    }


@pytest.mark.parametrize("rec, esperado", [(7, 7), (4, 5), (5, 5), (0, 5)])
def test_recuperacao_media_so_sobe(regra, rec, esperado):
    regra["recuperacao"]["modo"] = "media"
    avaliacoes = [avaliacao(1, peso=3), avaliacao(2), avaliacao(3, tipo="recuperacao", peso=0)]
    assert media_periodo("p1", regra, avaliacoes, {1: 4, 2: 8}) == {
        "m": 5, "parcial": False, "rec": False,
    }
    assert media_periodo("p1", regra, avaliacoes, {1: 4, 2: 8, 3: rec}) == {
        "m": esperado, "parcial": False, "rec": True,
    }


@pytest.mark.parametrize("modo, com_rec", [("menor", 9.5), ("media", 10)])
def test_recuperacao_desligada_ignora_nota(regra, modo, com_rec):
    regra["recuperacao"]["modo"] = modo
    avaliacoes = [avaliacao(1, peso=3), avaliacao(2), avaliacao(3, tipo="recuperacao", peso=0)]
    notas = {1: 4, 2: 8, 3: 10}
    assert media_periodo("p1", regra, avaliacoes, notas) == {
        "m": com_rec, "parcial": False, "rec": True,
    }
    regra["recuperacao"]["ativo"] = False
    assert media_periodo("p1", regra, avaliacoes, notas) == {
        "m": 5, "parcial": False, "rec": False,
    }


def test_participacao_e_extras_entram_com_seus_pesos(regra):
    regra["participacao"]["ativo"] = True
    avaliacoes = [
        avaliacao(1), avaliacao(2, tipo="participacao", peso=2),
        avaliacao(3, tipo="extra", peso=3),
        avaliacao(4, tipo="recuperacao", peso=0),
    ]
    assert media_periodo("p1", regra, avaliacoes, {1: 4, 2: 7, 3: 10}) == {
        "m": 8, "parcial": False, "rec": False,
    }
    assert media_periodo("p1", regra, avaliacoes, {1: 4, 2: 7}) == {
        "m": 6, "parcial": True, "rec": False,
    }


@pytest.mark.parametrize("modo, esperado", [("0,1", 6.3), ("0,5", 6.5), ("inteiro", 6)])
def test_media_periodo_aplica_modo_de_arredondamento(regra, modo, esperado):
    regra["arred"] = modo
    assert media_periodo("p1", regra, [avaliacao(1), avaliacao(2)], {1: 6, 2: 6.5}) == {
        "m": esperado, "parcial": False, "rec": False,
    }


def test_media_periodo_so_publicadas_mantem_rascunho_no_total(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, publicada=False)]
    notas = {1: 4, 2: 10}
    assert media_periodo("p1", regra, avaliacoes, notas, False) == {
        "m": 7, "parcial": False, "rec": False,
    }
    assert media_periodo("p1", regra, avaliacoes, notas, True) == {
        "m": 4, "parcial": True, "rec": False,
    }


def test_recuperacao_so_publicadas_filtra_recuperacao(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, tipo="recuperacao", peso=0, publicada=False)]
    notas = {1: 4, 2: 8}
    assert media_periodo("p1", regra, avaliacoes, notas, False) == {
        "m": 8, "parcial": False, "rec": True,
    }
    assert media_periodo("p1", regra, avaliacoes, notas, True) == {
        "m": 4, "parcial": False, "rec": False,
    }


def test_media_ano_media_simples_dos_periodos_na_ordem_da_regra(regra):
    avaliacoes = [avaliacao(2, periodo_id="p2", peso=3), avaliacao(1)]
    assert media_ano(regra, avaliacoes, {1: 4, 2: 8}) == {
        "ano": 6, "fin": None, "m": 6, "parcial": False,
        "periodos": [
            {"m": 4, "parcial": False, "rec": False},
            {"m": 8, "parcial": False, "rec": False},
        ],
    }


@pytest.mark.parametrize("numero", [float, Decimal])
def test_media_ano_meio_em_float64(regra, numero):
    avaliacoes = [avaliacao(1, peso=numero("1")), avaliacao(2, periodo_id="p2", peso=numero("1"))]
    resultado = media_ano(regra, avaliacoes, {1: numero("3.8"), 2: numero("2.9")})
    assert resultado == {
        "ano": 3.4, "fin": None, "m": 3.4, "parcial": False,
        "periodos": [
            {"m": 3.8, "parcial": False, "rec": False},
            {"m": 2.9, "parcial": False, "rec": False},
        ],
    }
    assert isinstance(resultado["ano"], float)
    assert isinstance(resultado["m"], float)


@pytest.mark.parametrize("numero", [float, Decimal])
def test_media_ano_final_meio_em_float64(regra, numero):
    regra["mediaMin"] = numero("6.3")
    avaliacoes = [avaliacao(1, peso=numero("1")), avaliacao(2, periodo_id="final", tipo="final", peso=0)]
    resultado = media_ano(regra, avaliacoes, {1: numero("3.8"), 2: numero("2.9")})
    assert resultado["ano"] == 3.8
    assert resultado["fin"] == 2.9
    assert resultado["m"] == 3.4
    assert isinstance(resultado["fin"], float)
    assert isinstance(resultado["m"], float)


def test_media_ano_minimo_decimal_compara_em_float64(regra):
    regra["mediaMin"] = Decimal("6.3")
    avaliacoes = [avaliacao(1, peso=Decimal("1")), avaliacao(2, periodo_id="final", tipo="final", peso=0)]
    resultado = media_ano(regra, avaliacoes, {1: Decimal("6.3"), 2: Decimal("0")})
    assert resultado["ano"] == 6.3
    assert resultado["fin"] == 0.0
    assert resultado["m"] == 6.3
    assert isinstance(resultado["m"], float)


def test_media_ano_sem_notas_ignora_final_isolada(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, periodo_id="final", tipo="final", peso=0)]
    assert media_ano(regra, avaliacoes, {1: 0}) == {
        "ano": 0, "fin": None, "m": 0, "parcial": True,
        "periodos": [{"m": 0, "parcial": False, "rec": False}, None],
    }
    assert media_ano(regra, avaliacoes, {}) is None
    assert media_ano(regra, avaliacoes, {2: 10}) is None
    assert media_ano(regra, [], {}) is None


def test_media_ano_parcial_por_periodo_ausente_ou_incompleto(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, periodo_id="p2"), avaliacao(3, periodo_id="p2")]
    assert media_ano(regra, avaliacoes, {1: 8}) == {
        "ano": 8, "fin": None, "m": 8, "parcial": True,
        "periodos": [{"m": 8, "parcial": False, "rec": False}, None],
    }
    assert media_ano(regra, avaliacoes, {1: 8, 2: 6}) == {
        "ano": 7, "fin": None, "m": 7, "parcial": True,
        "periodos": [
            {"m": 8, "parcial": False, "rec": False},
            {"m": 6, "parcial": True, "rec": False},
        ],
    }
    assert media_ano(regra, avaliacoes, {1: 8, 2: 6, 3: 6})["parcial"] is False


@pytest.mark.parametrize("media_min, ano, fin, esperado", [
    (6, 5, 9, 7), (6, 5, 1, 3), (6, 5, 0, 2.5),
    (6, 6, 0, 6), (6, 8, 10, 8), (7, 6, 10, 8),
])
def test_media_ano_com_final_so_quando_ano_abaixo_do_minimo(regra, media_min, ano, fin, esperado):
    regra["mediaMin"] = media_min
    avaliacoes = [avaliacao(1), avaliacao(2, periodo_id="final", tipo="final", peso=0)]
    resultado = media_ano(regra, avaliacoes, {1: ano, 2: fin})
    assert resultado["ano"] == ano
    assert resultado["fin"] == fin
    assert resultado["m"] == esperado


def test_media_ano_final_ausente_desligada_e_nao_publicada(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, periodo_id="final", tipo="final", peso=0, publicada=False)]
    sem_final = media_ano(regra, avaliacoes, {1: 5})
    assert sem_final["ano"] == 5 and sem_final["m"] == 5 and sem_final["fin"] is None
    com_final = media_ano(regra, avaliacoes, {1: 5, 2: 9}, False)
    assert com_final["ano"] == 5 and com_final["m"] == 7 and com_final["fin"] == 9
    publicada = media_ano(regra, avaliacoes, {1: 5, 2: 9}, True)
    assert publicada["m"] == 5 and publicada["fin"] is None
    regra["final"]["ativo"] = False
    desligada = media_ano(regra, avaliacoes, {1: 5, 2: 9}, False)
    assert desligada["m"] == 5 and desligada["fin"] is None


def test_media_ano_arredonda_periodos_ano_e_final_nessa_ordem(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, periodo_id="p2"), avaliacao(3, periodo_id="final", tipo="final", peso=0)]
    resultado = media_ano(regra, avaliacoes, {1: 5.04, 2: 5.14, 3: 6.04})
    assert resultado == {
        "ano": 5.1, "fin": 6.04, "m": 5.6, "parcial": False,
        "periodos": [
            {"m": 5.0, "parcial": False, "rec": False},
            {"m": 5.1, "parcial": False, "rec": False},
        ],
    }


def test_media_ano_so_publicadas_filtra_periodo_inteiro(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, periodo_id="p2", publicada=False)]
    assert media_ano(regra, avaliacoes, {1: 4, 2: 8}, False)["m"] == 6
    assert media_ano(regra, avaliacoes, {1: 4, 2: 8}, True) == {
        "ano": 4, "fin": None, "m": 4, "parcial": True,
        "periodos": [{"m": 4, "parcial": False, "rec": False}, None],
    }
    assert media_ano(regra, avaliacoes, {2: 8}, True) is None


@pytest.mark.parametrize("m, fin, freq_pct, conselho, fechados, esperado", [
    (None, None, 0, True, True, {"texto": "Aprovado pelo conselho", "ok": True, "conselho": True}),
    (3, None, 0, True, True, {"texto": "Aprovado pelo conselho", "ok": True, "conselho": True}),
    (None, None, 0, False, True, {"texto": "Sem nota", "ok": None}),
    (10, 10, 74.9, False, True, {"texto": "Abaixo da frequência", "ok": False}),
    (3, None, 74.9, False, True, {"texto": "Abaixo da frequência", "ok": False}),
    (6, None, 75, False, True, {"texto": "Aprovado", "ok": True}),
    (6, None, None, False, False, {"texto": "Na média", "ok": True}),
    (5.9, None, 100, False, True, {"texto": "Prova final", "ok": False, "final": True}),
    (5.9, None, 100, False, False, {"texto": "Prova final", "ok": False, "final": True}),
    (5.9, 5, 100, False, True, {"texto": "Reprovado", "ok": False}),
    (5.9, 0, None, False, False, {"texto": "Abaixo da média", "ok": False}),
])
def test_situacao_seis_ramos_em_ordem_de_precedencia(regra, m, fin, freq_pct, conselho, fechados, esperado):
    resultado = None if m is None else {"ano": m, "fin": fin, "m": m, "parcial": False, "periodos": []}
    assert situacao(regra, resultado, freq_pct, conselho, fechados) == esperado


@pytest.mark.parametrize("fechados, texto", [(True, "Reprovado"), (False, "Abaixo da média")])
def test_situacao_final_desligada(regra, fechados, texto):
    resultado = {"ano": 5, "fin": None, "m": 5, "parcial": False, "periodos": []}
    assert situacao(regra, resultado, 100, False, fechados) == {
        "texto": "Prova final", "ok": False, "final": True,
    }
    regra["final"]["ativo"] = False
    assert situacao(regra, resultado, 100, False, fechados) == {"texto": texto, "ok": False}


def test_situacao_respeita_limites_da_regra(regra):
    regra["mediaMin"] = 7
    regra["freqMin"] = 80
    resultado = {"ano": 6, "fin": 8, "m": 7, "parcial": False, "periodos": []}
    assert situacao(regra, resultado, 80, False, True) == {"texto": "Aprovado", "ok": True}
    assert situacao(regra, resultado, 79.9, False, True) == {"texto": "Abaixo da frequência", "ok": False}
    resultado["m"] = 6.9
    assert situacao(regra, resultado, 80, False, True) == {"texto": "Reprovado", "ok": False}


@pytest.mark.parametrize("numero", [float, Decimal])
def test_situacao_limites_em_float64(regra, numero):
    regra["mediaMin"] = Decimal("6.3")
    regra["freqMin"] = Decimal("75.1")
    resultado = {"m": numero("6.3"), "fin": numero("0")}
    assert situacao(regra, resultado, numero("75.1"), False, True) == {"texto": "Aprovado", "ok": True}
    assert situacao(regra, resultado, numero("75.0"), False, True) == {"texto": "Abaixo da frequência", "ok": False}
    resultado["m"] = numero("6.2")
    assert situacao(regra, resultado, numero("75.1"), False, True) == {"texto": "Reprovado", "ok": False}


def test_calculos_nao_alteram_entradas(regra):
    avaliacoes = [avaliacao(1), avaliacao(2, tipo="recuperacao", peso=0)]
    notas = {1: 4, 2: 8}
    antes = deepcopy((regra, avaliacoes, notas))
    resultado = media_ano(regra, avaliacoes, notas)
    assert resultado["m"] == 8
    assert situacao(regra, resultado, 100, False, False) == {"texto": "Na média", "ok": True}
    assert (regra, avaliacoes, notas) == antes
