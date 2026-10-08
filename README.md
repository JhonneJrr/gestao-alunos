# Gestão de Alunos — API

API FastAPI com PostgreSQL e SQLAlchemy 2 (ORM) sobre psycopg2 para alunos, disciplinas, matrículas,
avaliações, notas, frequência, avisos e dashboard. A autenticação usa JWT
Bearer e os perfis `escola`, `professor` e `aluno`.

O back concentra o acesso ao banco em `db.py`, com modelos declarativos em
`models.py`. Os CRUDs simples usam sessões do ORM; SQL à mão fica nas consultas
complexas e nas transações que dependem delas. `criar_tabelas()` mantém o DDL
de criação e atualização do esquema.

## Como rodar localmente

Use Python 3.13 e PostgreSQL local via Docker. Para iniciar a API e rodar os
testes, o PostgreSQL precisa estar disponível, com dois bancos separados:
`gestao_dev` e `gestao_teste`.

O ambiente virtual desta máquina já está preparado fora do repositório, em
`C:\Users\Administrator\.venvs\gestao-alunos`. Para preparar outro ambiente,
crie o venv fora do repositório e instale as dependências:

```powershell
python -m venv "$env:USERPROFILE\.venvs\gestao-alunos"
$python = "$env:USERPROFILE\.venvs\gestao-alunos\Scripts\python.exe"
& $python -m pip install -r requirements.txt
```

Configure as variáveis no ambiente ou em um `.env` local, ignorado pelo Git:

| Variável | Uso |
| --- | --- |
| `DATABASE_URL` | URL do PostgreSQL de desenvolvimento, por exemplo `postgresql://USUARIO:SENHA@localhost:5432/gestao_dev`. |
| `SECRET_KEY` | Chave longa e aleatória usada para assinar os tokens JWT. |
| `CORS_ORIGINS` | Origens do front separadas por vírgula; para Vite local, `http://localhost:5173`. |
| `TEST_DATABASE_URL` | URL exclusiva do banco de teste, por exemplo `postgresql://USUARIO:SENHA@localhost:5432/gestao_teste`. |
| `SEED_SENHA` | Senha dos usuários de demonstração; padrão `escola123`. |
| `DB_POOL_MAX` | Máximo de conexões abertas com o banco (pool); padrão `10`. |
| `GEMINI_API_KEY` | Chave secreta do Gemini para habilitar o assistente de grade. Enviada apenas no cabeçalho da chamada ao Gemini. |
| `GEMINI_MODEL` | Modelos separados por vírgula; padrão `gemini-3.8-flash,gemini-3.5-flash`. Tenta o próximo apenas em 503 ou tempo esgotado (20 segundos por tentativa). |

Com o PostgreSQL disponível e as variáveis configuradas, inicie a API:

```powershell
$python = "C:\Users\Administrator\.venvs\gestao-alunos\Scripts\python.exe"
& $python -m uvicorn main:app --reload
```

As tabelas são criadas no startup. A API fica em `http://localhost:8000` e a
documentação interativa em `http://localhost:8000/docs`.

## Dados de demonstração

O seed apaga todas as tabelas do schema `public` do banco configurado antes
de popular. Use o banco local de desenvolvimento:

```powershell
& $python seed.py --apagar-tudo
```

Sem `--apagar-tudo`, o comando recusa a execução e explica como executá-lo.
Repetir o seed recria os mesmos dados: seis alunos matriculados em quatro
disciplinas, avaliações P1/P2, notas, chamadas e dois avisos. Ana aparece no
ranking e Carla fica em risco; Redes fica sem professor, notas e aulas.
O seed também cria as turmas (`1º A`, `2º A`, `3º A`) e as salas, vincula cada
disciplina a uma turma e a uma sala, cadastra o calendário de 2026 (bimestres,
feriados, provas, entrega, gincana, feira de ciências, reunião de pais e conselho
de classe) e três pedidos de aula extra: pendente, aprovado (com a aula criada) e recusado.

| Perfil | E-mail |
| --- | --- |
| Escola | `escola@escola.com` |
| Professor — Prof. Carlos (Python e Banco de Dados) | `prof@escola.com` |
| Professor — Profa. Marta (Algoritmos) | `marta@escola.com` |
| Aluno — Ana | `ana@escola.com` |
| Aluno — Bruno | `bruno@escola.com` |
| Aluno — Carla | `carla@escola.com` |
| Aluno — Diego | `diego@escola.com` |
| Aluno — Eva | `eva@escola.com` |
| Aluno — Fabio | `fabio@escola.com` |

