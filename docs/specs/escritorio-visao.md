# Visão: LexGraph como escritório web do advogado

Data: 2026-12-05. Tarefa T004 da rodada noturna. Documento de produto: não implementa nada.

## 1. Visão

O LexGraph deve ser o escritório web do advogado. Quatro pilares, nesta ordem de valor:

1. **Controle do processo.** Cada processo é uma sala com peças, ficha, partes, equipe, prazos e notas. O escritório vê todas as salas e todos os prazos num lugar só.
2. **Ajuda durante o processo.** Análises, alertas, consistência das citações e pendências aparecem onde o advogado trabalha. Não ficam numa tela separada.
3. **Argumentação e defesa.** Quadro de teses a favor e contra, respostas às teses da parte contrária e simulador de audiência (`docs/specs/simulador-audiencia.md`).
4. **Organização visual e em documentos.** Hierarquia clara na tela. Tudo que importa sai em documento (DOCX) para o cliente, para o juízo ou para o arquivo.

Restrições que valem para tudo:

- Os dados de teste são sintéticos. Nenhuma peça real vai a serviço externo.
- Todo uso de IA segue a governança do README: provedor aprovado (`governance.py`), mascaramento de dados pessoais e telemetria (`llm.py`). Cada entrega precisa ter primeiro um caminho sem IA.

## 2. Mapa do que existe

### 2.1 Backend (`backend/app/`)

As rotas estão todas em `main.py`. Estado no código: pytest com 154 testes passando e ruff limpo em 2026-12-05.

| Pilar | Módulo | O que faz | Rotas principais |
|---|---|---|---|
| Controle | `processes.py` | Sala, peças, ficha (U1), partes, situação e checklist calculados, segredo de justiça, consulta por CNJ | `GET/POST /api/processes`, `POST /api/processes/rooms`, `GET/PATCH/DELETE /api/processes/{id}`, `PUT .../parties`, `POST/PATCH/DELETE .../documents/{doc}`, `POST /api/processes/lookup`, `GET /api/processes/cnj`, `POST /api/processes/sample` |
| Controle | `permissions.py`, `auth.py` | Acesso por perfil (RBAC) e por sala; sessão por token | `GET/PUT .../members`, `/api/auth/*` |
| Controle | `tasks.py`, `prazos.py` | Tarefas e prazos da sala; contagem em dias úteis do CPC, com feriados e recesso | `GET/POST .../tasks`, `PATCH/DELETE /api/tasks/{task}`, `GET /api/prazos` |
| Controle | `notes.py` | Notas da equipe. Uma nota só vai à IA se tiver a marca `ai` | `GET/POST .../notes`, `PATCH/DELETE /api/notes/{note}` |
| Controle | `datajud.py` | Monitor de movimentações pela API pública do CNJ | `POST .../datajud` |
| Ajuda | `jobs.py`, `generation.py`, `llm.py` | Análises longas em segundo plano (9 modos), resumo por peça, chat da sala | `POST/GET .../analyses`, `POST .../documents/{doc}/digest`, `POST .../ask`, `GET .../chats`, `GET /api/jobs/{id}[/events]` |
| Ajuda | `consistency.py`, `legal.py`, `corpus.py` | Consistência das citações em três camadas; vigência das normas no acervo DuckDB | `POST .../consistency`, `POST .../analyze`, `GET /api/corpus[/search]` |
| Argumentação | `arguments.py` | Mapa de argumentos, proposta por peça, confirmação, rebate, decisão do juízo, quadro a favor e contra | `GET/POST .../arguments`, `POST .../arguments/confirm`, `POST .../documents/{doc}/arguments/extract`, `GET .../board`, `PATCH/DELETE /api/arguments/{arg}` |
| Documentos | `exports.py` | DOCX de parecer e de redline, **só para contratos** | `GET /api/contracts/{id}/opinion.docx`, `.../redline.docx` |
| Contratos e governança (demo) | `contracts.py`, `extraction.py`, `rules.py`, `context.py`, `notify.py`, `governance.py` | Revisão contratual, políticas, exceções, aprovações, impacto, consultas com fonte, auditoria, avaliação | `/api/contracts/*`, `/api/policies/*`, `/api/exceptions`, `/api/approvals`, `/api/delegations`, `/api/impact/*`, `/api/context/*`, `/api/audit*`, `/api/evaluation/*`, `/api/governance/*` |
| Base | `store.py`, `seed.py`, `jev.py` | Grafo e armazenamento, cenário de demonstração, cliente Jev (testes artificiais) | `/api/graph/*`, `/api/ontology`, `/api/documents/*`, `/api/demo/*` |

