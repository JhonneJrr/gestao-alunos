# Mapa de furos de lógica e de execução — Gestão Escolar

Data: 07/10/2026. Estado analisado: back `fase10-grade-agenda` (código `9872220`) e front `fase8-grade-agenda` (`0630fc1`), mais o design da atualização 3 (`Desktop\visua att 3`).

**Este documento é só diagnóstico. Nada foi corrigido por causa dele.** O dono pediu para mapear tudo antes de qualquer mudança de API.

## Como ler

- **Origem.** `R` = reproduzi rodando a API ou o navegador. `C` = achado da auditoria independente (Codex), com citação de arquivo e linha que eu conferi por amostragem; os que dizem "(memória)" ela também reproduziu em memória. `R+C` = os dois.
- **Gravidade.** `BLOQ` = o sistema fica errado ou perde dado no uso normal. `IMP` = acontece em uso realista e exige contorno. `MEN` = incômodo ou raro.
- **Tipo.** `DEF` = defeito de implementação. `MOD` = lacuna de modelagem (o modelo de dados não representa algo que a escola precisa); corrigir exige decisão de produto e muda o banco.

Totais: 69 achados da auditoria, mais 7 meus que ela não tinha (marcados `M`). Os 5 pontos já em fila do back (revisão do Codex: autorização de pedido após troca de professor, e-mail na segunda chamada ao Gemini, sala nula na sugestão, dia útil em aula sem horário, disciplina sem semestre) continuam sem correção.

## 1. Bloqueantes

| Id | Tipo | Furo | Origem |
|---|---|---|---|
| 6.1 | DEF | **Salvar a grade desfaz cancelamentos e remarcações futuras.** Cancelei uma aula futura, salvei a mesma grade: a aula voltou como `agendada` com outro id. | R+C |
| 6.2 | DEF | Grade nova pode colidir com aulas concretas já preservadas (extras, com chamada); a conferência só olha outras grades semanais. | C |
| 6.3 | DEF | **`POST /disciplinas/{id}/aulas` contorna todas as regras do pedido.** A professora dona criou aula direto num sábado e num feriado (201), sem aprovação da escola. | R+C |
| 6.4 | DEF | **Chamada aceita qualquer data e aluno que não é da disciplina.** Gravei chamada num domingo futuro, em feriado e em 2027: criou aulas fantasma sem horário. | R+C |
| 6.5 | DEF | Reativar aula cancelada não revalida conflito, feriado nem ocupação (só confere quando data ou horário mudam). | C |
| 6.6 | DEF | O Quadro troca uma aula real de hoje por uma ocorrência fictícia quando a grade do dia mudou depois da aula (memória). | C |
| M1 | DEF | **Dois horários da mesma disciplina no mesmo dia: a segunda faixa some em silêncio.** A grade aceita as duas, mas a tabela guarda uma aula por disciplina e dia (`ON CONFLICT DO NOTHING`). Gerou 11 aulas em vez de 22. | R |
| 3.1 | DEF | **Não existe choque de horário do aluno.** Matriculei o mesmo aluno em duas disciplinas na sexta às 13:30 (201). | R+C |
| 2.1 | DEF | Trocar a turma de uma disciplina transfere junto notas, chamadas, matrículas e aulas extras; o PATCH só confere a grade semanal. | R+C |
| 3.2 | MOD | Matrícula tardia gera faltas retroativas (a matrícula não tem data de início; a frequência divide por todas as aulas com chamada). | C |
| 4.1 | DEF | Ocupação nova do professor aceita contradizendo aula extra ou remarcada já confirmada. Reproduzi (aula extra aprovada, ocupação no mesmo horário: 200). | R+C |
| 4.2 | DEF | Trocar professor ou sala não revalida aulas extras e remarcadas, só a grade semanal. | C |
| 5.1 | DEF | **Abrir o segundo semestre mistura o histórico com o atual.** Criei 2027.1: o estado continuou trazendo as 4 disciplinas e 24 matrículas do semestre anterior; o Quadro projetaria as grades antigas nas datas novas. | R+C |
| 5.2 | DEF | Encerrar semestre não confere pendências: aulas futuras e pedidos pendentes ficam abertos para sempre. | R+C |
| 5.3 | DEF | **Calendário trava em 2027:** a validação de evento aceita só datas de 2026 (`422`). | R+C |
| 7.1 | MOD | **Aprovação é pela média geral:** reprovada em Matemática (2, 50%) e aprovada no geral (6, 75%). O resumo por disciplina diz o contrário. | C (memória) |
| 7.2 | DEF | Aprovação ignora notas faltantes (`parcial`) e o encerramento conta como aprovado quem só fez a prova de peso 20. | C |
| 7.3 | DEF | Omitir aluno na chamada vira falta na API e "sem obrigação" no portal: percentuais diferentes. | C |
| 7.4 | DEF | **Frequência geral tem duas fórmulas:** a API faz média dos percentuais por disciplina, o portal soma presenças e aulas (50% × 90%). | R+C |
| 9.1 | DEF | **Excluir disciplina apaga tudo em cascata sem aviso** (aluno matriculado, avaliação e nota: `204`). | R+C |
| 9.2 | DEF | Excluir aluno no semestre aberto apaga notas, presenças e acesso. | C |
| 9.3 | DEF | Encerrar e gravar nota não são atômicos: uma escrita em andamento passa depois do encerramento. | C |