A senha de todos é `escola123`, ou o valor de `SEED_SENHA` usado ao popular.
Para tarefas da escola (semestre, disciplinas, grade, alunos, matrículas e
professores), faça `POST /auth/login` com `{"email":"escola@escola.com","senha":"escola123"}`
e envie o `access_token` recebido no header `Authorization: Bearer <token>`.
Use `prof@escola.com` ou `marta@escola.com` para operar apenas as disciplinas
do respectivo professor.

## Testes

Com o PostgreSQL local via Docker disponível, configure `TEST_DATABASE_URL`
para o banco exclusivo de teste, diferente de `DATABASE_URL`. O conftest
recusa executar sem essa variável ou se as duas URLs forem iguais. As tabelas
do banco de teste são apagadas antes de cada teste.

```powershell
& $python -m pip install -r requirements-dev.txt
& $python -m pytest -v
```

O teste do seed usa a senha padrão `escola123`; deixe `SEED_SENHA` sem definir
ou com esse valor ao executar a suíte. Para verificar apenas as regras puras,
sem PostgreSQL:

```powershell
& $python -m pytest tests/test_regras.py --noconftest -q
```

## Endpoints

Todas as rotas abaixo exigem Bearer, exceto `/` e `/auth/login`.
Legenda: **E** = escola, **P** = professor, **A** = aluno. Nas rotas de
disciplinas, P acessa somente as suas e A somente aquelas em que está
matriculado. Nas rotas com `aluno_id`, P consulta somente alunos das suas
disciplinas (com dados restritos a elas) e A somente o próprio `aluno_id`.

| Método | Rota | Perfil |
| --- | --- | --- |
| GET | `/` | Público |
| POST | `/auth/login` | Público |
| GET | `/auth/me` | E, P, A |
| POST | `/usuarios` | E |
| POST | `/alunos` | E |
| GET | `/alunos` | E, P |
| GET | `/alunos/{aluno_id}` | E, P, A |
| PATCH, DELETE | `/alunos/{aluno_id}` | E (o PATCH aceita `email`: cria ou troca o acesso do aluno e devolve `senha_provisoria_texto` uma única vez) |
| POST | `/disciplinas` | E |
| GET | `/disciplinas` | E, P, A |
| PATCH, DELETE | `/disciplinas/{disciplina_id}` | E |
| GET | `/disciplinas/{disciplina_id}/alunos` | E, P |
| POST, DELETE | `/alunos/{aluno_id}/matricular/{disciplina_id}` | E |
| GET | `/alunos/{aluno_id}/disciplinas` | E, P, A |
| POST, GET | `/disciplinas/{disciplina_id}/avaliacoes` | E, P |
| PATCH, DELETE | `/avaliacoes/{avaliacao_id}` | E, P (disciplina da avaliação; PATCH muda nome e peso, as notas ficam) |
| PUT, DELETE | `/avaliacoes/{avaliacao_id}/notas/{aluno_id}` | E, P (disciplina da avaliação; lançar/limpar nota) |
| GET | `/alunos/{aluno_id}/boletim` | E, P, A |
| GET | `/avaliacoes/pendentes` | E, P |
| PUT, GET | `/disciplinas/{disciplina_id}/chamada` | E, P |
| GET | `/disciplinas/{disciplina_id}/aulas` | E, P |
| GET | `/disciplinas/{disciplina_id}/frequencia` | E, P |
| GET | `/alunos/{aluno_id}/frequencia` | E, P, A |
| GET | `/avisos` | E, P, A (gerais e das disciplinas acessíveis) |
| POST | `/avisos` | E (geral ou por disciplina), P (por disciplina própria) |
| PATCH, DELETE | `/avisos/{aviso_id}` | E, P (somente avisos de sua autoria) |
| GET | `/alunos/{aluno_id}/situacao` | E, P, A |
| GET | `/dashboard` | E, P |
| POST, GET | `/semestres` | E |
| GET | `/semestres/atual` | E, P, A |
| PUT | `/disciplinas/{disciplina_id}/grade` | E |
| GET | `/disciplinas/{disciplina_id}/grade` | E, P, A |
| GET | `/agenda?data=AAAA-MM-DD` | E, P |
| GET | `/agenda/mes?mes=AAAA-MM` | E, P |
| POST | `/disciplinas/{disciplina_id}/aulas` | E, P (aula extra) |
| PATCH | `/aulas/{aula_id}` | E, P (disciplina da aula) |
| POST | `/alunos/{aluno_id}/redefinir-senha` | E |
| POST | `/auth/trocar-senha` | E, P, A (própria senha) |
| POST, GET | `/professores` | E |
| POST | `/professores/{professor_id}/redefinir-senha` | E |
| GET | `/alunos/{aluno_id}/boletim.csv` | E, P, A |
| GET | `/disciplinas/{disciplina_id}/frequencia.csv` | E, P |
| POST | `/semestres/{semestre_id}/encerrar` | E |
| GET | `/semestres/{semestre_id}/resumo` | E |
| GET | `/portal/estado` | E, P, A (estado do portal recortado pelo perfil) |
| POST | `/ia/grade` | E (assistente de grade; não grava) |
| GET | `/turmas`, `/salas` | E, P, A |
| POST | `/turmas`, `/salas` | E |
| GET | `/eventos` | E, P, A (recortado pelas turmas; aceita `de` e `ate`) |
| POST, PATCH, DELETE | `/eventos`, `/eventos/{evento_id}` | E |
| GET | `/pedidos` | E (todos), P (os seus), A (só os aprovados das suas disciplinas) |
| POST | `/pedidos` | P (disciplina própria) |
| POST | `/pedidos/{pedido_id}/aprovar`, `/recusar`, `/sugerir` | E |
| POST | `/pedidos/{pedido_id}/aceitar-sugestao`, `/recusar-sugestao` | P (dono do pedido) |

