# Grade e agenda: turmas, salas, calendário e pedidos de aula extra (backend)

Aprovado pelo dono em 07/10/2026. Este documento é o CONTRATO da API: o front (porte do canvas "Grade e Agenda" do Claude Design) é escrito em paralelo contra ele. Rotas, nomes de campo, códigos e textos de erro são exatamente os daqui. Complementa `2026-10-07-ia-grade-design.md` (já implementado neste repositório: horários ocupados do professor, choque de grade, `POST /ia/grade`).

Princípios: SQL puro com psycopg2 no estilo de `db.py`; rotas no estilo de `routers/`; migração idempotente em `db.criar_tabelas()` (nunca apagar dado existente) e as tabelas também em `esquema.sql`; mensagens de erro em português do Brasil, exatamente como abaixo; nada de dependência nova; todo comportamento exigido tem teste (banco real, como a suíte atual).

## 1. Modelo de dados

```sql
CREATE TABLE IF NOT EXISTS turmas (id SERIAL PRIMARY KEY, nome VARCHAR(40) NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS salas  (id SERIAL PRIMARY KEY, nome VARCHAR(60) NOT NULL UNIQUE);

ALTER TABLE disciplinas ADD COLUMN IF NOT EXISTS turma_id INTEGER NULL REFERENCES turmas(id) ON DELETE SET NULL;
ALTER TABLE disciplinas ADD COLUMN IF NOT EXISTS sala_id  INTEGER NULL REFERENCES salas(id)  ON DELETE SET NULL;
ALTER TABLE grade       ADD COLUMN IF NOT EXISTS sala_id  INTEGER NULL REFERENCES salas(id)  ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS eventos (
    id SERIAL PRIMARY KEY,
    tipo VARCHAR(20) NOT NULL CHECK (tipo IN ('prova','entrega','evento','gincana','reuniao','conselho','feriado','bimestre')),
    titulo VARCHAR(120) NOT NULL,
    data DATE NOT NULL,
    fim DATE NULL,                         -- NULL = um dia só
    hora_inicio TIME NULL, hora_fim TIME NULL,   -- ambos NULL ou ambos preenchidos, fim > inicio
    todas_turmas BOOLEAN NOT NULL DEFAULT TRUE,
    disciplina_id INTEGER NULL REFERENCES disciplinas(id) ON DELETE SET NULL,
    descricao VARCHAR(500) NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS eventos_turmas (
    evento_id INTEGER NOT NULL REFERENCES eventos(id) ON DELETE CASCADE,
    turma_id  INTEGER NOT NULL REFERENCES turmas(id)  ON DELETE CASCADE,
    PRIMARY KEY (evento_id, turma_id)
);

CREATE TABLE IF NOT EXISTS pedidos_aula (
    id SERIAL PRIMARY KEY,
    professor_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    disciplina_id INTEGER NOT NULL REFERENCES disciplinas(id) ON DELETE CASCADE,
    data DATE NOT NULL, hora_inicio TIME NOT NULL, hora_fim TIME NOT NULL CHECK (hora_fim > hora_inicio),
    sala_id INTEGER NULL REFERENCES salas(id) ON DELETE SET NULL,
    motivo VARCHAR(300) NOT NULL,
    status VARCHAR(10) NOT NULL DEFAULT 'pendente' CHECK (status IN ('pendente','aprovada','recusada','sugestao')),
    resposta VARCHAR(300) NOT NULL DEFAULT '',
    sug_data DATE NULL, sug_hora_inicio TIME NULL, sug_hora_fim TIME NULL, sug_sala_id INTEGER NULL REFERENCES salas(id) ON DELETE SET NULL,
    aula_id INTEGER NULL REFERENCES aulas(id) ON DELETE SET NULL,   -- aula extra criada na aprovação
    criado_em TIMESTAMP NOT NULL DEFAULT now()
);
```

