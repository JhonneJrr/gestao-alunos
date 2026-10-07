# Estado do portal (endpoint agregador) + ajustes para o front novo

> **Para o implementador (Codex, papel `implementa`):** uma tarefa por despacho; o orquestrador confere o diff, roda a suíte e commita (sem trailer). Steps com `- [ ]`.

**Goal:** o front novo (canvas aprovado) mostra um estado rico (alunos, disciplinas com grade, matrículas, avaliações, notas, aulas com chamada, avisos, métricas) que hoje exigiria dezenas de GETs. Esta fase dá ao backend UM endpoint `GET /portal/estado` que devolve esse estado **já recortado pelo perfil**, mais três ajustes de contrato que o front exige.

**Architecture:** o endpoint só COMPÕE funções de `db.py` que as rotas existentes já usam (elas já aplicam o escopo escola/professor/aluno); nenhuma regra de escopo nova em SQL se puder ser evitada. Números (média, frequência, situação) vêm de `regras.py` + as mesmas funções de `db.py` que `/alunos/{id}/boletim`, `/frequencia` e `/situacao` usam. O front trata esses números como a verdade.

**Tech Stack:** FastAPI, psycopg2 (SQL puro), pytest com banco real.

## Global Constraints

- Ramo `fase6-fluxo`. Não commitar, não fazer push, não tocar em banco de produção.
- Testes só com `~/.venvs/gestao-alunos/Scripts/python.exe -m pytest` (Postgres de teste já no `.env`; o orquestrador ja confirmou que ele esta no ar; NAO rode pg_isready (nao existe no seu PATH); se um teste falhar por conexao recusada, pare e diga). Suíte atual: 307 testes; todos continuam verdes. Rode **só os testes tocados** durante o trabalho e a suíte inteira UMA vez, no FIM da tarefa (leva uns 12 minutos; não a rode antes de ter o código escrito).
- Não alterar `regras.py`. Migração idempotente em `db.criar_tabelas()` (padrão atual) e espelhada em `esquema.sql`.
- Código simples, nível iniciante, sem acento em identificadores, mensagens de erro em português.
- Todo teste de escopo tem âncora positiva (o dono dos dados VÊ) e negativa (o outro NÃO vê). Dois professores A e B com disciplinas distintas e um aluno matriculado nas duas (o caso que vazou na revisão anterior).
- Nomes de campo: `snake_case`, iguais aos dos schemas existentes quando o campo já existe.

## Review Focus

- Vazamento entre professores via aluno compartilhado: o professor A NUNCA recebe nota, avaliação, aula, chamada, média ou frequência de disciplina do professor B, nem e-mail de aluno que não é dele.
- O aluno recebe só o que é dele (um aluno, as disciplinas que cursa, as notas dele, a presença dele na chamada, avisos aplicáveis) e `professores`/`semestres_encerrados` vazios.
- As métricas do endpoint batem número a número com `/alunos/{id}/situacao`, `/boletim` e `/frequencia` do mesmo perfil.
- Sem semestre ativo: `semestre` vem como o último encerrado (ou `null`), nada de 404.
- `remarcada_de` preserva a PRIMEIRA data original quando a aula é remarcada duas vezes.

---

### Task B1: `GET /portal/estado`

**Files:** Create `routers/portal.py`; Modify `main.py` (include_router), `schemas.py`, `db.py` (só funções de leitura novas que faltarem); Test `tests/test_portal_estado.py` (criar).

**Perfis:** E, P, A (qualquer autenticado); resposta recortada por perfil como abaixo. Senha provisória NUNCA aparece (nem `senha_provisoria_texto`).

**Resposta** (`PortalEstadoSaida`):

```
{
  "usuario":   {"id","email","perfil","nome","aluno_id","senha_provisoria"},   # igual ao /auth/me
  "semestre":  SemestreSaida | null,     # o ativo; se não há ativo, o último encerrado (maior encerrado_em); senão null
  "semestres_encerrados": [              # só escola; professor e aluno: []
     {"id","nome","inicio","fim","encerrado_em",
      "resumo": [ <mesmos itens de GET /semestres/{id}/resumo> ]} ],
  "professores": [{"id","nome","email"}],   # escola: todos; professor: só ele; aluno: []
  "alunos": [{"id","nome","matricula","idade","media","email","semestre_historico"}],
  "disciplinas": [{"id","nome","carga_horaria","professor_id","professor_nome",
                   "grade":[{"dia_semana","hora_inicio","hora_fim"}]}],
  "matriculas": [{"aluno_id","disciplina_id"}],
  "avaliacoes": [{"id","disciplina_id","nome","peso"}],
  "notas":      [{"aluno_id","avaliacao_id","valor"}],     # só notas lançadas (valor não nulo)
  "aulas": [{"id","disciplina_id","data","hora_inicio","hora_fim","status","origem",
             "remarcada_de","chamada_feita",
             "chamada": [{"aluno_id","presente"}] | null}],
  "avisos": [{"id","titulo","mensagem","data","disciplina_id","disciplina_nome",
              "autor_id","autor_nome"}],
  "metricas": [{"aluno_id","media_geral","frequencia_geral","aprovado",
                "disciplinas":[{"disciplina_id","media","parcial","frequencia"}]}]
}
```

**Recorte por perfil** (reuse as consultas com escopo das rotas existentes; não reinvente):