As listas de alunos, disciplinas e avisos aceitam `q`, `pagina` e `tamanho`,
e retornam `{itens, total, pagina, tamanho}`. A busca de alunos considera nome
ou matrícula. `GET /disciplinas/{disciplina_id}/chamada` exige `data=YYYY-MM-DD`.
As datas no JSON usam `YYYY-MM-DD` e `matricula` é uma string.
Avisos por disciplina usam `POST /avisos` com `disciplina_id`; `GET /avisos`
inclui avisos gerais e filtra os de disciplina conforme o perfil. A agenda,
as avaliações pendentes e o dashboard também são filtrados para P.

**Estado do portal:** `GET /portal/estado` devolve, em uma chamada, tudo que o
front precisa para o perfil logado: `usuario`, `semestre` (o ativo; sem ativo, o
último encerrado), `semestres_encerrados` com resumo (só escola), `professores`,
`alunos` (com `email` e `semestre_historico`), `disciplinas` com `grade`,
`matriculas`, `avaliacoes`, `notas`, `aulas` (com `remarcada_de`, `chamada_feita` e
`chamada`), `avisos`, `metricas`, `turmas`, `salas`, `eventos` e `pedidos`. O recorte
por perfil usa as mesmas consultas das
rotas individuais: o professor só recebe o que é das suas disciplinas e o aluno só
o que é dele (da chamada, só a própria linha). `aulas[].remarcada_de` guarda a
primeira data original da aula remarcada.

**Perfis:** a escola é o superconjunto de permissões: administra semestres,
disciplinas, grade, alunos, matrículas e professores e também opera todas as
disciplinas. Cada disciplina tem no máximo um professor; ele opera somente as
suas e vê médias e frequência somente nelas. O aluno consulta seus próprios
dados e as disciplinas em que está matriculado; todos podem trocar a própria senha.

**Fluxo:** semestre → disciplina com professor e grade → matrícula → agenda →
chamada → notas → encerrar. Com `escola@escola.com`, crie o semestre, cadastre
professores e alunos, crie as disciplinas com `professor_id`, defina a grade para
gerar as aulas e matricule os alunos. A escola ou o professor da disciplina
consulta a agenda, registra a chamada, cria avaliações e lança notas; a escola
encerra o semestre. O encerramento bloqueia
escritas nas disciplinas do semestre; as consultas e o resumo continuam disponíveis.

## Horários ocupados dos professores

`GET /professores/{professor_id}/ocupacoes` lista os horários ocupados por dia
e hora. A escola pode consultar qualquer professor; o professor consulta apenas
os próprios horários. Alunos não têm acesso.

`PUT /professores/{professor_id}/ocupacoes`, só para a escola, recebe
`{"itens": [{"dia_semana": 2, "hora_inicio": "08:00", "hora_fim": "12:00", "motivo": "Outra escola"}]}`
e substitui a lista inteira (`itens: []` limpa a lista). Os dias vão de 1
(segunda) a 7 (domingo); o motivo é opcional e tem até 100 caracteres.
As duas rotas devolvem a lista de itens. Professor inexistente ou usuário que
não é professor retorna 404; horários invertidos ou sobrepostos na lista
retornam 422. As listas de professores e o estado do portal incluem `ocupacoes`.