## 2. Importantes

| Id | Tipo | Furo | Origem |
|---|---|---|---|
| 1.1 | MOD | Não há turma independente das disciplinas: um aluno em disciplinas de duas turmas "pertence" às duas. | C |
| 1.2 | MOD | Aluno cadastrado e ainda não matriculado não pertence a turma nenhuma (não recebe evento da turma, não aparece na lista). | C |
| 1.3 | DEF | Turmas de semestres antigos continuam definindo quem recebe os eventos atuais. | C |
| 2.2 | MOD | "Sem turma" = sem restrição: duas disciplinas sem turma no mesmo horário não chocam. | C |
| 2.3 | DEF | Disciplinas homônimas em turmas diferentes ficam indistinguíveis em seletores de matrícula e de aviso (só o nome aparece). | C |
| 3.3 | MOD | Transferência ou saída no meio do semestre não tem representação: desmatricular é recusado se houver nota ou presença. | R+C |
| 3.4 | MOD | Não existe capacidade (sala, turma, disciplina): matricular 40 numa sala de 30 é aceito. | C |
| 4.3 | MOD | Aulas, chamadas e notas não guardam o professor responsável; a troca de professor reescreve o passado. | C |
| 4.4 | DEF | O professor anterior mantém poder sobre aviso e sobre sugestão de pedido depois da troca de professor. | C |
| 4.5 | MOD | Ocupação do professor só existe semanal, sem data: não dá para marcar "só nesta terça". | C |
| 5.4 | DEF | Feriado não impede nem retira as aulas regulares, e a chamada ainda é aceita nelas. | C |
| 5.5 | DEF | Feriado de uma turma bloqueia aula extra de todas as turmas. | C |
| 5.6 | DEF | Depois das 21h no Brasil, o servidor (UTC) já está no dia seguinte: `salvar_grade` pula a aula do dia. | C |
| 5.7 | MOD | Eventos não pertencem a semestre nem respeitam o encerramento. | C |
| 5.8 | DEF | Recusar pedido (escola) e recusar sugestão (professor) continuam permitidos após o encerramento. | C |
| 5.9 | DEF | Semestres podem sobrepor datas; choque de recursos só vale dentro do semestre. | C |
| 5.10 | DEF | Portal mantém "hoje" congelado enquanto a página fica aberta de um dia para o outro (a constante fixa de 06/10 já foi consertada na F5c). | C |
| 6.7 | DEF | API aceita intervalo de aula incompleto ou invertido. | C |
| 6.8 | DEF | Aula com chamada feita pode ter horário alterado retroativamente. | C |
| 6.9 | DEF | "Carga cumprida" é projeção do relógio e da grade atual, não das aulas reais. | C |
| 6.10 | DEF | A segunda remarcação na mesma semana não acha a aula já remarcada ("Aula não encontrada"). | C (memória) |
| 6.11 | MOD | Carga horária não participa de nada; não há reposição aos sábados nem período noturno. | C |
| 7.5 | MOD | Frequência conta encontros, não horas. | C |
| 7.6 | DEF | Avaliação deixa de ser "pendente" depois da primeira nota (faltam 29 de 30). | C |
| 7.7 | MOD | Bimestres e recuperação não participam do resultado. | C |
| 7.8 | MOD | Evento "prova" e avaliação com nota são registros independentes; prova pode ir para turma que não é a da disciplina (reproduzi: aceito). | R+C |
| 7.9 | DEF | Não há como corrigir nome ou peso de avaliação sem excluí-la (e a exclusão é proibida com notas). | R+C |
| 7.10 | DEF | `PATCH /alunos/{id}` aceita `media` manual (reproduzi: 200, 10.0), divergindo do boletim calculado. | R+C |
| 7.11 | MOD | Justificativa, abono ou dispensa de falta não existem. | C |
| 8.1 | DEF | Turma e sala não têm tela de cadastro (os dois `POST` existem na API). | R+C |
| 8.2 | MOD | Turma, sala e professor não têm editar, inativar ou excluir. | R+C |
| 8.3 | DEF | O professor não consegue informar os próprios horários ocupados (só a escola grava). | C |
| 8.4 | DEF | O professor não consegue marcar prova ou entrega da própria disciplina no calendário. | C |
| 8.5 | DEF | **Cancelar, reativar e remarcar aula, e criar aula avulsa, não têm tela na agenda nova** (só no fluxo legado, desativado). | R+C |
| 8.6 | DEF | Os dois editores de disciplina têm regras diferentes (sobreposição estrita, nome, sala por item). | C |
| 8.7 | DEF | O aluno vê "Sem professor" na agenda (o adaptador descarta `professor_nome`; reproduzi: aluna recebe 0 professores). | R+C |
| 8.8 | DEF | O aluno não tem extrato das próprias faltas por data. | C |
| 8.9 | MOD | Evento ou aviso geral não pode ser só da equipe. | C |
| 9.4 | DEF | **Proposta válida do assistente pode ser impossível de aplicar:** a conferência aceita trocar A e B, mas o front grava A primeiro e o servidor recusa. | C (memória) |
| 9.5 | DEF | Salvar disciplina + grade são duas chamadas: se a segunda falha, o cadastro fica com atributos novos e horários antigos. | C |
| 9.6 | DEF | Trocar professor junto com a grade pode ser recusado pela ordem das chamadas. | C |
| 9.7 | DEF | Falha de recarga pode esconder uma senha provisória já criada. | C |
| 9.8 | MOD | Notas e presenças corrigidas substituem o valor sem guardar histórico, autor e momento. | C |
| M2 | DEF | **Pedido de aula extra aceito em data passada** (reproduzi: 201). | R |
| M3 | DEF | **Semestre não é editável** (não há `PATCH`): erro de data ou nome não tem correção, e as aulas já foram geradas por ele. | R (lista de rotas) |
| M4 | MOD | **O semestre novo nasce vazio:** matérias, grades, matrículas e professores das disciplinas precisam ser recriados a cada semestre. | R |
| M5 | DEF | Pedidos pendentes ficam órfãos no encerramento (aprovar dá 409, e nada os fecha). | R |