Detalhes:
- A restrição única de disciplina hoje é `UNIQUE (semestre_id, nome)`. Troque por unicidade de `(semestre_id, turma_id, nome)` tratando `turma_id` nulo como um valor só (por exemplo, índice único em `(semestre_id, COALESCE(turma_id, 0), nome)`), na migração idempotente, sem quebrar os testes que esperam 409 "Disciplina já cadastrada" para o mesmo nome no mesmo semestre sem turma.
- `sigla` NÃO é coluna: o front a calcula (iniciais do nome).
- A turma do aluno NÃO é coluna: as turmas de um aluno são as `turma_id` das disciplinas em que ele está matriculado (`matriculas`).
- IDs são inteiros; o front converte para texto quando precisar.
- Aula extra: `aulas.origem` já distingue `'grade'` e `'extra'` (veja `db.inserir_aula` e `POST /disciplinas/{id}/aulas`). Aprovar um pedido cria uma aula com `origem = 'extra'` e guarda `aula_id`; assim a chamada já funciona nela.

## 2. Turmas e salas

- `GET /turmas` e `GET /salas`: qualquer perfil autenticado; lista `[{ "id": 1, "nome": "1º A" }]` ordenada por `nome`.
- `POST /turmas` e `POST /salas` (só escola): `{ "nome": "..." }`, 1 a 40 (turma) ou 60 (sala) caracteres; 201 com o item; 409 `Turma já cadastrada` / `Sala já cadastrada` para nome repetido (sem diferenciar maiúsculas).
- Sem PATCH/DELETE (fora de escopo).

### Disciplinas e grade ganham turma e sala

- `DisciplinaEntrada` / `DisciplinaAtualizacao` aceitam `turma_id` e `sala_id` (opcionais, inteiros ou ausentes; 422 `turma_id não encontrada` / `sala_id não encontrada` se o id não existir). `DisciplinaSaida` devolve `turma_id`, `sala_id`, `turma_nome`, `sala_nome` (nulos quando não há).
- `GradeItem` ganha `sala_id` opcional. `GET /disciplinas/{id}/grade` e `PUT /disciplinas/{id}/grade` devolvem `sala_id` em cada item (nulo quando não há; "sala efetiva" do item = `sala_id` do item ou, se nulo, `sala_id` da disciplina). Mudar a restrição de itens duplicados continua por `(dia_semana, hora_inicio)`.
- `PortalDisciplinaSaida` herda tudo isso.

### Regra de choque (estende `regras.choque_grade`)

Ao salvar a grade (`PUT /disciplinas/{id}/grade`), ao trocar o professor/turma/sala de uma disciplina (`PATCH /disciplinas/{id}`) e ao criar disciplina com grade já existente (não se aplica: criação não tem grade), o servidor confere cada item da grade candidata, nesta ordem, contra:

1. `professor_ocupacoes` do professor da disciplina (mensagem atual, sem mudança).
2. As grades das OUTRAS disciplinas do mesmo semestre. Para cada item que se sobrepõe no mesmo dia (encostar não é choque), o motivo é, nesta ordem de prioridade, o primeiro que valer:
   - mesmo professor (não nulo): `{professor} já dá {disciplina} neste horário ({dia}, {ini}–{fim}).`
   - mesma turma (não nula): `{turma} já tem {disciplina} neste horário ({dia}, {ini}–{fim}).`
   - mesma sala efetiva (não nula): `{sala} já está com {disciplina} · {turma da outra, ou "sem turma"} neste horário ({dia}, {ini}–{fim}).`
   (`{dia}` em minúsculas por extenso como hoje: segunda, terça…; as horas são as da OUTRA grade.)
3. Janela da escola e dias úteis (novo, no servidor): item fora de `08:00`–`17:10` → `Fora da janela da escola (08:00 às 17:10).`; `dia_semana` 6 ou 7 → `Escolha um dia de segunda a sexta.`. Estas duas valem para `PUT grade`; vêm ANTES dos choques. O seed e os testes atuais que usam grade devem continuar válidos; ajuste DADOS de teste que usem sábado/domingo ou horário fora da janela, sem enfraquecer o que provam, e liste no relatório.