### 2.2 Frontend (`frontend/src/`)

Navegação por hash (`App.tsx`), com 13 páginas em `lib/catalog.ts`. O menu lateral tem 4 seções:

| Seção do menu | Página | Componente | Serve ao escritório? |
|---|---|---|---|
| Trabalho | Início | `pages/Overview.tsx` (`Overview`) | Pouco: o título é "Revisão de contratos". Tem um card "Processos com alerta" |
| Trabalho | Contratos / Revisão jurídica | `Overview.tsx` (`Contracts`), `Review.tsx` | Não (demo de contratos) |
| Trabalho | Processos judiciais | `pages/processes/index.tsx` | Sim: lista de salas e a sala |
| Trabalho | Consultas | `pages/Context.tsx` | Em parte: perguntas com fonte, mas sem escopo de sala |
| Governança | Decisões, Impacto, Políticas | `pages/Governance.tsx` | Não (demo de contratos) |
| Acervo | Documentos, Grafo | `pages/Documents.tsx`, `pages/Graph.tsx` | Em parte: acervo e grafo globais |
| Sistema | Auditoria, Avaliação, Configurações | `pages/Operations.tsx` | Administração |

Dentro da sala (`pages/processes/`):

- Prontos e ligados: `RoomHeader.tsx` (ficha, editar, chat na gaveta), `CaseFiles.tsx` (autos), `PieceDrawer.tsx`, `EditProfile.tsx`, `NewRoomWizard.tsx` (assistente "Nova sala", T007), `overview.tsx` (Painel, com `NotesPanel`), `tasks.tsx`, `arguments.tsx` (quadro), `analyses.tsx`, `chat.tsx`.
- Prontos, mas sem ligação: `SituationStrip.tsx` e `andamento.tsx`. A T009 ficou bloqueada, e o código dela não está no branch: `index.tsx` ainda tem `kpis`, a aba `chat` e `TimelinePanel`.
- Legado a limpar: `panels.tsx` (`AnalysisPanel`, `TimelinePanel`, `PartyColumn`). Está previsto na T010.

### 2.3 Especificações e fila

- `sala-do-processo.md`: fases F0 a F4. O backend está pronto e o frontend, parcial.
- `sala-pre-cadastro-e-ux.md`: fases U1 a U5. U1 está pronta. U2 e U3 estão parciais: faltam T008, T009 e T010. U4 é a T011. U5 ainda não tem tarefa.
- `simulador-audiencia.md`: fase 1 nas tarefas T012 a T014. Fases 2 a 4 sem tarefa.
- T005 vai diagnosticar a organização da informação. Este documento não repete esse diagnóstico, só aponta as lacunas de estrutura.

## 3. Lacunas em relação à visão

As lacunas têm um código (L1, L2…) para as ondas poderem citá-las.

### Controle do processo

- **L1. Não há visão do escritório.** Os prazos só aparecem dentro de cada sala (`GET /api/processes/{id}/tasks`). Falta uma agenda com os prazos e tarefas de todas as salas que o ator pode ver, agrupados por "vencidos", "hoje", "esta semana" e "depois", com filtro por responsável.
- **L2. O Início é a demo de contratos.** O advogado abre o produto e vê "Revisão de contratos". Ele deveria ver os prazos da semana, as salas com alerta alto, as peças não conferidas e as análises recém-concluídas.
- **L3. O menu mistura o escritório com a demo de governança de contratos.** São 13 páginas, e 7 delas não servem ao advogado de contencioso. As páginas do escritório deveriam vir primeiro e as de contratos e governança, num grupo próprio.
- **L4. A sala está incompleta no frontend.** Faltam a faixa de situação, as 7 abas e o Andamento (T009, cujo código se perdeu), o onboarding (T008), a limpeza de Fundamentos e Prazos (T010), a lista com filtros (T011) e o acabamento de U5.
- **L5. Não há visão de cliente.** O cliente só existe como parte de uma sala. Falta uma lista "salas deste cliente" (busca por nome da parte do lado do cliente), sem criar entidade nova por enquanto.
- **L6. O DataJud não gera trabalho.** Uma movimentação nova não vira alerta nem tarefa sugerida na sala.

