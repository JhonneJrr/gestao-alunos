# Fluxo completo (semestre, grade, agenda, ciclo de vida, conta, encerramento) Implementation Plan

> **For agentic workers:** execução pelo Codex (papel `implementa`), uma tarefa por despacho; o orquestrador confere o diff, roda o portão e commita (sem trailer). Steps com `- [ ]`.

**Goal:** backend da Fase 6 conforme o spec, com testes, sem tocar no front.

**Architecture:** SQL puro com psycopg2 em `db.py` (funções pequenas), rotas novas em `routers/` (`semestres.py`, `agenda.py`) e as já existentes em `main.py`/`routers/*`; schemas Pydantic em `schemas.py`; erros via `HTTPException` (`detail`).

**Tech Stack:** FastAPI, psycopg2, PyJWT, bcrypt, pytest com banco real (`TEST_DATABASE_URL`).

**Spec:** `docs/superpowers/specs/2026-10-06-fluxo-completo-agenda-design.md` (LER INTEIRO antes de cada tarefa; é a fonte de nomes, campos e códigos de erro).

## Global Constraints

- Ramo `fase6-fluxo`. Não commitar, não fazer push, não tocar em `.env`/banco de produção.
- Rodar testes só com `pytest` do venv `~/.venvs/gestao-alunos` (Postgres de teste em `~/.pg16:55432` já via `.env`). Suíte atual: 58 testes; todos continuam verdes.
- Código simples, nível iniciante, comentários em português só onde a regra não é óbvia, sem acento em identificadores.
- Datas ISO `AAAA-MM-DD`; horas `HH:MM`; `dia_semana` ISO 1..7 (1 = segunda).
- Toda regra de erro (409/422/404) tem teste negativo E um positivo ancorado (mesma entrada válida passa na condição oposta).
- Perfis: professor para escrita e agenda; aluno só vê o que já via (`auth.pode_ver_aluno`, `auth.exige_professor`, `professor = [Depends(...)]` como nos routers atuais).
- Não alterar `regras.py` nem a lógica de média/frequência.

## Review Focus

- Regenerar a grade não pode apagar aula com presença nem aula passada.
- Semestre encerrado bloqueia TODA escrita (nota, chamada, aula, grade, matrícula, avaliação), em todas as rotas, e a leitura continua.
- Teste existente que cria disciplina direto continua passando (fixture cria semestre ativo).
- Migração roda duas vezes sem erro e preserva dados existentes (disciplinas ligadas a um semestre).
- Senha provisória só aparece uma vez na resposta e nunca em `GET`.

---

### Task 1: Esquema e migração

**Files:** Modify `db.py` (`criar_tabelas`), `esquema.sql`, `seed.py`, `tests/conftest.py`; Test `tests/test_semestres_grade_agenda.py` (criar, parte esquema).

**Interfaces:** Produces: tabelas `semestres`, `grade`; colunas novas de `aulas`, `usuarios.senha_provisoria`, `disciplinas.semestre_id`; `db.inserir_semestre(nome, inicio, fim) -> dict`; `db.semestre_ativo() -> dict|None`.

- [ ] Em `criar_tabelas`: criar `semestres` (índice único parcial `ON semestres ((true)) WHERE encerrado_em IS NULL`), `grade`, `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` para `aulas.hora_inicio/hora_fim/status/origem`, `usuarios.senha_provisoria`, `disciplinas.semestre_id`. Trocar a unicidade de `disciplinas.nome` por `UNIQUE(semestre_id, nome)` (descobrir o nome da constraint antiga em `pg_constraint` e remover se existir). Migrar dados: se existem disciplinas sem `semestre_id`, criar "Semestre atual" (hoje-30d..hoje+120d) e ligar todas.
- [ ] `conftest.py`: no `banco_limpo`, depois do TRUNCATE, criar um semestre ativo (nome "Teste", janela ampla, ex.: hoje-30d..hoje+365d) para os testes antigos seguirem válidos; expor fixture `semestre`.
- [ ] `seed.py`: cria semestre ativo antes das disciplinas.
- [ ] `esquema.sql`: espelhar as tabelas novas.
- [ ] Testes: `criar_tabelas()` duas vezes não falha; `semestre_ativo()` devolve o criado; disciplina antiga ganha `semestre_id`.
- [ ] Portão: `pytest` inteiro verde.

