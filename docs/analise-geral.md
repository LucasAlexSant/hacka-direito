# Análise geral do LexGraph e rodada de melhorias

Written for: a equipe que mantém o LexGraph (desenvolvimento e produto), com o usuário como responsável pela decisão de prioridades.

## 1. Estado do repositório

Até esta rodada havia três fontes de trabalho: o `main` (commit `62d7bbe`), as alterações não commitadas na árvore principal e o branch `noturno/2026-12-05`, feito pela rodada noturna de agentes em um worktree separado.

O branch noturno trazia 49 commits com a fila de tarefas, as especificações da sala, o simulador de audiência, a agenda, as pendências e os relatórios em DOCX. As alterações não commitadas eram uma versão paralela das telas de processos, com a faixa de Autos, o estado vazio de Teses com anexo e ajustes de layout.

A união foi feita em três passos:

1. Fast-forward do `main` para o branch noturno (`25a3261`).
2. Reaplicação das alterações não commitadas por cima dele: em arquivos que só uma das versões mudou, ficou a mudança; em arquivos que as duas mudaram, ficou a versão do agente, que segue a especificação da sala e tem testes. Do lado local, foram portados o estado vazio de Teses com anexo e a faixa de Autos. Os ajustes de layout do assistente, da faixa de situação e do cabeçalho foram mantidos.
3. Commit de checkpoint do resultado mesclado (`74f1662`).

O stash `stash@{0}` guarda a versão local anterior à mescla. Ele pode ser descartado quando o time confirmar que nada faltou.

Em um único projeto e em uma única branch (`main`) estão agora: backend, frontend, especificações, fixtures e a documentação. Não foram versionados `scripts/noturno/` (fila e logs do orquestrador) e `data/logs-dev/` (logs locais).

## 2. Pontos fortes

- Modelo de dados consistente: a sala é um nó `LegalCase`, e as peças, as normas, os precedentes, as partes e os contratos ligam-se por arestas tipadas e validadas contra um esquema (`backend/app/store.py`).
- Governança explícita: nenhum dado sai sem o provedor estar em `LEXGRAPH_APPROVED_PROVIDERS`, e cada envio fica registrado com hash, bytes e mascaramento.
- Motor de regras determinístico e separado da IA. A IA propõe, a pessoa confirma.
- Testes de integração com bancos temporários e sem rede (273 testes, ruff limpo).
- Cobertura funcional ampla: sala do processo, quadro de teses, análises, prazos com recesso e feriados, tarefas, notas, DataJud, webhook, exportações DOCX e CSV.

## 3. Riscos e dívidas encontrados

Ordenados pelo impacto.

| Prioridade | Achado | Situação |
| --- | --- | --- |
| Alta | `GET /api/graph`, a busca, o detalhe de nó, os vizinhos e o painel de base legal do contrato mostravam salas fora da equipe, com número, classe e valor da causa. | Corrigido nesta rodada, com testes em `test_visibility.py`. |
| Alta | `POST /api/processes/{id}/documents` e `POST /api/processes` chamavam a leitura de PDF (até 30 s, em processo filho) dentro de um endpoint `async`, o que bloqueava o loop de eventos da API inteira. | Corrigido: a leitura roda em thread. |
| Alta | Um arquivo binário com extensão `.txt` era aceito e virava texto com caracteres trocados (`decode("cp1252", errors="replace")`). | Corrigido: detecção de binário, UTF-16 com BOM e recusa com motivo. |
| Alta | Autenticação por perfil simulado, sem senha. | Em aberto. É a limitação já documentada no README; produção exige OIDC ou SSO. |
| Média | `main.py` (cerca de 2 100 linhas) e `processes.py` (cerca de 1 600 linhas) concentram rotas e regras. | Em aberto. Separar em routers por domínio (processos, grafo, governança, contratos). |
| Média | Duas versões da interface de processos divergiram (a do usuário e a do agente). A mescla ficou com a do agente. Perderam-se, da versão do usuário, o Painel em duas colunas com `@container` e a estrutura de rascunho de tarefa. | Em aberto: decidir se o layout em duas colunas volta. A versão do usuário está no stash. |
| Média | O pacote inicial do front tinha 1 MB (motion, react-dom, lucide e o grafo). | Reduzido para 777 kB. O grafo (`@xyflow/react`, 210 kB) e as páginas pouco usadas carregam sob demanda. Ainda há aviso de chunk grande. |
| Média | Sessão com segredo aleatório, se `LEXGRAPH_AUTH_SECRET` não estiver definido: os tokens expiram a cada reinício. | Documentado; definir o segredo no `.env` resolve no desenvolvimento. |
| Baixa | Mistura de finais de linha CRLF e LF nos arquivos da árvore de trabalho, por causa de `core.autocrlf`. Não há `.gitattributes`. | Em aberto: criar `.gitattributes` com `* text=auto`. |
| Baixa | Branch `noturno/2026-12-05` e o worktree `d:/dev/hacka-direito-noturno` continuam existindo. | Em aberto: remover quando o time confirmar a mescla. |

