def _criar(cliente, prof, titulo, data):
    return cliente.post("/avisos", json={"titulo": titulo, "mensagem": "texto", "data": data}, headers=prof)


def test_criar_listar_mais_recentes_primeiro(cliente, prof):
    assert _criar(cliente, prof, "Velho", "2026-09-01").status_code == 201
    _criar(cliente, prof, "Novo", "2026-10-01")
    corpo = cliente.get("/avisos", headers=prof).json()
    assert [a["titulo"] for a in corpo["itens"]] == ["Novo", "Velho"]
    assert corpo["total"] == 2 and corpo["itens"][0]["data"] == "2026-10-01"


def test_paginacao_e_busca_de_avisos(cliente, prof):
    for i in range(1, 6):
        _criar(cliente, prof, f"Aviso {i}", f"2026-10-0{i}")
    assert len(cliente.get("/avisos?tamanho=2&pagina=3", headers=prof).json()["itens"]) == 1
    assert cliente.get("/avisos?q=aviso 4", headers=prof).json()["total"] == 1


def test_aluno_le_mas_nao_cria_nem_apaga(cliente, prof, criar_aluno_logado):
    _, headers_ana = criar_aluno_logado()
    criado = _criar(cliente, prof, "A", "2026-10-01")
    assert criado.status_code == 201
    aviso = criado.json()
    assert cliente.get("/avisos", headers=headers_ana).status_code == 200
    assert cliente.post("/avisos", json={"titulo": "x", "mensagem": "y", "data": "2026-10-01"}, headers=headers_ana).status_code == 403
    assert cliente.delete(f"/avisos/{aviso['id']}", headers=headers_ana).status_code == 403
    assert cliente.delete(f"/avisos/{aviso['id']}", headers=prof).status_code == 204
    assert cliente.get("/avisos").status_code == 401
    assert cliente.get("/avisos", headers=prof).status_code == 200


def test_excluir_aviso_204_e_depois_404(cliente, prof):
    aviso = _criar(cliente, prof, "A", "2026-10-01").json()
    assert cliente.delete(f"/avisos/{aviso['id']}", headers=prof).status_code == 204
    assert cliente.delete(f"/avisos/{aviso['id']}", headers=prof).status_code == 404


def test_aviso_invalido_422(cliente, prof):
    assert cliente.post("/avisos", json={"titulo": "", "mensagem": "y", "data": "2026-10-01"}, headers=prof).status_code == 422
    assert cliente.post("/avisos", json={"titulo": "x", "mensagem": "y", "data": "ontem"}, headers=prof).status_code == 422
    assert _criar(cliente, prof, "ok", "2026-10-01").status_code == 201