### Task 2: Semestres (fase A, parte 1)

**Files:** Create `routers/semestres.py`; Modify `main.py` (include_router, `POST /disciplinas` usa o semestre ativo; 409 "Crie um semestre antes" se não houver), `db.py`, `schemas.py`; Test `tests/test_semestres_grade_agenda.py`.

**Interfaces:** Produces: `POST /semestres`, `GET /semestres`, `GET /semestres/atual`; `db.inserir_disciplina(nome, carga_horaria)` passa a gravar `semestre_id` do ativo (levanta erro claro sem ativo).

- [ ] Rotas conforme spec (409 com ativo existente, 422 `fim <= inicio`, 404 sem ativo). Só professor.
- [ ] Testes: criar OK; segundo ativo 409; fim<=inicio 422; atual 404 sem semestre e 200 com; aluno recebe 403.
- [ ] Portão.

### Task 3: Grade e geração de aulas (fase A, parte 2)

**Files:** Modify `main.py` ou `routers/semestres.py` (rotas de grade), `db.py`, `schemas.py`; Test `tests/test_semestres_grade_agenda.py`.

**Interfaces:** Produces: `PUT/GET /disciplinas/{id}/grade`; `db.salvar_grade(disciplina_id, itens) -> aulas_geradas`.

- [ ] `PUT` substitui a grade e regenera: apagar aulas `origem='grade'`, `data >= hoje`, sem presenças; inserir uma aula por data do semestre que bata com algum item (só `data >= hoje`, ignorando datas onde já existe aula da disciplina), copiando `hora_inicio/hora_fim` do item. `ON CONFLICT (disciplina_id, data) DO NOTHING`.
- [ ] Validação: `hora_fim > hora_inicio` (422), `dia_semana` 1..7 (422), itens duplicados (422), semestre encerrado (409), disciplina inexistente (404).
- [ ] Testes (use datas relativas a hoje, nunca fixas): seg+qua gera N aulas esperadas contando datas; reenviar grade igual não duplica; remover um dia some só as futuras sem presença; aula futura COM presença sobrevive; aula passada sobrevive; lista vazia limpa grade.
- [ ] Portão.

### Task 4: Agenda, aula extra, remarcação, chamada (fase A, parte 3)

**Files:** Create `routers/agenda.py`; Modify `routers/frequencia.py` (chamada), `main.py` (include), `db.py`, `schemas.py`; Test `tests/test_semestres_grade_agenda.py`.

**Interfaces:** Produces: `GET /agenda?data=`, `GET /agenda/mes?mes=`, `POST /disciplinas/{id}/aulas`, `PATCH /aulas/{id}`.

- [ ] `GET /agenda`: itens do spec, ordenados por `hora_inicio` (NULL por último, depois nome). `chamada_feita` = existe presença; `presentes`/`total` coerentes (total = matriculados).
- [ ] `GET /agenda/mes`: formato do spec; `mes` inválido 422.
- [ ] `POST .../aulas`: 409 duplicada ou semestre encerrado; 422 fora do semestre.
- [ ] `PATCH /aulas/{id}`: corpo vazio 422; cancelar/reativar; remarcar 409 com presenças ou conflito de data.
- [ ] Chamada: 409 se a aula da data está `cancelada`; resto igual.
- [ ] Testes: dois cursos no mesmo dia aparecem ordenados por hora; ponto do mês agrupa por dia; cancelar → chamada 409, reativar → chamada 204; remarcar com presença 409 e sem presença 200; extra dentro/fora do semestre.
- [ ] Portão. **Aqui termina a fase A: parar e avisar o orquestrador (deploy do backend entra depois desta tarefa).**

