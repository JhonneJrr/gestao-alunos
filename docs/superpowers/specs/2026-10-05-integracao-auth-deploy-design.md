# Integração, auth e deploy — Gestão de Alunos (design)

Data: 2026-10-05. Repos: `gestao-alunos` (API) e `gestao-alunos-frontend` (front).
Contexto: entrega do Módulo III do curso. Código deliberadamente simples (nível de curso).

## Critérios de aceite (exigidos pela entrega)
1. **Integração back x front comprovada:** o front consome a API real, sem `mock.ts`. Comprovação = aba Network do navegador mostrando as chamadas à API + roteiro de apresentação com o passo a passo.
2. **Login com autenticação e rotas protegidas por Bearer Token:** `POST /auth/login` devolve JWT; toda rota da API (exceto login e `/`) exige `Authorization: Bearer <token>`; no front, telas protegidas redirecionam para o login sem token.
3. **Link funcional em produção:** front (Vercel), API (Render) e Postgres (Neon) no ar, com o link do front no README.

Requisitos técnicos citados pelo dono: auth, CORS, axios.

## Backend (FastAPI + psycopg2, sem ORM)
- Estrutura: `main.py` enxuto; `routers/` (alunos, disciplinas, avaliacoes, frequencia, avisos, auth, dashboard); `auth.py` (bcrypt, JWT, dependências); `db.py` com SQL puro.
- Tabelas novas (criadas no startup, como hoje): `usuarios` (email, senha_hash, perfil `professor|aluno`, `aluno_id` opcional), `avaliacoes`, `notas`, `aulas`, `presencas`, `avisos`.
- Endpoints novos: notas, boletim, chamada e frequência, situação do aluno, avisos, `GET /dashboard` (média da turma, % frequência, alunos em risco, ranking).
- Paginação e busca: `GET /alunos?busca=&pagina=&tamanho=` -> `{itens, total, pagina}`; idem disciplinas e avisos.
- CORS: `CORSMiddleware`, origens por env `CORS_ORIGINS`.
- Contrato: o formato dos dados segue `docs/CONTRATO_API.md` do front (snake_case, `matricula` string).

## Auth
- Dois perfis. Professor: acesso total. Aluno: só lê o próprio boletim, frequência e avisos.
- Dependências `usuario_atual` (valida Bearer) e `exige_professor`; regra "aluno só vê o próprio id".
- Seed: 1 professor + alunos de demonstração; credenciais no README.
- Env: `SECRET_KEY`, `DATABASE_URL`, `CORS_ORIGINS`.

## Front (React 19 + Vite)
- `axios` com `baseURL = VITE_API_URL` e interceptor que injeta o token; 401 limpa o token e volta ao login.
- `api.ts` troca o miolo por chamadas reais mantendo as assinaturas; `mock.ts` removido.
- Telas novas: login, guarda de rota por perfil, busca e paginação nas listas, dashboard do professor (direção visual com `impeccable`).

## Deploy
- Neon (Postgres), Render (API, env `DATABASE_URL`, `SECRET_KEY`, `CORS_ORIGINS`), Vercel (front, env `VITE_API_URL`).
- Sem migrations: a API cria as tabelas no startup.
- Limitação conhecida: Render gratuito dorme por inatividade (1a requisição lenta); abrir a API antes da apresentação.

## Fases (uma por vez)
1. Backend completo rodando local (modelo, notas, frequência, avisos, auth, CORS, paginação, dashboard).
2. Integração do front (axios, login, rotas protegidas, telas existentes na API real).
3. Telas novas (dashboard, busca e paginação).
4. Deploy + README com link + roteiro que comprova o consumo (Network, 401 sem token, 200 com token).

## Testes
- Backend: `pytest` leve de auth e permissão (sem token = 401, aluno em rota de professor = 403, aluno no próprio boletim = 200).
- Front: `npm run build` limpo e console sem erro. Sem suíte grande.

## Fora de escopo
Exportar PDF/CSV, testes + CI, perfil admin/professor por disciplina.
