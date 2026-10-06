# Perfis: Escola, Professor e Aluno

Data: 06/10/2026. Complementa `2026-10-06-fluxo-completo-agenda-design.md` (fase 6, já no ramo `fase6-fluxo`). Este spec continua nesse ramo.

## Problema

Hoje existe um único perfil "professor" com poder total: qualquer professor vê e altera tudo, inclusive aulas, notas e chamadas de disciplinas de outros professores. A escola (quem define semestre, disciplinas, horários, alunos) e o professor (quem dá aula) são o mesmo papel.

## Decisões fechadas (não reabrir)

- Três perfis: **escola**, **professor**, **aluno**.
- **Um professor por disciplina** (`disciplinas.professor_id`), definido pela escola; pode ficar vazio até a escola atribuir.
- **A escola define a grade** (dias e horários) e é a única que cria disciplina, aluno, matrícula, semestre e conta de professor.
- **A escola mantém todos os poderes que o "professor" tem hoje** (superconjunto; pode lançar chamada e nota se o professor faltar). O "professor" vira a versão restrita. Isso preserva os 232 testes: o fixture `prof` passa a criar perfil `escola`.
- O professor só enxerga e altera o que pertence às suas disciplinas; o aluno só o que é dele (como hoje).
- Sem choque de horário entre disciplinas (regra anterior mantida).

## Matriz de permissões

| Recurso | Escola | Professor | Aluno |
|---|---|---|---|
| Semestre: criar, encerrar, resumo | ✅ | ❌ | ❌ |
| Semestre: `GET /semestres/atual` | ✅ | ✅ | ✅ |
| Disciplina: criar, editar, excluir, definir professor | ✅ | ❌ | ❌ |
| Disciplina: listar e ver | todas | só as suas | só as que cursa |
| Grade: salvar | ✅ | ❌ | ❌ |
| Grade: ver | ✅ | só as suas | só as que cursa |
| Aluno: criar, editar, excluir, redefinir senha | ✅ | ❌ | ❌ |
| Aluno: listar e ver | todos | só matriculados nas suas disciplinas | só o próprio |
| Matricular e desmatricular | ✅ | ❌ | ❌ |
| Professor: criar, listar, redefinir senha | ✅ | ❌ | ❌ |
| Agenda (dia e mês), aulas extra, cancelar, remarcar | todas | só das suas disciplinas | ❌ |
| Chamada (gravar e ver), frequência da turma, CSV de frequência | todas | só das suas | ❌ |
| Avaliações e notas (criar, excluir, lançar, limpar) | todas | só das suas disciplinas | ❌ |
| Boletim e frequência de um aluno | todos | só alunos das suas disciplinas | só o próprio |
| Avisos: criar | geral ou de qualquer disciplina | só de disciplina sua | ❌ |
| Avisos: ler | todos | gerais + das suas disciplinas | gerais + das disciplinas que cursa |
| Avisos: editar e excluir | todos | só os que ele criou | ❌ |
| Dashboard e avaliações pendentes | escola inteira | só das suas disciplinas | ❌ |

Sem permissão sobre um recurso que existe → **403** `"Sem permissão para esta disciplina"` (ou `"Sem permissão"`). Recurso inexistente → 404 como hoje. Em listas, o escopo filtra (o professor não recebe 403, só não vê o que não é seu).

## Modelo de dados

Migração idempotente no padrão do `db.py`.

- `usuarios.perfil` passa a aceitar `'escola'`, `'professor'`, `'aluno'` (trocar o CHECK). **Migração dos dados:** na primeira execução (CHECK ainda sem `'escola'`), todo usuário `professor` existente vira `escola` (tinha poder total).
- `usuarios.nome VARCHAR(100) NULL` (escola e professor têm nome; aluno usa `alunos.nome`).
- `disciplinas.professor_id INTEGER NULL REFERENCES usuarios(id) ON DELETE SET NULL`. Só aceita usuário de perfil `professor` (422 se não for; 404 se não existe).
- `avisos.disciplina_id INTEGER NULL REFERENCES disciplinas(id) ON DELETE CASCADE` (NULL = aviso geral) e `avisos.autor_id INTEGER NULL REFERENCES usuarios(id) ON DELETE SET NULL`.