### Ajuda durante o processo

- **L7. As análises não viram ação.** O modo "Próximos passos" devolve texto. Falta transformar o resultado em tarefas sugeridas, que o advogado confirma com um clique. Os prazos mencionados nas peças já viram tarefa na T010.
- **L8. Não há caixa de pendências.** Peça não conferida, citação revogada, tese contrária sem resposta e ficha incompleta aparecem cada uma num lugar. Falta uma lista única por sala (no Painel) e outra no Início.
- **L9. A consulta não tem escopo de sala.** A página Consultas pergunta ao grafo inteiro, e o chat da sala fica numa gaveta. Basta deixar claro na tela qual dos dois responde o quê. Não é preciso criar outro recurso.

### Argumentação e defesa

- **L10. O simulador de audiência não existe ainda.** A fase 1 está na fila (T012 a T014). A fase 2, com os três agentes (juiz, polo ativo e polo passivo), vem depois.
- **L11. Não há minuta.** O modo "Responder teses" dá um esqueleto em texto, mas não existe um documento de trabalho. Falta gerar o esqueleto de minuta da peça (contestação, réplica ou memorial) a partir das teses confirmadas e das respostas, primeiro sem IA e com as fontes citadas.
- **L12. Não há banco de teses do escritório.** Cada tese fica presa à sua sala. Falta reaproveitar uma tese confirmada em outra sala, como cópia com origem registrada.

### Organização visual e documentos

- **L13. Não há exportação do processo.** `exports.py` só gera DOCX de contratos. Faltam três documentos: (a) o quadro de teses; (b) o dossiê da audiência; (c) o relatório da sala (ficha, situação, prazos e pendências), que também serve para atualizar o cliente (`ClientNotice.tsx` hoje só mostra texto).
- **L14. A hierarquia da informação é fraca.** A T005 vai fazer esse diagnóstico. Este documento só registra que as lacunas L2, L3 e L8 são estruturais e vêm antes dos ajustes de tela.

## 4. Três ondas de prioridade

Critério: primeiro o advogado precisa confiar no controle (prazo perdido é o pior erro). Depois vêm a ajuda e a argumentação. Por último, os documentos e o reaproveitamento.

### Onda 1: o escritório no controle (L1 a L4)

Objetivo: abrir o LexGraph e saber o que vence, onde e com quem.

1. Fechar a sala: refazer a T009 e depois fazer T008, T010 e T011.
2. Agenda do escritório, no backend: `GET /api/agenda` com as tarefas abertas de todas as salas que o ator pode acessar (respeitando `room` e o segredo de justiça), ordenadas por vencimento e agrupadas por faixa. Sem IA.
3. Agenda no frontend: uma página "Agenda" no menu, com filtros "Minhas" e "Todas", e cada item levando à aba Prazos da sala.
4. Início do escritório: cards "Prazos desta semana", "Salas com alerta alto" e "Peças não conferidas". O resumo de contratos desce para um card secundário.
5. Menu: a seção "Escritório" (Início, Processos, Agenda, Consultas) vem primeiro. Contratos, Revisão, Governança e Avaliação vão para o grupo "Contratos e governança". Os hashes antigos continuam funcionando.

Aceite da onda: o teste do backend da agenda cobre a sala sem acesso (fica fora), o segredo de justiça e a ordem por vencimento. Os greps confirmam a seção "Escritório" em `catalog.ts`. O build passa.

### Onda 2: ajuda e argumentação no fluxo (L7, L8, L10, L6)

Objetivo: o sistema aponta o que fazer e ajuda a testar a tese.

1. Simulador, fase 1 (T012 a T014) e depois a fase 2 com os três agentes, conforme a spec.
2. Pendências da sala, calculadas sem IA a partir de `situation`, `arguments` e `consistency`. Aparecem como bloco no Painel e somadas no Início.
3. Tarefas sugeridas a partir de "Próximos passos" e de movimentação nova do DataJud. São propostas: só viram tarefa depois que o advogado confirma.