## 4. O que esta rodada entrega

### Pedido original: peças no grafo, anexos e fase do processo

- **Peças no grafo.** Cada peça já era um nó `Document`. Agora ela também tem aresta `DOCUMENT_CITES_NORM` para cada norma e precedente que cita, na seção onde aparece. A aresta da sala continua como resumo. Recalcular a sala substitui essas arestas sem duplicar (`processes.cite_from_pieces`, teste `test_piece_nodes_cite_the_norms_they_use_in_the_graph`).
- **Validação de anexos.** Ver as validações no item 3. Arquivo vazio, PDF sem cabeçalho, binário e codificação não reconhecida recebem mensagem específica. Testes em `test_upload_validation.py`.
- **Interface por fase.** A ficha define a fase, e `processes.PHASE_FOCUS` define, para cada uma, a ordem das abas, as pendências que saem do Painel e a frase de orientação. Na interface, a faixa acima das abas mostra o foco e permite **Mostrar tudo**, e a escolha fica salva no navegador. Prazo vencido nunca sai do Painel (teste `test_phase_focus_*`).

### Revisão e melhorias

- Vazamento de salas fechado no grafo, na busca, no detalhe de nó, nos vizinhos, na consulta à IA sobre contrato e no painel de base legal do contrato.
- Leitura de PDF fora do loop da API.
- Validação de formato dos anexos.
- Lazy loading do grafo e das páginas pouco usadas no front.

### API pública gratuita

Avaliei quatro candidatas. Só uma foi implementada.

| API | Decisão | Motivo |
| --- | --- | --- |
| DataJud (CNJ) | Já integrada | Monitor de movimentos e pré-cadastro da sala. |
| BrasilAPI, CNPJ (`/api/cnpj/v1/{cnpj}`) | **Implementada** (`backend/app/cnpj.py`) | Situação cadastral das partes empresariais (ativa, baixada, inapta, suspensa ou nula). Muda a análise de risco e a execução contra a parte. Só o CNPJ sai, com provedor `brasilapi` aprovado e envio registrado. |
| BrasilAPI, feriados nacionais | Não adotada | O cálculo local de `prazos.py` já cobre os feriados nacionais fixos e móveis, e a demonstração funciona offline. |
| IBGE, localidades | Candidata | Validar município e comarca da ficha. Não implementada nesta rodada. |
| LexML Brasil (busca de legislação) | Candidata | Conferir normas que não estão no acervo local. Não implementada nesta rodada. |
| Dados abertos de STF e STJ | Candidata, com cautela | Jurisprudência exige curadoria e revisão de vigência antes de virar fonte. Não implementada nesta rodada. |

A integração com a BrasilAPI foi testada com a chamada mockada (`backend/tests/test_cnpj.py`). Não houve chamada real à API nesta sessão: o formato da resposta e o endpoint precisam ser confirmados em um teste controlado antes de uso com clientes reais.

## 5. Verificação desta rodada

- `pytest backend/tests`: 273 passaram.
- `ruff check backend`: sem erros.
- `tsc --noEmit --noUnusedLocals --noUnusedParameters` no frontend: sem erros.
- `npm run build`: concluído. Pacote inicial de 777 kB, grafo em chunk de 210 kB.

## 6. Próximos passos sugeridos

1. Decidir sobre o layout em duas colunas do Painel e remover o stash.
2. Autenticação real (OIDC ou SSO) antes de qualquer uso fora da demonstração.
3. Separar `main.py` e `processes.py` em routers e módulos de domínio.
4. Validar a BrasilAPI contra a API real com um CNPJ público de teste, antes de liberar o provedor.
5. Acrescentar `.gitattributes` e normalizar os finais de linha.
6. Avaliar IBGE e LexML como próximas fontes públicas, com a mesma regra de aprovação de provedor.