A alteração de ocupações retorna 409 se chocar com uma disciplina do professor
no semestre ativo. O PUT de grade e a troca de professor pelo PATCH da disciplina
também retornam 409 quando há choque com ocupação ou com outra disciplina do
mesmo professor no mesmo semestre, sem gravar alterações. Horários que apenas
encostam são aceitos, assim como disciplinas de professores diferentes no mesmo
horário, a não ser que tenham a mesma turma ou a mesma sala (próxima seção).
Disciplinas sem professor só passam pela conferência de turma e de sala.

## Turmas, salas, calendário e pedidos de aula extra

**Turmas e salas.** `GET /turmas` e `GET /salas` listam `{id, nome}` por nome para
qualquer perfil logado; `POST` (só escola) cria e devolve 201, ou 409 com
`Turma já cadastrada` / `Sala já cadastrada` (sem diferenciar maiúsculas).
`POST /disciplinas` e `PATCH /disciplinas/{id}` aceitam `turma_id` e `sala_id`
(422 `turma_id não encontrada` / `sala_id não encontrada`), e cada item da grade
aceita `sala_id` (sem ele vale a sala da disciplina). O mesmo nome de disciplina
pode existir em turmas diferentes do mesmo semestre.

**Choque de grade.** O `PUT /disciplinas/{id}/grade` e o `PATCH` que troca
professor, turma ou sala devolvem 409 (e não gravam) quando o horário chocar, nesta
ordem, com: ocupação do professor; outra disciplina do semestre com o mesmo professor,
a mesma turma ou a mesma sala. A grade também precisa estar entre 08:00 e 17:10 e de
segunda a sexta (`Fora da janela da escola (08:00 às 17:10).` e
`Escolha um dia de segunda a sexta.`).

**Calendário.** `GET /eventos` devolve os eventos do perfil (escola vê todos;
professor e aluno veem os gerais e os das turmas das suas disciplinas). `de` e `ate`
(`AAAA-MM-DD`) filtram quem cruza o intervalo. A escola cria, edita e apaga com
`POST /eventos`, `PATCH /eventos/{id}` e `DELETE /eventos/{id}`. Os tipos são `prova`,
`entrega`, `evento`, `gincana`, `reuniao`, `conselho`, `feriado` e `bimestre`; as datas
precisam estar em 2026. Erros de conteúdo voltam como 422 com um texto em `detail`.
Feriado só marca o calendário: não apaga aulas já geradas.

**Pedidos de aula extra.** O professor da disciplina cria `POST /pedidos` com
`disciplina_id`, `data`, `hora_inicio`, `hora_fim`, `motivo` e, se quiser, `sala_id`.
O servidor confere, nesta ordem (409 com o motivo em `detail`): semestre, feriado,
janela e dia útil, ocupação do professor, choque com as aulas do dia
(professor, turma e sala). A escola aprova (cria a aula extra, onde a chamada já
funciona), recusa com motivo ou sugere outro horário; o professor aceita ou recusa a
sugestão. A aprovação e a aceitação conferem a data de novo. A remarcação de uma aula
(`PATCH /aulas/{id}`) que muda data ou horário passa pela mesma conferência.

## Assistente de grade (Gemini)

`POST /ia/grade`, só para a escola, recebe
`{"mensagens": [{"papel": "usuario", "texto": "Organize a grade."}]}`.
A conversa deve ter de 1 a 30 mensagens, com `papel` igual a `usuario` ou `ia`,
texto de 1 a 2000 caracteres e a última mensagem do usuário.

A resposta contém `resposta`, `proposta` e `recusados`. Cada proposta traz
`disciplina_id`, `disciplina_nome`, `professor_nome` e a lista completa de `itens`
(`dia_semana`, `hora_inicio`, `hora_fim`, `sala_id`; sem sala no item vale a da
disciplina). O assistente conhece a turma e a sala de cada disciplina. Cada recusa traz `disciplina_id`,
`disciplina_nome` e `motivo`. As duas listas podem ficar vazias.
O servidor confere os quatro blocos de segunda a sexta (08:00–09:40,
10:00–11:40, 13:30–15:10 e 15:30–17:10), as ocupações e choques com qualquer
outra disciplina do semestre. Quando há recusas, pede uma correção ao mesmo
modelo, uma única vez, e devolve a segunda resposta conferida.
Nenhum dado de aluno é enviado; a conversa e a grade não são gravadas.
Para aplicar, use o `PUT /disciplinas/{disciplina_id}/grade` existente.

