# Fluxo completo: semestre, grade, agenda, ciclo de vida, conta do aluno, encerramento

Data: 06/10/2026. Entrega do curso: quinta 08/10. Backend primeiro; o front é desenhado no Claude Design e conectado no fim.

## Problema

Hoje uma aula só nasce quando se salva a chamada (`aulas` = disciplina + data). Disciplina nova não tem dia. O calendário só pinta dias que já têm chamada, sempre dentro de UMA disciplina; não existe visão do dia com várias disciplinas. Faltam também editar, desmatricular, corrigir nota, login do aluno e fechamento.

## Decisões fechadas (não reabrir)

- Grade semanal gera as aulas do semestre (sem aula avulsa como único modo).
- Semestre único da escola (um ativo por vez); disciplinas pertencem a ele.
- Frequência vira Agenda: "Hoje" por horário + calendário do mês com um ponto por disciplina.
- Ordem: A → deploy do backend → B → C → D. Se apertar, D cai primeiro, depois extras da C.
- Sem validação de choque de horário (professores não são ligados a disciplinas).

## Modelo de dados

Migração por `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` (padrão do `db.py`), idempotente.

- `semestres(id, nome VARCHAR(40) NOT NULL, inicio DATE NOT NULL, fim DATE NOT NULL CHECK (fim > inicio), encerrado_em TIMESTAMP NULL)`. Ativo = `encerrado_em IS NULL`; índice único parcial garante no máximo um ativo.
- `disciplinas.semestre_id INTEGER REFERENCES semestres(id)`. Troca `UNIQUE(nome)` por `UNIQUE(semestre_id, nome)`. Migração dos dados existentes: cria o semestre "Semestre atual" (hoje-30d até hoje+120d) e liga todas as disciplinas a ele.
- `grade(id, disciplina_id → disciplinas ON DELETE CASCADE, dia_semana SMALLINT CHECK 1..7 (ISO, 1=segunda), hora_inicio TIME, hora_fim TIME CHECK hora_fim > hora_inicio, UNIQUE(disciplina_id, dia_semana, hora_inicio))`.
- `aulas` ganha `hora_inicio TIME NULL`, `hora_fim TIME NULL`, `status VARCHAR(10) NOT NULL DEFAULT 'agendada' CHECK IN ('agendada','cancelada')`, `origem VARCHAR(5) NOT NULL DEFAULT 'extra' CHECK IN ('grade','extra')`. Mantém `UNIQUE(disciplina_id, data)` (uma aula por disciplina por dia).
- `usuarios.senha_provisoria BOOLEAN NOT NULL DEFAULT FALSE`.

## Fase A: semestre, grade, agenda, chamada pelo dia

- `POST /semestres` (professor) `{nome, inicio, fim}` → 201. 409 se já existe semestre ativo. 422 se fim <= inicio.
- `GET /semestres` (professor) → lista, mais recente primeiro. `GET /semestres/atual` → ativo ou 404.
- `PUT /disciplinas/{id}/grade` (professor) `{itens: [{dia_semana, hora_inicio, hora_fim}]}`. Substitui a grade. Regenera aulas: apaga aulas `origem='grade'` com `data >= hoje` e SEM presenças; cria uma aula por data do semestre que bate com algum item (ignora datas passadas e datas onde a disciplina já tem aula). 409 se semestre encerrado. Lista vazia limpa a grade. Devolve a grade e `aulas_geradas`.
- `GET /disciplinas/{id}/grade` (qualquer usuário autenticado).
- `GET /agenda?data=AAAA-MM-DD` (professor) → aulas do dia de todas as disciplinas, ordenadas por `hora_inicio`: `{aula_id, disciplina_id, disciplina_nome, data, hora_inicio, hora_fim, status, origem, chamada_feita, presentes, total}`. `chamada_feita` = existe alguma presença na aula; `total` = alunos matriculados.
- `GET /agenda/mes?mes=AAAA-MM` (professor) → `[{data, aulas: [{aula_id, disciplina_id, disciplina_nome, status, chamada_feita}]}]` só dos dias com aula.
- `POST /disciplinas/{id}/aulas` (professor) `{data, hora_inicio?, hora_fim?}` → aula extra (`origem='extra'`). 409 se já há aula nessa data ou semestre encerrado. 422 se data fora do semestre.
- `PATCH /aulas/{id}` (professor) `{status?, data?, hora_inicio?, hora_fim?}`, corpo não vazio. Cancelar = `status='cancelada'` (sem apagar; volta com `agendada`). Remarcar (`data`) dá 409 se a aula já tem presenças ou se a disciplina já tem aula na data nova.
- A chamada existente (`PUT /disciplinas/{id}/chamada`) continua pela `data`; passa a dar 409 se a aula da data estiver `cancelada` ou o semestre encerrado. Se não houver aula na data, cria como `extra` (compatível com os testes atuais).
- Os percentuais de frequência não mudam: continuam contando só aulas com presença registrada (regra atual, `regras.py` intocado). Aula cancelada nunca tem presença, então fica fora; aula agendada sem chamada ainda não pesa.

