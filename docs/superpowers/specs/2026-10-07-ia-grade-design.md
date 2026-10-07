# Horários ocupados do professor e assistente de grade (backend)

Aprovado pelo dono em 07/10/2026. O front é desenhado à parte no Claude Design (brief em `gestao-alunos-frontend/docs/brief-claude-design-ia-grade.md`); este documento é o contrato da API.

## Objetivo

1. A escola registra, na ficha de cada professor, os horários em que ele está ocupado (por exemplo, em outra escola).
2. O servidor nunca aceita grade que choque com esses horários nem com outra disciplina do mesmo professor. Vale para a organização manual e para a IA.
3. Um assistente (Gemini) conversa com a escola e propõe grades; o servidor confere a proposta antes de devolvê-la. Nada é gravado pelo assistente: aplicar a proposta é o `PUT /disciplinas/{id}/grade` que já existe.

## Parte 1: horários ocupados

Professor é uma linha de `usuarios` com `perfil = 'professor'`; `disciplinas.professor_id` aponta para `usuarios.id`.

Tabela nova, criada em `db.criar_tabelas()` (idempotente, no estilo das outras) e descrita em `esquema.sql`:

```sql
CREATE TABLE IF NOT EXISTS professor_ocupacoes (
    id SERIAL PRIMARY KEY,
    professor_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    dia_semana SMALLINT NOT NULL CHECK (dia_semana BETWEEN 1 AND 7),
    hora_inicio TIME NOT NULL,
    hora_fim TIME NOT NULL CHECK (hora_fim > hora_inicio),
    motivo VARCHAR(100) NOT NULL DEFAULT ''
)
```

Item (entrada e saída): `{ "dia_semana": 2, "hora_inicio": "08:00", "hora_fim": "12:00", "motivo": "Outra escola" }`. `dia_semana` 1 = segunda … 7 = domingo; horas `HH:MM` (mesmo padrão de `GradeItem`); `motivo` opcional, até 100 caracteres.

Rotas (em `routers/professores.py`):

- `GET /professores/{professor_id}/ocupacoes` devolve a lista ordenada por dia e hora. Escola: qualquer professor. Professor: só o próprio id (outro id: 403). Aluno: 403. Id que não é professor: 404.
- `PUT /professores/{professor_id}/ocupacoes` com `{ "itens": [...] }` troca a lista inteira e devolve a lista gravada. Só escola. 404 se não for professor. 422 se `hora_fim <= hora_inicio` ou se dois itens da própria lista se sobrepõem. 409 se algum item choca com a grade de uma disciplina desse professor no semestre ativo (mensagem no formato da Parte 2), sem gravar nada.

`GET /professores` e `professores[]` de `GET /portal/estado` ganham o campo `ocupacoes` (lista de itens). O recorte por perfil do portal não muda: quem já recebia um professor passa a receber as ocupações dele.

O seed (`seed.py --apagar-tudo`) apaga a tabela junto com as outras e cria uma ocupação de demonstração para o Prof. Carlos, com motivo "Outra escola", num horário que NÃO choque com a grade que o próprio seed cria para as disciplinas dele.

## Parte 2: o servidor recusa choque

Dois horários chocam quando são no mesmo `dia_semana` e os intervalos se sobrepõem (`inicio_a < fim_b` e `inicio_b < fim_a`); encostar (um termina às 09:40 e o outro começa às 09:40) não é choque.

Uma função pura em `regras.py` recebe a grade candidata de uma disciplina, as ocupações do professor e as grades das outras disciplinas do mesmo professor no mesmo semestre, e devolve a primeira mensagem de choque (ou `None`). Ela é usada em:

- `PUT /disciplinas/{id}/grade`: confere os itens enviados.
- `PATCH /disciplinas/{id}` quando troca `professor_id`: confere a grade atual da disciplina contra o professor novo.

Em caso de choque: **409** com `detail` igual à mensagem, e nada é gravado. Disciplina sem professor não é conferida. Só entram disciplinas do mesmo semestre.