- **Escola:** tudo. `alunos` = todos os alunos (sem paginação). `email` = e-mail do usuário vinculado ao aluno (`usuarios.aluno_id`) ou `null`. `semestre_historico` = nome de um semestre ENCERRADO em que o aluno tem matrícula, ou `null` (é o que impede excluir o aluno hoje: ver a regra do `DELETE /alunos/{id}` em `main.py`).
- **Professor:** só disciplinas com `professor_id = ele`; `matriculas`/`alunos`/`avaliacoes`/`notas`/`aulas` só dessas disciplinas e dos alunos matriculados nelas; `avisos` = o que `GET /avisos` já devolve para ele; `metricas` calculadas SÓ sobre as disciplinas dele (a mesma escopagem que `/alunos/{id}/boletim|frequencia|situacao` já aplica ao professor). `professores` = `[ele]`. `email` do aluno só para alunos dele.
- **Aluno:** `alunos` = `[ele]` (`email` = o próprio); `disciplinas` = as que cursa; `matriculas` só dele; `avaliacoes` das disciplinas dele; `notas` só dele; `aulas` das disciplinas dele com `chamada` = só a linha dele (`[{"aluno_id": ele, "presente": ...}]`) ou `null` se não houve chamada, nunca a de colegas; `avisos` como em `GET /avisos` para ele; `metricas` = só a dele.
- `chamada_feita` = existe alguma presença gravada para a aula (igual ao `/agenda`). `chamada` = lista completa de presenças da aula (escola/professor) ou `null` se `chamada_feita` é falso.
- `grade` ordenada por `dia_semana`, `hora_inicio`. `aulas` ordenadas por `data`, `hora_inicio` (NULL por último), `id`.
- `metricas[].disciplinas[].frequencia` e `frequencia_geral` em **percentual 0–100** (como a API já faz), `media`/`media_geral` 0–10, `aprovado` true/false/null como em `/situacao`.

- [ ] Schemas Pydantic em `schemas.py` (nomes `PortalEstadoSaida` e aninhados); rota em `routers/portal.py`; `main.py` inclui o router.
- [ ] Funções de leitura novas em `db.py` só onde nenhuma existente serve (ex.: listar todas as aulas com detalhe por conjunto de disciplinas; presenças por conjunto de aulas; e-mail por aluno). Elas recebem o CONJUNTO de `disciplina_id` já escopado, nunca recalculam escopo.
- [ ] Testes (`tests/test_portal_estado.py`): escola vê tudo e os números batem com `/alunos/{id}/situacao`, `/boletim`, `/frequencia`; professor A só vê o dele (âncora positiva) e NÃO vê nada de B nem e-mail de aluno só de B (negativa), incluindo o aluno compartilhado: as notas e a frequência dele em B não aparecem para A; aluno só o dele e sem chamada de colegas; sem semestre ativo devolve o último encerrado; professor sem disciplina recebe listas vazias (200); 401 sem token; `senha_provisoria_texto` ausente em qualquer resposta.
- [ ] Portão: `pytest` inteiro verde.

### Task B2: `aulas.remarcada_de`

**Files:** Modify `db.py`, `schemas.py`, `esquema.sql`, `routers/agenda.py` se preciso; Test `tests/test_semestres_grade_agenda.py` (ou arquivo novo).

- [ ] Coluna `aulas.remarcada_de DATE NULL` (`ADD COLUMN IF NOT EXISTS`). No `PATCH /aulas/{id}` que muda `data`, se `remarcada_de` está nulo grava a data ANTIGA; se já tem valor, mantém (preserva a primeira original).
- [ ] Expor `remarcada_de` em `AulaDetalheSaida`, `AgendaItem` e no `aulas[]` do `/portal/estado` (Task B1 já o lista; ligue aqui).
- [ ] Testes: remarcar uma vez grava a data antiga; remarcar de novo mantém a PRIMEIRA; aula nunca remarcada tem `null`; a coluna existe depois de `criar_tabelas()` duas vezes seguidas.
- [ ] Portão: `pytest` inteiro verde.

### Task B3: e-mail/acesso do aluno no `PATCH /alunos/{id}`

**Files:** Modify `main.py`, `schemas.py`, `db.py`; Test `tests/test_conta_aluno.py`.

- [ ] `AlunoAtualizacao` ganha `email: Optional[str]` (3–120). Regras: omitido → nada muda; igual ao atual → nada muda; diferente e não vazio → se o aluno NÃO tem usuário, cria usuário `aluno` com senha provisória (mesmo mecanismo do `POST /alunos`); se TEM, troca o e-mail do usuário e gera nova senha provisória; em ambos os casos a resposta traz `senha_provisoria_texto` (UMA vez; use o schema `AlunoCriacaoSaida` ou equivalente). E-mail já usado por outro usuário → 409 sem alterar nada (transação única). `email` vazio ou `null` → 422 "Informe um e-mail válido." (não há como remover acesso nesta fase).
- [ ] O corpo continua rejeitando corpo vazio com 422 como hoje; só escola pode (já é assim).
- [ ] Testes: aluno sem acesso ganha acesso e o login funciona com a senha devolvida; troca de e-mail gera nova senha e o login antigo deixa de funcionar; duplicado 409 e o aluno fica intacto; mesmo e-mail não gera senha nova; vazio 422; professor recebe 403.
- [ ] Portão: `pytest` inteiro verde.

### Task B4: Fecho

- [ ] README: rota `GET /portal/estado` na tabela (E, P, A) com uma frase, mais `remarcada_de` e o `email` do `PATCH /alunos/{id}`. Conferir a tabela contra `main.app.openapi()`.
- [ ] `pytest` inteiro verde, `python -c "import main"` limpo.
- [ ] Revisão do ramo pelo Codex (`revisao-branch -Base main`, molde do backend com foco em vazamento entre perfis) antes de qualquer merge; merge e push só com a palavra do dono.