## Rotas novas e alteradas

- `POST /professores` (escola) `{nome, email}` → cria usuário `professor` com senha provisória (mesmo mecanismo da conta do aluno; texto devolvido UMA vez em `senha_provisoria_texto`). E-mail duplicado 409.
- `GET /professores` (escola) → `[{id, nome, email, disciplinas: [{id, nome}]}]`.
- `POST /professores/{id}/redefinir-senha` (escola) → nova senha provisória; 404 se não for professor.
- `POST /disciplinas` e `PATCH /disciplinas/{id}` (escola) aceitam `professor_id` (int ou, no PATCH, `null` explícito para REMOVER o professor; este é o único campo em que `null` é válido). `DisciplinaSaida` passa a trazer `professor_id` e `professor_nome`.
- `GET /disciplinas`, `GET /disciplinas/{id}/alunos`, `GET /disciplinas/{id}/grade`, `GET /alunos`, `GET /alunos/{id}`: escopo da matriz.
- Todas as rotas de escrita e leitura de agenda, aulas, chamada, frequência, avaliações, notas, CSV e pendentes: guard `exigir_professor_da_disciplina(disciplina_id)` (escola passa; professor só se `disciplinas.professor_id == usuario.id`), resolvendo a disciplina pela avaliação ou pela aula quando a rota só traz esse id.
- `GET /agenda` e `GET /agenda/mes`: professor recebe só aulas das suas disciplinas.
- Avisos: `POST /avisos` aceita `disciplina_id?` (professor: obrigatório e tem de ser dele, senão 403; escola: opcional). `GET /avisos` filtra por perfil; `AvisoSaida` traz `disciplina_id`, `disciplina_nome`, `autor_nome`. `PATCH/DELETE /avisos/{id}`: escola qualquer; professor só os próprios (403).
- `GET /dashboard` e `GET /avaliacoes/pendentes`: escola inteira; professor calculado só sobre os alunos matriculados nas suas disciplinas e as suas avaliações.
- `/auth/me` devolve `perfil`, `nome` (usuário ou aluno), e `senha_provisoria`.
- `auth.py`: `exige_escola`, `exige_equipe` (escola ou professor; substitui o `exige_professor` atual onde a rota continua aberta à equipe), `pode_ver_aluno` estendido (professor só se o aluno está em disciplina dele).
- `POST /usuarios` (já existente) fica restrito à escola e aceita os três perfis.

## Dados de demonstração (seed)

`escola@escola.com` (escola, "Secretaria"), `prof@escola.com` ("Prof. Carlos", Python e Banco de Dados), `marta@escola.com` ("Profa. Marta", Algoritmos), Redes sem professor (mostra o estado "sem professor"), alunos como hoje. Senha `escola123` para todos.

## Testes

Arquivo novo `tests/test_perfis.py` mais ajustes nos existentes (o fixture `prof` cria perfil `escola`; fixtures novos `escola`, `professor_a`, `professor_b` com disciplinas distintas). Cada regra com teste negativo E positivo ancorado (professor A faz na sua disciplina → 200; na do professor B → 403). Obrigatórios: isolamento de agenda, chamada, nota, avaliação, CSV e aviso entre dois professores; listas filtradas (`/alunos`, `/disciplinas`, `/dashboard`); aluno sem acesso a rotas de equipe; escola com todos os poderes antigos; migração de `professor`→`escola`; `professor_id` rejeita usuário que não é professor; remover professor com `null`.

## Fora de escopo

Vários professores por disciplina; sala; choque de horário; perfis de coordenação; permissões configuráveis; notificações.

## Pronto quando

Matriz respondendo conforme a tabela, suíte inteira verde (232 + novos), revisão do ramo pelo Codex sem achado crítico, commits de uma linha sem trailer.