## Fase B: ciclo de vida

- `PATCH /alunos/{id}` `{nome?, idade?, matricula?}`; corpo vazio → 422 (fecha o bug do PATCH vazio). Matrícula duplicada → 409.
- `PATCH /disciplinas/{id}` `{nome?, carga_horaria?}`; nome duplicado no semestre → 409.
- `PATCH /avisos/{id}` `{titulo?, mensagem?, data?}`.
- `DELETE /alunos/{aluno_id}/matricular/{disciplina_id}` → 204. 409 "aluno já tem notas ou frequência" se houver nota ou presença nessa disciplina. 404 se não matriculado.
- `DELETE /avaliacoes/{avaliacao_id}/notas/{aluno_id}` → 204; 404 se não havia nota.

## Fase C: conta do aluno e exportação

- `POST /alunos` aceita `email?`. Com e-mail, cria o usuário (perfil aluno) com senha provisória aleatória (8 caracteres, sem ambíguos), `senha_provisoria=TRUE`, e responde `senha_provisoria_texto` UMA vez. E-mail duplicado → 409.
- `POST /alunos/{id}/redefinir-senha` (professor) → nova senha provisória (texto devolvido uma vez); 404 se o aluno não tem login.
- `POST /auth/trocar-senha` `{senha_atual, senha_nova}` (qualquer usuário); `senha_nova` mínimo 8 caracteres; zera `senha_provisoria`. `/auth/me` passa a devolver `senha_provisoria`.
- `GET /alunos/{id}/boletim.csv` (quem pode ver o aluno) e `GET /disciplinas/{id}/frequencia.csv` (professor): CSV UTF-8 com BOM, separador `;`.

## Fase D: encerrar semestre

- `POST /semestres/{id}/encerrar` (professor) → grava `encerrado_em`. 409 se já encerrado. Depois disso, qualquer escrita em disciplinas do semestre (nota, chamada, aula, grade, matrícula, avaliação) → 409 "Semestre encerrado"; leitura segue livre.
- `GET /semestres/{id}/resumo` (professor) → por disciplina: alunos, média da turma, frequência média, aprovados, reprovados (regra existente: média >= 6 e frequência >= 75%).

## Erros e contrato

Mesmo formato de erro atual (`detail`). Datas em ISO. Horas `HH:MM`. Todos os `GET` de lista novos ordenados de forma determinística.

## Testes (pytest, banco real, padrão atual)

Um arquivo por fase em `tests/`: `test_semestres_grade_agenda.py`, `test_ciclo_de_vida.py`, `test_conta_aluno.py`, `test_encerramento.py`. Cada regra com 409/422/404 tem teste negativo E um positivo ancorado (o mesmo dado funciona na condição oposta). Portão: `pytest` inteiro verde (hoje 58) mais os novos.

## Fora de escopo

Professor por disciplina; choque de horário; justificativa de falta; notificações; importação CSV; auditoria; vários semestres ativos.

## Definição de pronto de cada fase

Rotas acima respondendo conforme o texto, testes da fase verdes, suíte inteira verde, commit de uma linha sem trailer. Front só no fim, em cima do desenho do Claude Design.
