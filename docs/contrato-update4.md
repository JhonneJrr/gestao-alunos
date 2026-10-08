# Contrato da API: update 4 (Regra de avaliação, períodos, notas publicadas)

Fonte da verdade para o back (Codex) e o front (`fase11-update4`). Origem: canvas `Portal Escolar.dc.html` e `GradeAgenda.dc.html` do "update 4" (JS do canvas é a especificação de comportamento: `REGRA0`, `avalsPer`, `avalsDisc`, `mediaPer`, `mediaAno`, `situacao`, `arred`).

## 1. Regra de avaliação (uma só para a escola)

Tabela `regra_avaliacao` com 1 linha (`id = 1`) e uma coluna `dados JSONB`. Forma de `dados` (idêntica ao `REGRA0` do canvas):

```json
{
  "tipo": "Semestre",
  "periodos": [{"id": "p1", "nome": "1º semestre", "inicio": "2026-02-02", "fim": "2026-07-03", "fechado": false}],
  "itens": [{"id": "i1", "nome": "P1", "tipo": "Prova", "peso": 1}],
  "extras": {"permitido": true, "max": 2, "peso": 1},
  "participacao": {"ativo": false, "peso": 1},
  "recuperacao": {"ativo": true, "modo": "menor"},
  "final": {"ativo": true},
  "arred": "0,1",
  "mediaMin": 6,
  "freqMin": 75,
  "conselho": true
}
```

- `GET /regra-avaliacao`: qualquer usuário autenticado. Sem linha gravada, devolve o padrão: 2 períodos ("1º semestre"/"2º semestre") que dividem o semestre ativo ao meio, itens P1 e P2 (Prova, peso 1), `extras {permitido true, max 2, peso 1}`, `participacao {ativo false, peso 1}`, `recuperacao {ativo true, modo "menor"}`, `final {ativo true}`, `arred "0,1"`, `mediaMin 6`, `freqMin 75`, `conselho true`, `tipo "Semestre"`, nenhum período fechado.
- `PUT /regra-avaliacao`: só escola. Corpo = objeto inteiro acima. Valida (422 com mensagem em português): 1 a 4 períodos; `id` único; `inicio < fim`; períodos em ordem e sem sobreposição; `itens` com pelo menos 1, `id` único, `nome` não vazio e único (sem diferenciar maiúscula), `tipo` em `Prova|Trabalho`, `peso > 0`; `extras.max` inteiro 0 a 5, `extras.peso > 0`; `participacao.peso > 0`; `recuperacao.modo` em `menor|media`; `arred` em `0,1|0,5|inteiro`; `mediaMin` 0 a 10; `freqMin` 0 a 100. Regras de negócio (409): remover um período que já tem nota → "Período já tem notas: não dá para reduzir a quantidade de períodos."; remover um item obrigatório que já tem nota → "Item já tem notas: não dá para remover."; desligar `final` com nota de prova final lançada → 409. Mudar a regra re-sincroniza as avaliações (item 2). Devolve a regra gravada.

## 2. Avaliações (tabela `avaliacoes` ampliada)

Colunas novas (migração idempotente em `esquema.sql`: `ADD COLUMN IF NOT EXISTS`; trocar o CHECK de `peso` para aceitar `>= 0` e tipo `NUMERIC(6,2)`):
`periodo_id VARCHAR(10) NULL`, `tipo VARCHAR(14) NOT NULL DEFAULT 'extra'` (`obrigatoria|participacao|extra|recuperacao|final`), `item_id VARCHAR(10) NULL`, `publicada BOOLEAN NOT NULL DEFAULT false`, `prazo DATE NULL`.

Linhas materializadas e mantidas em sincronia com a regra, por disciplina (função de sincronização idempotente, chamada ao ler as avaliações da disciplina, ao criar disciplina, ao salvar a regra e no seed):
- uma `obrigatoria` por (período × item da regra): `nome` = nome do item, `peso` = peso do item, `periodo_id`, `item_id`;
- uma `participacao` por período se `participacao.ativo`: nome "Participação", `peso` da regra;
- uma `recuperacao` por período se `recuperacao.ativo`: nome "Recuperação · <nome do período>", `peso` 0;
- uma `final` se `final.ativo`: nome "Prova final", `periodo_id = 'final'`, `peso` 0;
- itens/períodos removidos da regra somem da disciplina só se não têm nota (já garantido pelo PUT da regra).
- Nome e peso das obrigatórias acompanham a regra. `extra` são criadas pelo professor.
- Padrão de `publicada` para as materializadas: `recuperacao` e `final` nascem publicadas (`true`); `obrigatoria` e `participacao` nascem com `false` (assim como `extra`).

Endpoints (os atuais continuam; mudanças):
- `GET /disciplinas/{id}/avaliacoes`: sincroniza e devolve todas, ordenadas por período, depois tipo. Campos de cada item: `id, disciplina_id, nome, peso, periodo_id, tipo, item_id, publicada, prazo`. Aluno matriculado só vê as `publicada = true`.
- `POST /disciplinas/{id}/avaliacoes`: agora cria só `extra`. Corpo `{nome, periodo_id}`. Quem pode: escola ou o professor da disciplina. 409 se `extras.permitido` falso ("Atividades extras desligadas."), se o período já tem `extras.max` extras ("Limite de N atividades extras por período atingido."), se o período está fechado, se o nome já existe naquele período/disciplina. `peso` vem da regra (`extras.peso`); `publicada = false`. `periodo_id` inexistente → 422.
- `PATCH /avaliacoes/{id}`: aceita `publicada`, `prazo` (data ou null) e, só em `extra`, `nome`. Escola ou professor da disciplina.
- `POST /disciplinas/{id}/avaliacoes/publicar`: corpo `{periodo_id?}` opcional. Publica toda avaliação não publicada que tenha pelo menos uma nota (no período, se informado). Devolve `{"publicadas": N}`.
- `DELETE /avaliacoes/{id}`: só `extra` sem nota; senão 409 ("Só dá para excluir atividade sem notas." / obrigatórias não se excluem).
- `PUT` e `DELETE /avaliacoes/{id}/notas/{aluno_id}`: 409 "Período fechado pela escola: notas travadas." quando o `periodo_id` da avaliação é de um período `fechado`. Avaliação `final` (`periodo_id = 'final'`) nunca é travada por período.
- Todas as escritas respeitam semestre encerrado (já existe) e a regra "professor só mexe nas suas disciplinas" (já existe).
- `prazo` é informativo: o servidor não bloqueia nota depois do prazo.