| Código | `detail` |
| --- | --- |
| 401 | `Não autenticado` (sem token) |
| 403 | `Sem permissão` (professor ou aluno) |
| 422 | Erros de validação da entrada |
| 503 | `O assistente não está configurado neste servidor.` |
| 429 | `O assistente atingiu o limite de uso. Tente de novo em alguns minutos.` |
| 502 | `Não consegui falar com o assistente. Tente de novo.` (rede, tempo esgotado, outro status ou JSON inválido) |
| 409 | `Não há semestre ativo.` |

Configure `GEMINI_API_KEY` e, se necessário, `GEMINI_MODEL` no ambiente ou no
`.env` local. O Compose repassa as duas variáveis à API. Na Render, preencha
`GEMINI_API_KEY` manualmente (`sync: false`); `GEMINI_MODEL` já tem o padrão
no blueprint. Sem chave, o endpoint retorna 503.

## Rodando com Docker

Pré-requisito: Docker em execução (Docker Desktop, ou Docker Engine dentro do
WSL2; neste caso rode os comandos abaixo dentro do Ubuntu, ou com `wsl` na frente).

No `.env` local já existente, configure `SECRET_KEY` com uma chave longa e
aleatória e `CORS_ORIGINS` com as origens do front separadas por vírgula,
incluindo o endereço do front publicado na Cloudflare. Exemplo:

```dotenv
SECRET_KEY=substitua-por-uma-chave-longa-e-aleatoria
CORS_ORIGINS=http://localhost:5173,https://gestao-escola.felipefelipejulio242.workers.dev
```

O Compose usa esse `.env` apenas para interpolar variáveis; a `DATABASE_URL`
local não é enviada ao contêiner. Na raiz do repositório, suba a API e o banco:

```powershell
docker compose up -d --build
```

As tabelas são criadas automaticamente. Para popular a demonstração uma vez,
rode manualmente o comando abaixo. **Atenção: ele apaga TODOS os dados do banco.**

```powershell
docker compose exec api python seed.py --apagar-tudo
```

Confira `http://localhost:8000/` e `http://localhost:8000/docs`. Para acompanhar
os logs da API:

```powershell
docker compose logs -f api
```

Para parar os contêineres, use `docker compose down`; os dados ficam no volume
`pgdata`. Para remover também o volume e **apagar os dados**, use
`docker compose down -v`.

## Produção

Link de produção (front): https://gestao-escola.felipefelipejulio242.workers.dev
Link de produção (API): A PREENCHER depois do deploy.

Arquitetura: o front fica na **Cloudflare** (Workers com arquivos estáticos); a API e o
PostgreSQL ficam na **Render** (plano gratuito), descritos no `render.yaml`; o assistente de
grade usa o **Gemini**. As tabelas são criadas sozinhas na subida da API.

1. **Render** (render.com): *New > Blueprint*, escolha este repositório e o ramo `main`. O
   `render.yaml` cria a API (`gestao-alunos-api`: build `pip install -r requirements.txt`, start
   `uvicorn main:app --host 0.0.0.0 --port $PORT`) e o PostgreSQL (`gestao-alunos-db`), liga a
   `DATABASE_URL`, gera a `SECRET_KEY` e já define o `CORS_ORIGINS` com o endereço do front.
   Preencha só a `GEMINI_API_KEY` (sem ela o assistente de grade responde 503 e o resto do
   sistema funciona). Recomendado em `GEMINI_MODEL`: `gemini-3.5-flash,gemini-3.8-flash`.
2. **Dados de demonstração** (uma vez, da sua máquina, apontando para o banco da Render; o
   seed APAGA todas as tabelas do banco indicado). Use a *External Database URL* do painel
   do banco:
   ```powershell
   $env:DATABASE_URL = "postgresql://..."
   & $python seed.py --apagar-tudo
   ```
   As datas do seed são relativas ao dia em que ele roda; rode-o perto da apresentação.
3. **Cloudflare**: no projeto do front defina a variável de build `VITE_API_URL` com o endereço
   público da API da Render (sem barra no final) e refaça o deploy.
4. Conferência: `GET <api>/` responde 200; entre no front com `escola@escola.com` e
   senha `escola123` (ou o `SEED_SENHA` usado no seed).

Observações:
- No plano gratuito da Render a API dorme depois de alguns minutos sem uso e a primeira
  chamada demora de 30 a 60 segundos: abra o link antes de apresentar.
- O PostgreSQL gratuito da Render expira em 30 dias. Para um link duradouro, crie um banco
  na **Neon** (neon.tech) e troque a `DATABASE_URL` no painel da Render pela *connection
  string* dela (`postgresql://usuario:senha@host/banco?sslmode=require`).
- A pilha também roda inteira em Docker, na própria máquina (seção "Rodando com Docker").