## 3. Menores

| Id | Tipo | Furo | Origem |
|---|---|---|---|
| 2.4 | DEF | API trata "Matemática" e "matemática" como nomes distintos; as telas, como iguais. | C |
| 3.5 | DEF | Matricular de novo devolve `201` "Matrícula realizada" mesmo já existindo (reproduzi). | R+C |
| 5.11 | DEF | Novo aviso nasce com data fixa `2026-10-05` (confirmei a linha). | R+C |
| 7.12 | DEF | A API guarda nota com duas casas; a tela mostra e aceita uma. | C |
| 8.10 | DEF | Conversa do assistente trava na 16ª pergunta (limite de 30 mensagens). | C |
| M6 | DEF | `frequencia_da_turma` conta como aula só as `agendada` com alguma presença; aula cancelada some do denominador. | R (leitura) |
| M7 | MOD | Aprovação usa 6 e 75 fixos no código, sem configuração por escola. | R (leitura) |

## 4. Posição das funções (quem faz o quê, e onde)

| Função | Perfil que pode (API) | Onde está na tela | Problema |
|---|---|---|---|
| Abrir e encerrar semestre | Escola | Semestre | sem editar semestre; encerrar não confere pendências (M3, 5.2) |
| Cadastrar aluno e acesso | Escola | Alunos | aluno sem turma (1.1, 1.2) |
| Cadastrar professor, redefinir senha | Escola | Professores | sem editar nem desativar (8.2) |
| Horários ocupados do professor | Escola grava, professor só lê | Ficha do professor (só escola) | o professor não informa a própria disponibilidade (8.3) |
| Turmas e salas | Escola cria, todos leem | **nenhuma tela de cadastro** | 8.1, 8.2 |
| Criar, editar, excluir disciplina | Escola | **dois lugares:** Disciplinas e Grade e agenda | regras diferentes (8.6); exclusão em cascata (9.1) |
| Definir grade | Escola | dois editores e **dois assistentes de IA** | duplicação (8.6) |
| Matricular e desmatricular | Escola | Matrículas | sem choque do aluno (3.1), sem vigência (3.2, 3.3) |
| Avaliações e notas | Escola e professor da disciplina | Disciplina, aba Avaliações e notas | não edita avaliação (7.9); prova do calendário separada (7.8) |
| Chamada | Escola e professor da disciplina | Painel (aulas de hoje) e Disciplina, aba Chamada | aceita data e aluno inválidos (6.4); atalho na Grade e agenda não existe |
| Cancelar, reativar, remarcar aula; aula avulsa | Escola e professor da disciplina | **nenhuma tela hoje** (só no fluxo legado oculto; remarcar "só esta semana" pelo arrasto, só pela escola) | 8.5 |
| Pedido de aula aprovado | Escola | Pedidos (Grade e agenda) | o professor cria pedido; a escola não inicia pedido |
| Aula extra direta (`POST /aulas`) | Escola e professor da disciplina | fluxo legado oculto | contorna as regras do pedido (6.3) |
| Evento, prova, entrega no calendário | **só Escola** | Ano letivo | o professor não marca a própria prova (8.4) |
| Aviso | Escola geral; professor da disciplina | Avisos | autor anterior mantém poder (4.4); sem público só da equipe (8.9) |
| Boletim, frequência, situação | Escola; professor da disciplina; aluno o próprio | Painéis | duas fórmulas (7.4), aprovação pela média geral (7.1) |
| Falta por data do aluno | — | **nenhuma tela** | 8.8 |
| Assistente de grade | Escola | Disciplinas e Quadro semanal | dois fluxos independentes; aplicar proposta pode falhar (9.4) |