Aceite da onda: as pendências e as sugestões têm testes sem rede. A IA só roda com provedor aprovado, e há um teste com `LEXGRAPH_APPROVED_PROVIDERS` vazio.

### Onda 3: documentos e reaproveitamento (L11 a L13, L5)

Objetivo: o trabalho sai do sistema em documento e volta a ser usado em outros casos.

1. DOCX do quadro de teses e do dossiê da audiência, reaproveitando `exports.py`.
2. Relatório da sala em DOCX, também usado na atualização ao cliente.
3. Esqueleto de minuta a partir das teses confirmadas: estrutura e fontes sem IA. Redação com IA só depois, com mascaramento.
4. Banco de teses: copiar uma tese para outra sala com a origem registrada.
5. Lista de salas por cliente.

Aceite da onda: cada DOCX tem um teste que abre o arquivo com `python-docx` e confere os títulos e as fontes citadas. Nenhum dado pessoal sai sem mascaramento.

## 5. Tarefas de executor que decorrem (para o próximo planejador)

Estas tarefas não foram criadas na fila nesta rodada, porque a T004 pede só o documento. Crie-as na ordem, uma por rodada.

Situação em 2026-12-05: as tarefas 1, 2 e 3 estão na fila como T015, T016 e T017. A agenda usa a faixa "próximos 5 dias úteis" (o mesmo horizonte da lista de salas) no lugar de "esta semana". As tarefas 4 e 5 ainda não foram criadas.

Atualização em 2026-12-05 (planejador, rodada da madrugada): T025 e T026 estão concluídas. As tarefas seguintes estão na fila: pendências somadas no Início (onda 2, item 2), como T030 (backend) e T031 (frontend); "Próximos passos" virando propostas de tarefa (onda 2, item 3, lacuna L7), como T032. A parte de DataJud da L6 já existe em `tasks.from_movements`. A onda 3 começa pelo roteiro da audiência em DOCX (T033), que também é a fase 4 do simulador.

Atualização em 2026-12-05: a tarefa 4 foi feita na T020. A tarefa 5 está na fila como T025, com a rota no detalhe da sala (`pendencias`, ao lado de `situation` e `readiness`). O bloco no Painel é a T026.

Atualização em 2026-12-05 (planejador, manhã): T033 entregou o dossiê da audiência em DOCX (onda 3, item 1, parte b). O quadro de teses em DOCX (L13a) está na fila como T039, com a mesma organização da tela (`argslib.board`). O relatório da sala (L13c) vem depois dela e reaproveita o mesmo módulo.

Atualização em 2026-12-05 (planejador, manhã, segunda rodada): T039 está no branch. O botão do quadro em DOCX na aba Teses é a T041. O relatório da sala (L13c) é a T042, no backend, com as seções Ficha, Situação, Prazos abertos e Pendências. O botão dele na atualização ao cliente (`ClientNotice.tsx`) é a T043.

Atualização em 2026-12-05 (planejador, manhã, terceira rodada): os itens 1 e 2 da onda 3 estão no branch. Os itens 3 (minuta, L11) e 4 (banco de teses, L12) estão especificados em `minuta-e-banco-de-teses.md` e na fila como T049, T051 e T052. A rota de "Próximos passos" (T032) não tinha botão na tela; ele é a T048. O item 5 (salas por cliente, L5) ainda não foi criado.

1. Onda 1, item 2: `backend/app/tasks.py` (função `agenda`), a rota em `main.py` e `backend/tests/test_agenda.py`.
2. Onda 1, item 3: a página `frontend/src/pages/Agenda.tsx`, a entrada em `catalog.ts` e a ligação em `App.tsx`.
3. Onda 1, item 5: as seções do menu em `catalog.ts`. Só reordena e renomeia, sem tirar nenhuma página.
4. Onda 1, item 4: os cards do escritório em `pages/Overview.tsx`. Depende das tarefas 1 e 3.
5. Onda 2, item 2: `backend/app/processes.py` (função `pendencias`) e o teste. O bloco no Painel fica para a tarefa seguinte.
