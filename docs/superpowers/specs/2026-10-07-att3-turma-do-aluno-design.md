# Atualização 3 do design: turma do aluno e matrícula automática (backend)

Aprovado pelo dono em 07/10/2026 ("back no Codex, front no Sonnet, implemente a att 3"). Complementa `2026-10-07-grade-agenda-backend.md` e `2026-10-07-ia-grade-design.md`. É o CONTRATO que o back e o front (porte do design `Desktop\visua att 3`) seguem em paralelo: nomes de campo, rotas, códigos e textos de erro são exatamente os daqui.

O que o design da atualização 3 pede e o back não tinha: **o aluno pertence a uma turma**. Ao salvar o aluno com turma, ele entra nas disciplinas dessa turma; aluno sem turma não entra automaticamente em disciplina; a tela Alunos vira um hub por turma (cartões com média, frequência e risco, mover aluno de turma, criar turma, matricular e desmatricular por disciplina); criar ou trocar a turma de uma disciplina matricula os alunos da turma. As demais mudanças da atualização 3 são só de front (navegação "Acadêmico", editor único de disciplina embutido, chamada com botão no painel da aula, estados de carregando e erro).

## 1. Modelo

```sql
ALTER TABLE alunos ADD COLUMN IF NOT EXISTS turma_id INTEGER NULL REFERENCES turmas(id) ON DELETE SET NULL;
```
Migração idempotente em `db.criar_tabelas()`, descrita também em `esquema.sql`. A coluna nova nasce nula para os alunos existentes (nada é migrado sozinho).

## 2. Rotas e campos

- `POST /alunos` aceita `turma_id` (opcional, inteiro ou ausente). `PATCH /alunos/{id}` aceita `turma_id` (inteiro, ou `null` para tirar o aluno da turma; ausente = não muda). Turma inexistente: **422** `turma_id não encontrada`.
- `AlunoSaida` e `AlunoCriacaoSaida` ganham `turma_id` e `turma_nome` (nulos quando sem turma). `GET /alunos`, `GET /alunos/{id}`, `GET /disciplinas/{id}/alunos` e `PortalAlunoSaida` (`GET /portal/estado`, `alunos[]`) devolvem os dois campos. O recorte por perfil do portal não muda: o aluno continua recebendo só o próprio registro (agora com a própria turma), o professor os alunos das suas disciplinas, a escola todos.
- `media` deixa de ser editável: `AlunoAtualizacao` não tem mais o campo (campo extra é ignorado como qualquer campo desconhecido; o teste do furo 7.10 aceita ignorado). `AlunoEntrada` pode manter `media` por compatibilidade, mas o valor é ignorado: a média gravada é sempre a calculada pelas notas.
- `PATCH /alunos/{id}` devolve o aluno atualizado como hoje, mais o campo `matriculas_mantidas` (lista, vazia quando não há): disciplinas da turma antiga em que o aluno foi MANTIDO por ter nota ou presença (ver regra R2). Formato: `[{ "disciplina_id": 3, "disciplina_nome": "Algoritmos" }]`.

## 3. Regras de matrícula automática

Valem só para disciplinas do **semestre ativo** (não encerrado). Disciplina sem turma nunca recebe matrícula automática. A matrícula automática é idempotente (`ON CONFLICT DO NOTHING`) e tudo acontece na MESMA transação da operação que a provocou (se falhar, nada muda).

- **R1.** `POST /alunos` com `turma_id`: o aluno é matriculado em todas as disciplinas dessa turma.
- **R2.** `PATCH /alunos/{id}` mudando `turma_id` de A para B (ou para `null`): (a) matricula o aluno em todas as disciplinas de B; (b) desmatricula das disciplinas de A (semestre ativo) em que ele NÃO tem nota nem presença; as que têm histórico ficam e voltam em `matriculas_mantidas`. `turma_id` igual ao atual não faz nada. Matrículas individuais em disciplinas que não são de A nem de B não mudam.
- **R3.** `POST /disciplinas` com `turma_id`: todos os alunos dessa turma são matriculados nela.
- **R4.** `PATCH /disciplinas/{id}` mudando `turma_id` de A para B: matricula todos os alunos de B; dos alunos de A, desmatricula quem não tem nota nem presença NESTA disciplina e mantém quem tem. `turma_id` igual ao atual, ou ausente, não faz nada. Se a disciplina fica sem turma (`null`), ninguém é matriculado nem desmatriculado.
- **R5.** `POST` e `DELETE /alunos/{id}/matricular/{disciplina_id}` continuam permitidos (exceções individuais); as demais regras de matrícula (semestre aberto, nota ou presença impedem desmatricular) não mudam.
- A chamada passa a ter como lista os alunos **matriculados** na disciplina (não os da turma): com a matrícula automática os dois coincidem, e a matrícula individual cobre as exceções. Fazer a API recusar presença de aluno não matriculado (furo 6.4b do mapa) fica para a etapa seguinte, a dos furos; NESTA etapa a chamada não muda no back.

## 4. Seed (`seed.py --apagar-tudo`)

Os alunos do seed ganham turma e as matrículas passam a nascer pela regra da turma (R1/R3), sem matrícula avulsa de fachada: cada turma do seed (1º A, 2º A, 3º A) fica com pelo menos um aluno e cada aluno com a turma que tem disciplina no seed; as notas e presenças de demonstração só existem para disciplinas em que o aluno está matriculado. O Prof. Carlos, a Profa. Marta e a aluna `ana@escola.com` continuam existindo (Ana numa turma que tenha disciplina). O seed continua determinístico, idempotente e sem choque de horário. Atualize `tests/test_seed.py` e os outros testes que dependiam das matrículas antigas, mudando DADOS, nunca enfraquecendo asserção.

## 5. Testes

Banco real, no estilo da suíte. Um arquivo `tests/test_turma_do_aluno.py` cobre R1 a R5 (cada regra com âncora positiva e o negativo ao lado: aluno de outra turma NÃO é matriculado; disciplina sem turma NÃO recebe aluno; histórico mantém a matrícula e aparece em `matriculas_mantidas`; tudo na mesma transação), `turma_id` inválido (422), os campos novos em `/alunos` e `/portal/estado` por perfil (aluno só o próprio), migração idempotente e que `media` não é gravável.

## 6. Fora de escopo desta etapa

Matrícula com data de início e saída; aprovação por disciplina; feriado por turma; professor marcando prova ou informando a própria disponibilidade; copiar semestre; qualquer mudança no front (ele é feito em paralelo contra este contrato).