## 5. O que está certo (verificado, para ninguém procurar à toa)

- Todas as escritas do professor sobre disciplina, grade, aluno, evento e aula alheios devolvem `403`; a autorização segue o professor atual da disciplina nas notas.
- Nota exige aluno matriculado (`409`); a soma dos pesos é limitada a 100 (`409`).
- Desmatricular aluno que já tem nota é bloqueado.
- Só existe um semestre ativo por vez (`409` ao criar outro).
- Pedido e aprovação em semestre encerrado dão `409`.

## 6. Como agrupar a correção (proposta, sem implementar)

1. **Integridade do diário de classe** (6.1, 6.3, 6.4, 6.5, 6.7, 6.8, M1, M2, 5.4): chamada, aula avulsa, regenerar grade, cancelamento e feriado precisam de uma regra só de "esta data aceita aula?".
2. **Ciclo do semestre** (5.1, 5.2, 5.3, 5.7, 5.8, 5.9, M3, M4, M5): filtrar por semestre ativo, fechar pendências, tirar o 2026 fixo, copiar o semestre anterior.
3. **Vínculos escolares** (1.1, 1.2, 1.3, 2.1, 3.1, 3.2, 3.3): decisão de produto primeiro (aluno pertence a uma turma? matrícula tem vigência?).
4. **Resultados** (7.1, 7.2, 7.3, 7.4, 7.6, 7.10, M6, M7): uma fórmula de frequência no servidor e o portal só exibe; aprovação por disciplina; conclusão de notas.
5. **Funções e telas** (8.1 a 8.8, 6.9 a 6.10, 9.4): cancelar e reativar aula, cadastro de turma e sala, professor edita a própria ocupação e marca prova, editar avaliação, um editor de disciplina só.
6. **Execução e proteção de dados** (9.1, 9.2, 9.3, 9.5, 9.6, 9.7): exclusão que pede confirmação ou arquiva, salvar disciplina e grade numa chamada só.

