# Gestão de Alunos — API

API FastAPI com PostgreSQL e SQL puro para alunos, disciplinas, matrículas,
avaliações, notas, frequência, avisos e dashboard. A autenticação usa JWT
Bearer e os perfis `professor` e `aluno`.

## Como rodar localmente

Use Python 3.13 e PostgreSQL local via Docker. O Docker será instalado depois
nesta máquina; para iniciar a API e rodar os testes, o PostgreSQL precisa estar
disponível, com dois bancos separados: `gestao_dev` e `gestao_teste`.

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
ranking e Carla fica em risco; Redes fica sem notas e aulas.

| Perfil | E-mail |
| --- | --- |
| Professor | `prof@escola.com` |
| Aluno — Ana | `ana@escola.com` |
| Aluno — Bruno | `bruno@escola.com` |
| Aluno — Carla | `carla@escola.com` |
| Aluno — Diego | `diego@escola.com` |
| Aluno — Eva | `eva@escola.com` |
| Aluno — Fabio | `fabio@escola.com` |

A senha de todos é `escola123`, ou o valor de `SEED_SENHA` usado ao popular.
Faça `POST /auth/login` com `{"email":"prof@escola.com","senha":"escola123"}`
e envie o `access_token` recebido no header `Authorization: Bearer <token>`.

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

Todas as rotas abaixo exigem Bearer, exceto `/` e `/auth/login`. O professor
tem acesso completo; nas rotas indicadas como “Professor ou próprio aluno”,
o aluno só pode consultar o seu `aluno_id`.

| Método | Rota | Perfil |
| --- | --- | --- |
| GET | `/` | Público |
| POST | `/auth/login` | Público |
| GET | `/auth/me` | Professor ou aluno |
| POST | `/usuarios` | Professor |
| POST, GET | `/alunos` | Professor |
| GET | `/alunos/{aluno_id}` | Professor ou próprio aluno |
| PATCH, DELETE | `/alunos/{aluno_id}` | Professor |
| POST | `/disciplinas` | Professor |
| GET | `/disciplinas` | Professor ou aluno |
| DELETE | `/disciplinas/{disciplina_id}` | Professor |
| GET | `/disciplinas/{disciplina_id}/alunos` | Professor |
| POST | `/alunos/{aluno_id}/matricular/{disciplina_id}` | Professor |
| GET | `/alunos/{aluno_id}/disciplinas` | Professor ou próprio aluno |
| POST | `/disciplinas/{disciplina_id}/avaliacoes` | Professor |
| GET | `/disciplinas/{disciplina_id}/avaliacoes` | Professor ou aluno |
| DELETE | `/avaliacoes/{avaliacao_id}` | Professor |
| PUT | `/avaliacoes/{avaliacao_id}/notas/{aluno_id}` | Professor |
| GET | `/alunos/{aluno_id}/boletim` | Professor ou próprio aluno |
| GET | `/avaliacoes/pendentes` | Professor |
| PUT, GET | `/disciplinas/{disciplina_id}/chamada` | Professor |
| GET | `/disciplinas/{disciplina_id}/aulas` | Professor |
| GET | `/disciplinas/{disciplina_id}/frequencia` | Professor |
| GET | `/alunos/{aluno_id}/frequencia` | Professor ou próprio aluno |
| GET | `/avisos` | Professor ou aluno |
| POST | `/avisos` | Professor |
| DELETE | `/avisos/{aviso_id}` | Professor |
| GET | `/alunos/{aluno_id}/situacao` | Professor ou próprio aluno |
| GET | `/dashboard` | Professor |
| POST | `/semestres` | Professor |
| GET | `/semestres` | Professor |
| GET | `/semestres/atual` | Professor |
| PUT | `/disciplinas/{disciplina_id}/grade` | Professor |
| GET | `/disciplinas/{disciplina_id}/grade` | Professor ou aluno |
| GET | `/agenda?data=AAAA-MM-DD` | Professor |
| GET | `/agenda/mes?mes=AAAA-MM` | Professor |
| POST | `/disciplinas/{disciplina_id}/aulas` | Professor |
| PATCH | `/aulas/{aula_id}` | Professor |
| PATCH | `/disciplinas/{disciplina_id}` | Professor |
| PATCH | `/avisos/{aviso_id}` | Professor |
| DELETE | `/alunos/{aluno_id}/matricular/{disciplina_id}` | Professor |
| DELETE | `/avaliacoes/{avaliacao_id}/notas/{aluno_id}` | Professor |
| POST | `/alunos/{aluno_id}/redefinir-senha` | Professor |
| POST | `/auth/trocar-senha` | Professor ou aluno |
| GET | `/alunos/{aluno_id}/boletim.csv` | Professor ou próprio aluno |
| GET | `/disciplinas/{disciplina_id}/frequencia.csv` | Professor |
| POST | `/semestres/{semestre_id}/encerrar` | Professor |
| GET | `/semestres/{semestre_id}/resumo` | Professor |

As listas de alunos, disciplinas e avisos aceitam `q`, `pagina` e `tamanho`,
e retornam `{itens, total, pagina, tamanho}`. A busca de alunos considera nome
ou matrícula. `GET /disciplinas/{disciplina_id}/chamada` exige `data=YYYY-MM-DD`.
As datas no JSON usam `YYYY-MM-DD` e `matricula` é uma string.

**Fluxo:** semestre → grade → agenda → chamada → notas → encerrar. Crie o
semestre e as disciplinas, defina a grade para gerar as aulas, consulte a agenda,
registre a chamada e as notas e encerre o semestre. O encerramento bloqueia
escritas nas disciplinas do semestre; as consultas e o resumo continuam disponíveis.

## Produção

Link de produção: a definir na Fase 4.