### Task 5: Ciclo de vida (fase B)

**Files:** Modify `main.py`, `routers/avaliacoes.py`, `routers/avisos.py`, `db.py`, `schemas.py`; Test `tests/test_ciclo_de_vida.py`.

- [ ] `PATCH /alunos/{id}` já existe: corpo vazio → 422 (corrige o bug); matrícula duplicada → 409. `PATCH /disciplinas/{id}` e `PATCH /avisos/{id}` novos (corpo não vazio; nome duplicado no semestre → 409).
- [ ] `DELETE /alunos/{aluno_id}/matricular/{disciplina_id}` (204; 404 não matriculado; 409 com nota ou presença); `DELETE /avaliacoes/{id}/notas/{aluno_id}` (204; 404; recalcular média do aluno com a função existente).
- [ ] Testes negativos e positivos de cada rota; média do aluno volta ao valor esperado após apagar a nota.
- [ ] Portão.

### Task 6: Conta do aluno e CSV (fase C)

**Files:** Modify `main.py`, `routers/auth.py`, `auth.py`, `db.py`, `schemas.py`, `routers/frequencia.py`, `routers/avaliacoes.py`; Test `tests/test_conta_aluno.py`.

- [ ] `POST /alunos` aceita `email?`; com e-mail cria usuário aluno com senha provisória (8 chars sem ambíguos, `secrets`), `senha_provisoria=TRUE`; resposta traz `senha_provisoria_texto` só nessa chamada; e-mail duplicado 409 sem criar o aluno (transação única). Sem e-mail: comportamento atual.
- [ ] `POST /alunos/{id}/redefinir-senha` (professor; 404 sem login). `POST /auth/trocar-senha` (senha atual errada 401/403 conforme padrão do `auth.py`; nova < 8 → 422; zera `senha_provisoria`). `/auth/me` devolve `senha_provisoria`.
- [ ] CSV: `GET /alunos/{id}/boletim.csv` e `GET /disciplinas/{id}/frequencia.csv` (UTF-8 com BOM, `;`, cabeçalho em português; `Content-Disposition` com nome de arquivo).
- [ ] Testes: login do aluno novo funciona com a senha provisória; trocar senha e entrar com a nova; senha provisória não aparece em nenhum GET; CSV tem BOM, cabeçalho e linhas esperadas; aluno só baixa o próprio boletim.
- [ ] Portão.

### Task 7: Encerrar semestre (fase D)

**Files:** Modify `routers/semestres.py`, `main.py`, `routers/avaliacoes.py`, `routers/frequencia.py`, `routers/agenda.py`, `db.py`; Test `tests/test_encerramento.py`.

- [ ] `POST /semestres/{id}/encerrar` (409 se já encerrado) e `GET /semestres/{id}/resumo` (spec).
- [ ] Função única `exigir_semestre_aberto(disciplina_id)` (409 "Semestre encerrado") chamada em TODA escrita ligada a disciplina: nota (lançar/limpar), chamada, aula (criar/patch), grade, matrícula/desmatrícula, avaliação (criar/excluir), editar/excluir disciplina.
- [ ] Testes: depois de encerrar, cada escrita acima dá 409 e cada leitura equivalente continua 200; resumo bate com números calculados à mão no teste; novo semestre pode ser criado depois de encerrar e disciplina nasce nele.
- [ ] Portão.

### Task 8: Fecho

- [ ] README: seção curta com as rotas novas e o fluxo (semestre → grade → agenda → chamada → encerrar). `testar_api.sh` só se já listar rotas.
- [ ] `pytest` inteiro verde (58 + novos), `python -c "import main"` limpo.
- [ ] Revisão ampla do branch pelo Codex (`revisao-branch -Base main`) antes de qualquer merge; merge e push só com a palavra do dono.