## 3. Conselho de classe

Tabela `conselho (aluno_id, disciplina_id, PRIMARY KEY (aluno_id, disciplina_id))`, FKs com `ON DELETE CASCADE`.
- `POST /disciplinas/{id}/conselho/{aluno_id}`: só escola; 409 se `regra.conselho` é falso; 404 se o aluno não está matriculado; 204; idempotente.
- `DELETE /disciplinas/{id}/conselho/{aluno_id}`: só escola; 204.
- `GET` não existe: a lista vai em `/portal/estado` (item 5).

## 4. Cálculo (módulo puro `notas_calc.py`, sem banco, sem FastAPI)

Reproduz o JS do canvas. Arredondamento: `arred(x)`: `'0,5'` → `floor(x * 2 + 0.5) / 2`; `'inteiro'` → `floor(x + 0.5)`; senão (`'0,1'`) → `floor(x * 10 + 0.5) / 10` (meio sempre para cima, como `Math.round` do JavaScript, NUNCA o `round` do Python).

Entradas: `regra` (dict acima), `avaliacoes` (lista de dicts com `id, periodo_id, tipo, peso, publicada`), `notas` (dict `{avaliacao_id: valor}`), `so_publicadas` (bool), `freq_pct` (0 a 100 ou None), `conselho` (bool), `periodos_fechados` (bool: todos os períodos da regra fechados).

- `nota(aval)`: `None` se não há nota; `None` se `so_publicadas` e a avaliação não é `publicada`.
- `media_periodo(periodo_id)`: avaliações do período com `tipo` em `obrigatoria|participacao|extra`; vetor `(peso, nota)`; se nenhuma tem nota → `None`. A `recuperacao` do período (se `regra.recuperacao.ativo`) é a nota da avaliação `recuperacao` do período. Modo `menor`: se há rec e ela é maior que a menor nota lançada, a menor nota é trocada pela rec (peso da avaliação trocada fica). Média ponderada só das que têm nota: `soma(nota*peso)/soma(peso)`. Modo `media`: depois da média `m`, se rec > `m`, `m = rec`. Resultado `{m: arred(m), parcial: (qtde com nota < qtde total do período), rec: rec is not None}`.
- `media_ano`: médias dos períodos que têm resultado; se nenhuma → `None`. `ano = arred(média simples dos m)`. `fin` = nota da avaliação `final` se `regra.final.ativo`, senão `None`. `m = arred((ano + fin) / 2)` se `fin` existe e `ano < mediaMin`; senão `m = ano`. `parcial` = (algum período sem resultado) ou (algum período parcial). Devolve `{ano, fin, m, parcial, periodos: [...]}`.
- `situacao`: (1) `conselho` → `{texto: "Aprovado pelo conselho", ok: true, conselho: true}`; (2) sem `media_ano` → `{"Sem nota", ok: None}`; (3) `freq_pct` não é None e `< freqMin` → `{"Abaixo da frequência", ok: false}`; (4) `m >= mediaMin` → `{"Aprovado" se periodos_fechados senão "Na média", ok: true}`; (5) `regra.final.ativo` e `fin is None` → `{"Prova final", ok: false, final: true}`; (6) `{"Reprovado" se periodos_fechados senão "Abaixo da média", ok: false}`.

## 5. Onde o cálculo entra no back

- `GET /alunos/{id}/boletim` e `boletim.csv`: média por disciplina = `media_ano(...).m` com `so_publicadas` verdadeiro para o perfil aluno e falso para escola/professor; campo novo `situacao` (texto) por disciplina.
- `GET /portal/estado`: acrescentar `regra` (objeto do item 1), `avaliacoes` com os campos novos do item 2 (aluno só recebe as publicadas e só as notas delas), `conselho: [{aluno_id, disciplina_id}]` (aluno só o seu). As médias que `/portal/estado` e o dashboard já devolvem passam a usar o módulo.
- Dashboard, "alunos em risco" e `GET /avaliacoes/pendentes`: usar o módulo e a regra (`mediaMin`, `freqMin`); pendente = avaliação de período aberto sem nota para algum matriculado.
- `regras.py` antigo de média/aprovação: fica como fachada do módulo novo ou é removido; nenhum cálculo duplicado.

## 6. Seed

`seed.py`: grava a regra padrão (nenhum período fechado), sincroniza as avaliações de cada disciplina, lança notas variadas nos dois períodos para os alunos da demonstração, publica as do 1º período e deixa a P2 do 2º período como rascunho com prazo futuro, e inclui uma recuperação lançada e uma aprovação pelo conselho de exemplo.

## 7. Fora do escopo

Feriado por turma, copiar semestre, frequência por horas, vigência de matrícula, aprovação por disciplina (o campo `conselho` cobre só o que está acima).
