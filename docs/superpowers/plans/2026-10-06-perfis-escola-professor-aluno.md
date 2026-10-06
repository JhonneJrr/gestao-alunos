# Perfis Escola / Professor / Aluno Implementation Plan

> **For agentic workers:** execução pelo Codex (papel `implementa`), uma tarefa por despacho; o orquestrador confere o diff, roda a suíte e commita (sem trailer). Steps com `- [ ]`.

**Goal:** separar o backend em três perfis, com o professor restrito às suas disciplinas, conforme o spec.

**Architecture:** o `usuarios.perfil` ganha `escola`; `disciplinas.professor_id` liga um professor; guards em `auth.py` (`exige_escola`, `exige_equipe`, `exigir_professor_da_disciplina`) usados nas rotas existentes; listas filtradas por escopo no SQL (`db.py`). A escola é superconjunto do antigo "professor".

**Tech Stack:** FastAPI, psycopg2, PyJWT, bcrypt, pytest com banco real.

**Spec:** `docs/superpowers/specs/2026-10-06-perfis-escola-professor-aluno-design.md` (LER INTEIRO a cada tarefa; é a fonte da matriz de permissões, dos nomes e dos erros). Contexto anterior: `2026-10-06-fluxo-completo-agenda-design.md`.

## Global Constraints

- Ramo `fase6-fluxo`. Não commitar, não fazer push, não tocar em banco de produção.
- Testes só com `~/.venvs/gestao-alunos/Scripts/python.exe -m pytest` (Postgres de teste já no `.env`). Suíte atual: 232 testes; todos continuam verdes.
- O fixture `prof` do `conftest.py` passa a criar perfil `escola` (superconjunto) para os testes antigos seguirem válidos. Fixtures novos: `escola` (alias do mesmo usuário), `professor_a`, `professor_b` (cada um com sua disciplina), `aluno_logado` já existente.
- Código simples, nível iniciante, sem acento em identificadores, mensagens de erro em português como as atuais.
- Todo 403 de escopo tem teste negativo E um positivo ancorado (professor A na sua disciplina → sucesso; na do professor B → 403). Em listas o professor não recebe 403: não vê o que não é seu.
- Não alterar `regras.py` nem a lógica de média/frequência já consertada.

## Review Focus

- Alguma rota que o professor ainda consegue usar para ler/escrever em disciplina de outro (percorrer TODAS as rotas do spec, incluindo as que só trazem `avaliacao_id` ou `aula_id`).
- Listas e agregados (`/alunos`, `/disciplinas`, `/dashboard`, `/avaliacoes/pendentes`, `/agenda`, `/avisos`, CSV) vazando dados de outro professor.
- Migração `professor → escola` rodando duas vezes sem trocar de novo e sem apagar dados.
- `professor_id` aceitando usuário que não é professor; `null` explícito só válido nesse campo.
- Aviso de professor sem destino, ou destino em disciplina alheia.

---

### Task P1: Esquema, auth, `/auth/me`, professores, vínculo

**Files:** Modify `db.py`, `auth.py`, `schemas.py`, `main.py`, `routers/auth.py`, `seed.py`, `tests/conftest.py`; Create `routers/professores.py`; Test `tests/test_perfis.py` (criar).

**Interfaces:** Produces: `auth.exige_escola`, `auth.exige_equipe`, `auth.exigir_professor_da_disciplina(disciplina_id, usuario)`; `db.professor_da_disciplina(disciplina_id)`; colunas `usuarios.nome`, `disciplinas.professor_id`, `avisos.disciplina_id`, `avisos.autor_id`.

- [ ] Migração idempotente: trocar o CHECK de `usuarios.perfil` para aceitar `escola`; se o CHECK antigo ainda não aceitava `escola`, converter usuários `professor` existentes em `escola` (uma vez); `usuarios.nome`; `disciplinas.professor_id`; `avisos.disciplina_id` e `avisos.autor_id`. Atualizar `esquema.sql`.
- [ ] `auth.py`: os três guards do spec; `pode_ver_aluno` estendido (professor só se o aluno está matriculado em disciplina dele). Trocar `professor = [Depends(auth.exige_professor)]` pelos guards corretos conforme a matriz; mudanças só no que o spec manda nesta tarefa (rotas de escola-exclusiva: semestres, disciplinas CRUD, grade PUT, alunos CRUD, matrícula, professores, `POST /usuarios`). Demais rotas ficam com `exige_equipe` provisório até as próximas tarefas.
- [ ] `routers/professores.py`: `POST /professores`, `GET /professores`, `POST /professores/{id}/redefinir-senha` (escola). `POST/PATCH /disciplinas` aceitam `professor_id` (validação do spec; `null` só no PATCH remove); `DisciplinaSaida` com `professor_id` e `professor_nome`.
- [ ] `/auth/me` devolve `perfil`, `nome`, `senha_provisoria`.
- [ ] `seed.py` conforme o spec (escola, prof@ Carlos, marta@, Redes sem professor); atualizar `test_seed.py` se contava usuários.
- [ ] `conftest.py`: `prof` cria perfil `escola`; fixtures `escola`, `professor_a`, `professor_b`.
- [ ] Testes: criação de professor (senha provisória uma vez, e-mail duplicado 409), listagem com disciplinas, vínculo válido/inválido (usuário aluno ou inexistente), remover com `null`, migração duas vezes, rotas exclusivas da escola devolvem 403 para professor e aluno (negativo) e 2xx para escola (positivo).
- [ ] Portão: `pytest` inteiro verde.