Choque → **409** com `detail` = a mensagem, nada gravado. Se o aviso mencionar mais de um problema, só o primeiro.
O `PUT /professores/{id}/ocupacoes` continua conferindo ocupação × grade (agora usa a regra de professor; a regra de turma/sala não se aplica a ocupação).

## 3. Calendário (eventos)

Item de evento (entrada e saída), campos exatamente assim:

```json
{ "id": 7, "tipo": "prova", "titulo": "P2 de Python", "data": "2026-10-13", "fim": null,
  "hora_inicio": "08:00", "hora_fim": "09:40", "todas_turmas": false, "turma_ids": [1],
  "disciplina_id": 1, "descricao": "Conteúdo: funções, listas e dicionários." }
```
`fim` é `null` quando o evento dura um dia só; `hora_inicio`/`hora_fim` são `null` quando não há horário; `turma_ids` vem vazio quando `todas_turmas` é verdadeiro.

- `GET /eventos`: recortado por perfil (a regra mora no servidor): escola recebe todos; professor recebe os com `todas_turmas` ou com alguma turma entre as turmas das suas disciplinas; aluno, o mesmo recorte com as turmas das disciplinas em que está matriculado. Ordenado por `data`, `hora_inicio`, `id`. Aceita `?de=AAAA-MM-DD&ate=AAAA-MM-DD` opcionais (eventos que intersectam o intervalo).
- `POST /eventos` (só escola), 201. `PATCH /eventos/{id}` (só escola; campos opcionais; conjunto resultante revalidado). `DELETE /eventos/{id}` (só escola), 204. 404 `Evento não encontrado`.
- Validação (422 com o texto exato em `detail`, uma string): `Dê um título ao evento.` (título vazio após trim); `A data precisa estar no ano letivo de 2026.` (data fora de 2026-01-01..2026-12-31); `O fim precisa ser no mesmo dia ou depois do início.` (`fim` < `data`); `Preencha os dois horários ou deixe os dois em branco.`; `O horário de fim precisa ser depois do início.`; `Escolha pelo menos uma turma.` (`todas_turmas` falso e `turma_ids` vazio); `turma_ids com turma inexistente` e `disciplina_id inexistente` para ids que não existem. Um `fim` igual a `data` é gravado como `null`.
- Feriados (`tipo = 'feriado'`) NÃO apagam aulas já geradas; só o front os marca. Fora de escopo mexer na geração de aulas.

## 4. Pedidos de aula extra

Item de pedido (saída):

```json
{ "id": 3, "professor_id": 4, "professor_nome": "Profa. Marta", "disciplina_id": 3, "disciplina_nome": "Algoritmos",
  "data": "2026-10-08", "hora_inicio": "13:30", "hora_fim": "15:10", "sala_id": 1,
  "motivo": "Reposição da aula do feriado de 12/10.", "status": "pendente", "resposta": "",
  "sugestao": null, "aula_id": null }
```
`sugestao` é `null` ou `{ "data": "...", "hora_inicio": "...", "hora_fim": "...", "sala_id": 2 }` (só no status `sugestao`).