Mensagens (dia por extenso em minúsculas: segunda, terça, quarta, quinta, sexta, sábado, domingo; traço `–` entre as horas):

- `Choca com um horário ocupado de {professor} ({dia}, {inicio}–{fim}: {motivo}).` (sem `: {motivo}` quando o motivo é vazio; as horas são as da ocupação)
- `{professor} já dá {disciplina} neste horário ({dia}, {inicio}–{fim}).` (as horas são as da outra disciplina)

`{professor}` é o `nome` do usuário (ou o e-mail, se o nome for nulo).

## Parte 3: assistente de grade

`POST /ia/grade`, só escola (professor e aluno: 403; sem token: 401), em `routers/ia.py`.

Entrada: `{ "mensagens": [ { "papel": "usuario" | "ia", "texto": "..." } ] }`, de 1 a 30 mensagens, cada texto com 1 a 2000 caracteres, a última com `papel = "usuario"` (senão 422). O servidor não guarda a conversa.

Saída (200):

```json
{
  "resposta": "texto do assistente em português",
  "proposta": [
    { "disciplina_id": 3, "disciplina_nome": "Algoritmos", "professor_nome": "Marta Ribeiro",
      "itens": [ { "dia_semana": 1, "hora_inicio": "08:00", "hora_fim": "09:40" } ] }
  ],
  "recusados": [
    { "disciplina_id": 5, "disciplina_nome": "Redes", "motivo": "Choca com um horário ocupado de Marta Ribeiro (terça, 08:00–12:00: Outra escola)." }
  ]
}
```

`proposta` e `recusados` podem vir vazios (resposta só de texto).

Erros, com `detail` exatamente assim:

- 503 `O assistente não está configurado neste servidor.` quando falta `GEMINI_API_KEY`.
- 429 `O assistente atingiu o limite de uso. Tente de novo em alguns minutos.` quando o Gemini responde 429.
- 502 `Não consegui falar com o assistente. Tente de novo.` para qualquer outra falha (rede, tempo esgotado, outro status, JSON inválido).
- 409 `Não há semestre ativo.` quando não existe semestre aberto.

### Chamada ao Gemini

Módulo `gemini.py` com uma função só, `gerar(sistema, mensagens)`, que devolve o dicionário já decodificado. Sem dependência nova: `urllib.request`, POST em `https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent`, cabeçalho `x-goog-api-key`, tempo limite de 20 s por tentativa. `GEMINI_MODEL` é uma lista de modelos separados por vírgula (padrão `gemini-3.8-flash,gemini-3.5-flash`): a chamada tenta o primeiro e, se ele responder 503 (sobrecarga) ou estourar o tempo, tenta o seguinte; 429 e os outros erros não trocam de modelo. `gerar` aceita um parâmetro opcional com a lista de modelos a usar e devolve também o nome do modelo que respondeu, para a segunda chamada da mesma requisição ir direto nele. Medido em 07/10/2026: o `gemini-3.8-flash` respondeu 503 e depois estourou o tempo, e o `gemini-3.5-flash` respondeu 200 com saída estruturada. O texto da resposta é a junção das `parts` que têm `text` em `candidates[0].content.parts` (a resposta pode trazer outras chaves, como `thoughtSignature`). O corpo usa `system_instruction`, `contents` (papel `usuario` vira `user`, `ia` vira `model`) e `generationConfig` com `temperature: 0.2`, `responseMimeType: "application/json"` e um `responseSchema` com `resposta` (string) e `proposta` (lista de `{ disciplina_id, itens: [{ dia_semana, hora_inicio, hora_fim }] }`). A chave nunca aparece em log nem em mensagem de erro.

### Contexto enviado

O `sistema` é montado no servidor a cada chamada, em português, com: nome e datas do semestre ativo; cada disciplina do semestre (id, nome, carga horária, professor, grade atual); os horários ocupados de cada professor; a janela permitida; e as regras. Nenhum dado de aluno é enviado.

Janela permitida: segunda a sexta, em quatro blocos fixos: 08:00–09:40, 10:00–11:40, 13:30–15:10, 15:30–17:10.