### Task P2: Escopo de leitura (disciplinas, alunos, grade)

**Files:** Modify `main.py`, `routers/semestres.py`, `db.py`; Test `tests/test_perfis.py`.

- [ ] `GET /disciplinas`: escola todas; professor só `professor_id = ele`; aluno só as que cursa. `GET /disciplinas/{id}/alunos` e `GET /disciplinas/{id}/grade`: escola, professor da disciplina, aluno só se cursa (grade) / aluno não vê a lista de alunos.
- [ ] `GET /alunos`: escola todos; professor só alunos matriculados em disciplina dele (paginação, busca e filtros continuam funcionando sobre o conjunto filtrado, totais corretos). `GET /alunos/{id}`: conforme `pode_ver_aluno`.
- [ ] `GET /semestres/atual`: qualquer autenticado. `GET /semestres` e resumo: escola.
- [ ] Testes: professor A lista só as suas disciplinas e só os seus alunos (totais da paginação batem); professor B vê o conjunto dele; escola vê tudo; professor A lendo grade/alunos da disciplina de B → 403; aluno só vê as suas disciplinas.
- [ ] Portão.

### Task P3: Escopo de escrita e leitura da operação (aulas, chamada, notas, CSV)

**Files:** Modify `routers/agenda.py`, `routers/frequencia.py`, `routers/avaliacoes.py`, `routers/dashboard.py`, `db.py`; Test `tests/test_perfis.py`.

- [ ] Aplicar `exigir_professor_da_disciplina` (escola passa) em: aulas extra, `PATCH /aulas/{id}` (resolvendo a disciplina pela aula), chamada (PUT e GET), frequência da turma e CSV, criar/excluir avaliação, listar avaliações, lançar/limpar nota (resolvendo pela avaliação). Boletim e frequência do aluno seguem `pode_ver_aluno`.
- [ ] `GET /agenda` e `GET /agenda/mes`: professor só vê aulas das suas disciplinas.
- [ ] `GET /avaliacoes/pendentes` e `GET /dashboard`: escola inteira; professor calculado só sobre as suas disciplinas e os alunos matriculados nelas.
- [ ] Testes: para CADA rota acima, professor A na disciplina A → sucesso (âncora) e na disciplina B → 403; agenda do dia e do mês de A não contém aula de B (negativo) e contém as de A (positivo); dashboard de A só conta alunos de A com números calculados à mão; escola mantém tudo; aluno recebe 403 nas rotas de equipe.
- [ ] Portão.

### Task P4: Avisos por disciplina

**Files:** Modify `routers/avisos.py`, `schemas.py`, `db.py`; Test `tests/test_perfis.py` e ajustes em `tests/test_avisos.py`.

- [ ] `POST /avisos` com `disciplina_id?`: professor exige `disciplina_id` dele (senão 403/422 conforme spec); escola opcional; grava `autor_id`. `AvisoSaida` traz `disciplina_id`, `disciplina_nome`, `autor_nome`.
- [ ] `GET /avisos`: escola todos; professor gerais + das suas disciplinas; aluno gerais + das que cursa (busca e paginação mantidas).
- [ ] `PATCH/DELETE /avisos/{id}`: escola qualquer; professor só os próprios (403 nos de outros, inclusive os da escola).
- [ ] Testes: cada perfil lista exatamente o conjunto do spec; professor sem destino não cria; professor em disciplina alheia 403; professor não apaga aviso de outro nem geral; escola apaga qualquer; positivos ancorados.
- [ ] Portão.

### Task P5: Fecho

- [ ] README: seção "Perfis" com a matriz resumida, contas do seed e o vínculo professor→disciplina; rotas novas.
- [ ] `pytest` inteiro verde (232 + novos), `python -c "import main"` limpo.
- [ ] Revisão ampla do ramo pelo Codex (`revisao-branch -Base main`, molde do backend) antes de qualquer merge; merge e push só com a palavra do dono.