- `GET /pedidos`: escola recebe todos; professor, os seus; aluno, só os de status `aprovada` das disciplinas em que está matriculado (com `motivo` e `resposta` vazios). Mais recentes primeiro.
- `POST /pedidos` (só professor, da própria disciplina; 403 `Sem permissão para esta disciplina` se não for): `{ disciplina_id, data, hora_inicio, hora_fim, sala_id (opcional; padrão: sala da disciplina), motivo }`. Valida, 422 (`motivo` vazio: `Explique o motivo da aula extra.`; datas e horas na forma dos schemas atuais) e depois **conferência de data** (função única `regras.conferir_data_extra(...)`, usada também nos itens abaixo), com 409 e a mensagem em `detail`, nesta ordem:
  1. `Fora do semestre ({inicio:dd/mm} a {fim:dd/mm}).` (data fora do semestre ativo)
  2. `Dia sem aula: {título do feriado}.` (data cai em evento `feriado`, `data..fim`)
  3. `O fim precisa ser depois do início.`, `Fora da janela da escola (08:00 às 17:10).`, `Escolha um dia de segunda a sexta.`
  4. `Choca com um horário ocupado de {professor} ({dia}, {ini}–{fim}: {motivo}).` (ocupação do professor naquele dia da semana)
  5. Choque com as aulas daquele dia (tabela `aulas` do dia, status diferente de `cancelada`, mais pedidos APROVADOS com aula já criada contam via `aulas`): mesmo professor `{professor} já dá {disciplina} neste horário ({dia} {dd/mm}, {ini}–{fim}).`; mesma turma `{turma} já tem {disciplina} neste horário (...)`; mesma sala `{sala} já está com {disciplina} · {turma} neste horário (...)`. (Mesmos textos da seção 2, com `{dia} {dd/mm}` no parêntese.)
  Status inicial `pendente`; 201 com o pedido.
- `POST /pedidos/{id}/aprovar` (só escola; só `pendente`, senão 409 `Este pedido já foi respondido.`): refaz a conferência de data (409 com a mensagem se houver choque, nada muda); se passar, cria a aula extra (`origem = 'extra'`, na disciplina, data e horário do pedido), grava `aula_id` e `status = 'aprovada'`.
- `POST /pedidos/{id}/recusar` (só escola; só `pendente`): `{ "motivo": "..." }`; vazio → 422 `Escreva o motivo da recusa. O professor vai ver.`; grava `status = 'recusada'` e `resposta`.
- `POST /pedidos/{id}/sugerir` (só escola; só `pendente`): `{ data, hora_inicio, hora_fim, sala_id }`; confere a data sugerida (409 `Esse horário também tem choque. {mensagem}`); grava `status = 'sugestao'` e a sugestão.
- `POST /pedidos/{id}/aceitar-sugestao` (só o professor dono; só `sugestao`): confere a sugestão de novo (409 `A sugestão deixou de estar livre: {mensagem}`); troca data/horário/sala do pedido pela sugestão, limpa a sugestão, cria a aula extra e `status = 'aprovada'`.
- `POST /pedidos/{id}/recusar-sugestao` (só o professor dono; só `sugestao`): `status = 'recusada'`, `resposta = 'Você recusou a sugestão da escola.'`, limpa a sugestão.
- Pedido de outro professor: 403 `Sem permissão`; id inexistente: 404 `Pedido não encontrado`; escola nunca cria pedido.

## 5. Remarcação só nesta semana

Não há rota nova: o front usa `PATCH /aulas/{id}` (já existe, mantém `remarcada_de`). Acrescente a esse PATCH, quando `data` ou horário mudam, a mesma conferência de data da seção 4 (itens 1 a 5; ignorando a própria aula), com 409. Não conferir se a aula é `origem = 'extra'` sem mudança de data/horário.

## 6. `/portal/estado` e `/professores`

`GET /portal/estado` ganha, nesta ordem de preferência de recorte por perfil (o recorte atual de disciplinas/aulas/professores não muda):

- `turmas`: todas, para qualquer perfil logado. `salas`: todas, idem.
- `eventos`: exatamente o recorte de `GET /eventos`.
- `pedidos`: exatamente o recorte de `GET /pedidos`.
- `disciplinas[]` já incluem `turma_id`, `sala_id`, `turma_nome`, `sala_nome` e `grade[]` com `sala_id` (Seção 2).
- Aluno sem matrícula recebe `turmas` e `salas` completas e `eventos`/`pedidos` vazios ou só os `todas_turmas`.
Um conjunto de consultas por requisição (sem N+1 por evento/pedido).

