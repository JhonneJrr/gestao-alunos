import regras


def test_media_ponderada():
    assert regras.media_ponderada([]) is None
    assert regras.media_ponderada([(10, 40)]) == 10
    assert regras.media_ponderada([(10, 40), (5, 60)]) == 7.0


def test_media_simples_ignora_none():
    assert regras.media_simples([]) is None
    assert regras.media_simples([None, None]) is None
    assert regras.media_simples([8, None, 6]) == 7


def test_percentual():
    assert regras.percentual(0, 0) is None
    assert regras.percentual(1, 2) == 50
    assert regras.percentual(0, 4) == 0


def test_aprovado():
    assert regras.aprovado(6, 75) is True
    assert regras.aprovado(5.9, 100) is False
    assert regras.aprovado(10, 74.9) is False
    assert regras.aprovado(None, 100) is None
    assert regras.aprovado(7, None) is None


def test_montar_boletim_parcial_e_disciplina_sem_avaliacao():
    linhas = [
        {"d_id": 1, "d_nome": "Py", "carga_horaria": 40, "a_id": 1, "a_nome": "P1", "peso": 40, "valor": 10.0},
        {"d_id": 1, "d_nome": "Py", "carga_horaria": 40, "a_id": 2, "a_nome": "P2", "peso": 60, "valor": None},
        {"d_id": 2, "d_nome": "Java", "carga_horaria": 30, "a_id": None, "a_nome": None, "peso": None, "valor": None},
    ]
    py, java = regras.montar_boletim(linhas)
    assert py["media"] == 10 and py["parcial"] is True and len(py["notas"]) == 2
    assert java["media"] is None and java["parcial"] is False and java["notas"] == []