Regras ditas ao modelo: responder em português do Brasil, de forma curta; só propor horários dentro dos blocos; nunca colocar duas disciplinas no mesmo dia e bloco; nunca usar horário ocupado do professor; não mexer em disciplina que já tem grade, a não ser que a escola peça; `proposta` traz só as disciplinas cuja grade muda, cada uma com a lista COMPLETA de horários dela; se não der para encaixar, explicar na `resposta`.

### Conferência da proposta (função pura em `regras.py`)

Para cada disciplina da proposta, na ordem recebida:

1. `disciplina_id` que não é do semestre ativo: descartada sem aparecer na saída.
2. Item fora dos quatro blocos da janela ou em sábado/domingo: recusada com `Horário fora da janela da escola (segunda a sexta, 08:00–17:10).`
3. Choque com horário ocupado do professor: recusada com a mensagem da Parte 2.
4. Choque com QUALQUER outra disciplina do semestre: compara com a grade atual das que não estão na proposta ou estão no conjunto de ids recusados; com a grade proposta das anteriores já aceitas nesta passada; não compara com as propostas posteriores ainda não recusadas. Entre propostas que disputam o mesmo horário, ganha a primeira. Em caso de choque: recusada com `Choca com {disciplina} ({dia}, {inicio}–{fim}).`

O conjunto de ids recusados começa vazio. Ao fim de cada passada, os novos ids recusados são acrescentados ao conjunto e a conferência inteira recomeça do zero, pois a grade atual dessas disciplinas voltou à comparação. Para quando não houver novos ids recusados; a saída é a da última passada, com aceitas e recusadas na ordem da proposta e os motivos recalculados nessa passada. Uma disciplina com qualquer item recusado é recusada inteira (com o primeiro motivo) e não entra em `proposta`.

Se houver recusadas, o servidor faz **uma** segunda chamada ao Gemini, acrescentando à conversa uma mensagem de usuário com a lista dos motivos e o pedido de corrigir; a segunda resposta é conferida do mesmo jeito e é ela que vai para a saída. No máximo duas chamadas por requisição.

O endpoint não grava nada no banco.

## Configuração

- `GEMINI_API_KEY` (segredo) e `GEMINI_MODEL` (padrão `gemini-3.8-flash,gemini-3.5-flash`): documentar no README; `docker-compose.yml` repassa as duas (`${GEMINI_API_KEY:-}`, `${GEMINI_MODEL:-gemini-3.8-flash,gemini-3.5-flash}`); `render.yaml` ganha `GEMINI_API_KEY` com `sync: false` e `GEMINI_MODEL` com o valor padrão; `Dockerfile` copia `gemini.py`.

## Testes

Banco real, como o resto da suíte; o Gemini é sempre simulado (monkeypatch em `gemini.gerar`): nenhum teste faz chamada de rede.

- Ocupações: permissões por perfil; 404; 422 de hora invertida e de sobreposição na própria lista; PUT troca a lista inteira; 409 quando choca com grade existente e nada é gravado; campo `ocupacoes` em `GET /professores` e em `/portal/estado`.
- Choque: `PUT grade` recusado por ocupação e por outra disciplina do mesmo professor, com a mensagem exata, e a grade antiga continua lá; horários que só encostam são aceitos; professor diferente no mesmo horário é aceito; `PATCH` de professor recusado quando a grade atual choca.
- Assistente: 401/403; 503 sem chave; 429 e 502 mapeados; proposta válida devolvida com nomes; disciplina de outro semestre descartada; fora da janela, choque com ocupação e choque entre disciplinas vão para `recusados`; a segunda chamada acontece só quando há recusadas e recebe os motivos; o contexto enviado contém o professor e a ocupação e NÃO contém nome nem e-mail de aluno; a grade no banco não muda depois da chamada.

## Fora de escopo

Front; histórico de conversa no servidor; disponibilidade por data; salas; professor editando os próprios horários; aplicar proposta em uma transação só; limite de uso por usuário.