## 7. Assistente de IA (`POST /ia/grade`) passa a conhecer turma e sala

- O contexto enviado ao Gemini inclui, por disciplina, `turma` (nome ou null) e `sala` (nome ou null), e a lista de salas e de turmas (nomes). Continua SEM e-mail e sem dado de aluno.
- Item de `proposta` aceita `sala_id` opcional (se ausente, vale a sala da disciplina). `regras.conferir_proposta` passa a recusar também choque de **turma** e de **sala** (mensagens da seção 2, na ordem: ocupação do professor, professor, turma, sala; janela e dias úteis já existentes), com a mesma lógica de ponto fixo que já existe.
- A saída `proposta[].itens[]` devolve `sala_id` (resolvido; pode ser null).
- A mensagem de sistema acrescenta a regra: "nunca coloque duas disciplinas da mesma turma, nem na mesma sala, no mesmo dia e bloco".
- Atualize o esquema de resposta do Gemini (`responseSchema`) para aceitar `sala_id` (INTEGER, opcional) em cada item.

## 8. Seed (`seed.py --apagar-tudo`)

Dados de demonstração coerentes com o canvas (semestre 2026.2 como já está). Turmas `1º A`, `2º A`, `3º A`; salas `Sala 101`, `Sala 102`, `Lab. de Informática`, `Auditório`. As disciplinas atuais do seed ganham turma e sala; a grade continua válida e SEM choque (professor, turma, sala) e sem choque com a ocupação do Prof. Carlos (segunda 08:00–12:00 "Outra escola", que o seed já cria). Eventos (datas fixas de 2026, como no canvas): bimestres (início/fim de cada um; fim do ano letivo 2026-12-11), feriados reais de 2026 (Carnaval 16–18/02, Sexta-feira Santa 03/04, Tiradentes 21/04, Dia do Trabalho 01/05, Corpus Christi 04/06, Recesso escolar 06/07–31/07, Independência 07/09, Nossa Senhora Aparecida 12/10, Finados 02/11, Consciência Negra 20/11), algumas provas ligadas a disciplinas do seed, uma entrega, uma gincana, uma feira de ciências, reunião de pais e conselho de classe. Pedidos: um `pendente` da Profa. Marta, um `aprovada` (com aula extra criada), um `recusada` com `resposta`. O seed continua idempotente com `--apagar-tudo` e determinístico.

## 9. Testes (suíte atual inteira continua verde)

Banco real, no estilo de `tests/test_ocupacoes.py` e `tests/conftest.py` (use/estenda as fixtures). Um arquivo por tema: `tests/test_turmas_salas.py`, `tests/test_eventos.py`, `tests/test_pedidos_aula.py`, e acrescente casos em `tests/test_ocupacoes.py` (choque de turma e de sala, janela, dias úteis) e `tests/test_ia_grade.py` (contexto com turma/sala sem e-mail; choque de turma e de sala na conferência; `sala_id` na saída). Cobrir, no mínimo: permissões de cada rota por perfil (401/403 e um caso positivo ao lado de cada negativo); recorte de `GET /eventos`, `GET /pedidos` e `/portal/estado` por perfil (professor A não vê evento de turma que não é dele; aluno só vê o dele); cada mensagem exata de choque e de validação deste documento; migração idempotente (`criar_tabelas()` duas vezes, dados preservados); aprovar cria a aula extra e a chamada funciona nela; aceitar/recusar sugestão; conferência de data nos itens 1 a 5; remarcação por `PATCH /aulas/{id}` com choque devolve 409; seed cria o que a seção 8 descreve sem choque na própria grade; uma consulta por coleção no portal (sem N+1).

## 10. Fora de escopo

Editar/apagar turma ou sala; alunos com turma própria; notificações; feriado impedir geração de aulas; paginação de eventos e pedidos; qualquer mudança no front.