## 7. Decisões de produto que travam a correção

- O aluno pertence a **uma turma** (cadastro) ou continua deduzido das matrículas?
- A matrícula tem **data de início e saída** (transferência, entrada tardia)?
- A aprovação é **por disciplina** (e a média e a frequência mínimas são configuráveis)?
- O que significa **feriado por turma**, e eventos pertencem a um semestre?
- O professor pode **marcar a própria prova** e **informar a própria disponibilidade**?
- O semestre novo **copia** disciplinas, grades e matrículas do anterior?
- Excluir disciplina ou aluno com histórico deve ser **proibido, arquivado ou confirmado**?

## Status das correcoes (07/10/2026)

Corrigido no ramo `fase10-grade-agenda`, cada item com teste na suite:

- Etapa 1 (e86d853): turma do aluno e matricula automatica R1 a R5 (`docs/superpowers/specs/2026-10-07-att3-turma-do-aluno-design.md`).
- Lote T2a (043bd61, a07ddc9, 884eb87): grade que preserva aulas futuras canceladas, remarcadas ou com chamada; aula avulsa com as mesmas conferencias do pedido; chamada recusa data fora do semestre, sem aula prevista, feriado e aluno nao matriculado; reativar aula reconfere; uma aula por disciplina por dia; pedido so em data futura; ocupacoes e troca de professor, sala ou turma conferem as aulas futuras (a aula da grade nao e revalidada por feriado); eventos por turma e pelo ano do semestre; `/portal/estado` so do semestre exibido.
- Lote T2b (40375e0, 53397c0): choque de horario do aluno ao matricular (3.1), matricula repetida (3.5), `PATCH /avaliacoes/{id}` (7.9), exclusao de disciplina e de aluno com nota ou chamada recusada (9.1, 9.2) e frequencia geral por total de presencas sobre total de aulas (7.4).

Consequencia para quem testa: uma disciplina ou aluno que recebeu nota ou chamada nao e mais excluido pela API; os testes de navegador deixam esse historico ate o proximo `python seed.py --apagar-tudo`.

Fora desta etapa, seguem como estao: aprovacao por disciplina (7.2), avaliacao pendente depois da primeira nota (7.6), vigencia de matricula, frequencia por horas, feriado por turma, professor marcando prova ou informando disponibilidade, copiar ou editar semestre.
