# Especificação: ficha da sala, criação guiada e tela da sala

Documento de implementação para um agente de código. Ele continua [sala-do-processo.md](sala-do-processo.md): a sala com várias peças, o quadro de teses, as análises, os prazos e as notas já existem. Esta especificação faz três coisas:

1. **Ficha do processo.** A pessoa preenche as informações importantes do caso antes de criar a sala, e não só o número CNJ.
2. **Criação guiada.** O formulário de 4 campos da barra lateral vira um assistente em etapas.
3. **Tela da sala.** A sala deixa de ser uma lista de informações e passa a responder, no topo, o que o advogado precisa saber.

Siga as fases na ordem. Não comece uma fase antes de a anterior passar em todos os critérios de aceite.

## 0. Antes de começar

1. Rode `git status`. Se houver alterações não commitadas (a implementação da sala ainda pode estar sem commit), **pare e peça ao usuário para commitar**. Não use `git stash`, `git reset`, `git checkout --` nem apague arquivos para limpar a árvore.
2. Confirme a base verde:
   - Windows: `.\.venv\Scripts\python.exe -m pytest backend/tests -q` e `.\.venv\Scripts\python.exe -m ruff check backend`
   - Linux/macOS: `.venv/bin/python -m pytest backend/tests -q` e `.venv/bin/python -m ruff check backend`
   - `npm run build --prefix frontend`
   - `npx tsc --noEmit -p tsconfig.json --noUnusedLocals --noUnusedParameters` (dentro de `frontend/`)
3. Faça um commit por fase (U1, U2…), com mensagem em português no imperativo, no estilo do histórico ("Adiciona…", "Corrige…").
4. Valem todas as convenções da seção 2 de `sala-do-processo.md` (persistência, grafo, `today()`, permissões, IA com mascaramento, tarefas longas, testes sem rede, textos em pt-BR). Não adicione dependências Python nem npm.

## 1. Diagnóstico da tela atual

O que está hoje no código e o problema de cada ponto. Cada item tem uma correção nas fases abaixo.

| # | Onde | Problema |
|---|------|----------|
| D1 | `frontend/src/pages/processes/index.tsx`, `NewRoomForm` | A criação é um formulário espremido na coluna de 300 px, acima da lista, com número, título, lado do cliente e segredo. Não pede nome do cliente, parte contrária, fase, objetivo, equipe nem prazo em curso. A API já aceita `client_party`, mas a tela não envia. A sala nasce vazia, com indicadores zerados e partes "Não identificado". |
| D2 | `index.tsx`, `PageHeader` | Há três ações concorrentes: "Nova sala", "Carregar exemplo" e "Anexar processo". O botão principal, "Anexar processo", cria a sala de forma implícita. A pessoa não sabe qual caminho usar. |
| D3 | `RoomHeader.tsx` | O título é o número CNJ em fonte monoespaçada. O cliente não é nomeado nem destacado. O seletor "Lado do cliente" e a edição de equipe ficam abertos no cabeçalho: configuração ocupando o lugar da leitura. |
| D4 | `index.tsx`, `kpis` | Os quatro indicadores são contagens: alertas, leis, prazos e contratos. Eles não dizem em que fase o processo está, qual é o próximo prazo e quando vence, qual foi o último andamento e como estão as teses. |
| D5 | `index.tsx`, `tabs` | São oito abas, fora da ordem do trabalho. O chat é uma aba e por isso tira a pessoa do contexto. A cronologia fica separada dos autos. |
| D6 | `CaseFiles.tsx` | Cada peça mostra três campos de edição e dois ou três botões, sempre abertos. Com 4 peças ou mais, a coluna vira um formulário longo, repetido ao lado de todas as abas. Não há sinal de qual classificação foi detectada pelo sistema e qual foi conferida por alguém. |
| D7 | `panels.tsx`, `OverviewPanel` | O resumo abre com um aviso técnico (acervo não importado) e com botões de IA, antes de mostrar o caso. Os pedidos não dizem de qual parte são. "Prazos mencionados", que são só transcritos, aparecem ao lado dos prazos reais e confundem. Não há ficha do caso: objetivo, risco e valor. |
| D8 | `index.tsx`, `ProcessList` | A API devolve `next_due` e `overdue`, mas a lista não usa. A ordem é por data de criação. O agrupamento "Com/Sem número CNJ" não ajuda. O cliente não se distingue da parte contrária. |
| D9 | `CaseFiles.tsx` | O limite do campo de data usa a data do navegador (`new Date()`). O servidor usa `today()` (`LEXGRAPH_DATE`). Na demonstração, as duas datas divergem. |
| D10 | `processes.py`, `create` e `refresh` | Em sala sem número, o rótulo do nó `LegalCase` no grafo é o título livre. Com títulos como "Fulano × Beltrano", nomes de pessoas vão para o grafo, e `/api/graph` mostra todos os `LegalCase` a qualquer perfil. |

## 2. Princípios que guiam as decisões

1. **Três perguntas no topo.** A sala responde, sem rolar a tela: onde o processo está, o que precisa ser feito e até quando, e como o caso está para o cliente.
2. **Cliente primeiro.** O caso é nomeado pelas partes, com o cliente à esquerda e marcado. O número CNJ é o identificador e fica na segunda linha.
3. **Uma ação principal por tela.**
4. **Ler primeiro, editar quando precisar.** Campos de edição saem da vista e vão para gavetas ("Editar ficha", "Conferir peça").
5. **Toda informação mostra a origem.** As origens possíveis são: informado pela equipe, DataJud, extraído de uma peça (com o selo da peça) e IA.
6. **Nenhum vazio sem próximo passo.** Toda área vazia diz o que fazer e tem o botão para fazer.
7. **Dado automático não sobrescreve dado informado.** O que a equipe informou prevalece sobre o que foi extraído das peças. O conflito vira alerta, não vira troca silenciosa.

## 3. Fase U1: ficha do processo no backend

### 3.1 Modelo de dados

Novos campos no registro da sala (tabela `processes`). Registros antigos não têm esses campos: trate a ausência como valor vazio, sem migração.

```
profile {
  area          "cível" | "consumidor" | "empresarial" | "trabalhista" | "tributário" | "administrativo"
                | "penal" | "outra" | null
  phase         "pré-processual" | "postulatória" | "saneamento" | "instrutória" | "decisória" | "recursal"
                | "cumprimento de sentença" | "execução" | "encerrado" | null
  court_unit    str ≤ 160 | null        vara ou órgão julgador ("2ª Vara Empresarial de São Paulo")
  classe        str ≤ 120 | null        classe informada; prevalece sobre a extraída
  subjects      list[str ≤ 120], até 10  assuntos
  filed         "AAAA-MM-DD" | null     data de distribuição; não pode ser posterior a today()
  value         float ≥ 0 | null        valor da causa informado; prevalece sobre o extraído
  objective     str ≤ 1000 | null       objetivo do cliente e estratégia
  objective_ai  bool, padrão true       se o objetivo entra nas análises com IA
  risk          "provável" | "possível" | "remota" | null   classificação contábil do risco de perda
  provision     float ≥ 0 | null        valor provisionado; só com risk definido
  contracts     list[str], até 10       IDs de contratos existentes, ligados pela equipe
  owner         str | null              responsável principal; precisa estar em members
  no_deadline   bool, padrão false      a equipe confirmou que não há prazo correndo
  sources       {campo: "informado" | "datajud"}   origem de cada campo preenchido
}
declared_parties [
  {"id": "PTY-<uuid4().hex[:8]>", "name": str 3..160, "side": "Polo ativo" | "Polo passivo",
   "role": str ≤ 40 | null, "doc": str | null, "client": bool, "counsel": str ≤ 160 | null}
]
```

Regras de validação (erro 422 com mensagem em pt-BR):
- `doc`: só dígitos depois de limpar a pontuação. Com 11 dígitos, confira o dígito verificador do CPF. Com 14, o do CNPJ. Outro tamanho é recusado. Escreva `valid_cpf` e `valid_cnpj` em `processes.py`, sem biblioteca nova.
- Parte com `client: true` precisa estar no polo de `client.side`. Se `client.side` for nulo e houver parte cliente, `client.side` passa a ser o polo dessa parte.
- Várias partes podem ser cliente (litisconsórcio), desde que todas no mesmo polo.
- `provision` sem `risk` é recusado.
- `profile.contracts`: cada ID precisa existir em `contracts`.
- `profile.owner` precisa estar em `members`.
- "Classificação contábil do risco" é a classificação usada para provisão (provável, possível, remota). Não use a sigla "CPC" nesse rótulo, para não confundir com o Código de Processo Civil.

`client.party` continua existindo, por compatibilidade. Ele passa a ser derivado: os nomes das partes declaradas com `client: true`, unidos por " e ". O campo `client_party` de `RoomIn` e `RoomPatch` continua aceito e, quando enviado sem `parties`, cria uma parte declarada cliente.

Na tabela `documents`, `metadata.reviewed` (bool) diz se tipo, polo e data foram conferidos por uma pessoa. É `true` quando a peça é anexada com `piece`, `side` e `filed` preenchidos, ou quando um `PATCH` da peça é feito. Ausente conta como `false`.

### 3.2 Agregação em `refresh`

- **Partes.** Comece pelas partes declaradas, com `sources: ["informado"]` e `documents: []`. Depois mescle as extraídas, pelo nome normalizado ou pelo mesmo CNPJ. Parte extraída que casa com uma declarada acrescenta o ID da peça em `documents` e `sources`, e preenche `cnpj`, `entity` e `entity_type` se vierem vazios. Nome, polo e papel declarados nunca são trocados.
- **Conflito de polo.** Parte declarada em um polo que a peça põe no outro gera alerta `{"level": "média", "kind": "polo_divergente", "title": "<nome> aparece no <polo> na peça <tipo · data>", "detail": "Na ficha, a parte está no <polo declarado>. Confira a ficha ou a peça.", "documents": [doc]}`.
- **Documento da parte.** Nas partes agregadas, guarde `cnpj` quando `doc` tiver 14 dígitos e `cpf` quando tiver 11. `governance.personal_names` continua funcionando: parte com CPF é pessoa física.
- **Valor e classe.** `classe = profile.classe or classe extraída` e `value = {"amount": profile.value, "text": <R$ formatado pt-BR>, "source": "informado"}` quando há `profile.value`. Sem valor informado, use o extraído, com `"source": <ID da peça>`. Formato de `text`: `R$ 1.250.000,00`.
- **Contratos informados.** Cada ID de `profile.contracts` entra em `contract_links` com `method: "informado pela equipe"` e `reason: "Contrato informado na ficha"`. Ele também gera a aresta `CASE_RELATES_TO_CONTRACT` com `document=None` (`s.edge` aceita). Ligação automática do mesmo contrato não duplica: a informada prevalece.
- **Rótulo no grafo (D10).** O nó `LegalCase` usa `Processo <número>` ou, sem número, `Sala <últimos 6 caracteres do ID>`. Nunca use o título livre. Corrija em `create` e em `refresh`.

### 3.3 Situação e checklist (calculados, sem IA)

`process_detail` (em `main.py`) passa a devolver três campos novos:

```
"today": today()
"situation": {
  "phase": profile.phase,
  "phase_hint": {"phase": str, "reason": "Última peça: <tipo · dd/mm/aaaa>"} | null,
  "next_task": {"id", "title", "due", "overdue", "soon", "business_days": int} | null,
  "last_event": {"date", "text", "source", "document"} | null,
  "theses": {"favor": n, "contra": n, "sem_resposta": n, "em_disputa": n} | null,
  "proposals": {"tasks": n, "arguments": n}
}
"readiness": {"done": n, "total": n, "items": [{"key": str, "label": str, "done": bool}]}
```

Como calcular cada campo de `situation`:
- **`phase_hint`.** Só existe quando a última peça com data sugere uma fase diferente de `profile.phase`. A sugestão segue o tipo dessa peça:
  - petição inicial, contestação ou réplica: postulatória;
  - laudo pericial ou ata de audiência: instrutória;
  - sentença: decisória;
  - recurso de apelação, agravo de instrumento, embargos de declaração ou acórdão: recursal;
  - decisão interlocutória cujo texto tem "saneador" ou "saneamento" (comparação normalizada): saneamento.
  - Para outros tipos, não há sugestão.
  - A sugestão só aparece na tela. Ela não é aplicada sozinha.
- **`next_task`.** É a tarefa aberta de menor vencimento, com o mesmo `overdue` e `soon` de `tasks.tasks_of`. `business_days` são os dias úteis de `today()` até `due`, negativo quando vencida. Crie `prazos.business_days_between(start, end, tribunal)` com o calendário de `is_business`, com teste.
- **`last_event`.** É o último item de `timeline` com data até `today()`.
- **`theses`.** Use as contagens das colunas de `arguments.board` quando há lado do cliente. Sem lado do cliente, é `null`.
- **`proposals`.** Conte as tarefas com status `proposta` e as teses não confirmadas.

Itens de `readiness`, nesta ordem:

| key | label | feito quando |
|-----|-------|--------------|
| `number` | Número CNJ válido | `cnj.valid`, ou `phase == "pré-processual"` |
| `client` | Cliente definido | `client.side` e ao menos uma parte com `client: true` |
| `adverse` | Parte contrária identificada | alguma parte (declarada ou extraída) no polo oposto ao do cliente |
| `pieces` | Peças nos autos | ao menos uma peça |
| `reviewed` | Peças conferidas | todas as peças com `reviewed` |
| `phase` | Fase atual definida | `profile.phase` |
| `objective` | Objetivo do cliente registrado | `profile.objective` |
| `deadline` | Prazo em curso cadastrado | tarefa aberta com vencimento, ou `profile.no_deadline` |
| `owner` | Responsável definido | `profile.owner` |

`cases.summary` (listagem) passa a incluir `profile.phase` como `phase`, `title`, `updated` e `due_soon`. `due_soon` é verdadeiro quando `next_due` existe e é menor ou igual a `tasks.horizon(court)`.

A listagem `GET /api/processes` fica nesta ordem:
1. salas com `overdue > 0`;
2. depois `next_due` crescente, com nulos no fim;
3. depois `updated` decrescente.

### 3.4 API

| Método e rota | Permissão | Corpo e resposta |
|---|---|---|
| `GET /api/processes/cnj?number=` | sessão | Confere o número sem criar sala. Resposta: o retorno de `parse_cnj` para o número (`number`, `valid`, `expected_check`, `year`, `segment`, `court`, `origin`, `origin_label`), mais `room` e `datajud`. `room` é `{"id", "title", "visible": true}` quando a sala existe e o ator a vê; `{"visible": false}` quando existe e ele não vê, sem ID nem título; `null` quando não existe. `datajud` é `true` quando `datajud.blocked()` é `None`. Número que `parse_cnj` não reconhece: 422. |
| `POST /api/processes/lookup` | `process:write` | Corpo `{"number"}`. Consulta o DataJud **sem criar sala**. Faz as mesmas checagens de `sync_datajud`: 503 se bloqueado, 422 se número inválido, 502 se o DataJud falhar, 404 "Processo não encontrado no DataJud." sem resultado. Resposta: `{"classe", "subjects": [...], "court_unit", "filed", "degree", "secret_level", "movements": n, "last_movement": {"date", "name"} \| null}`. Grava a transmissão com `governance.record`, como `sync_datajud`, com `purpose: "pré-cadastro DataJud"` e `documents: []`. Escreva `datajud.case_data(body)`, que lê `classe.nome`, `assuntos[].nome`, `orgaoJulgador.nome`, `dataAjuizamento` (só a data; o DataJud manda ora ISO, ora `AAAAMMDDhhmmss`: aceite os dois e devolva `AAAA-MM-DD`), `grau` e `nivelSigilo`. Campo ausente vira `null`. |
| `POST /api/processes/rooms` | `process:write` | `RoomIn` ganha os campos `parties: list[PartyIn]` (até 20), `profile: ProfileIn \| None`, `members: list[str]` (até 20; o criador entra sempre) e `deadline: DeadlineIn \| None`. `DeadlineIn` tem `title`, `start`, `amount`, `unit` e `owner`. Com `deadline`, cria a tarefa por `tasks.create(kind="prazo", origin={"type": "manual", "ref": None})`. Tudo numa transação: se algo falha, nada é gravado. Título vazio vira automático: `"<clientes> × <contrários>"` quando há partes declaradas; senão, o título atual. |
| `PATCH /api/processes/{id}` | `process:write` | `RoomPatch` ganha `profile: ProfileIn \| None`. O `profile` enviado é mesclado campo a campo; campo enviado como `null` é limpo. Grava auditoria com os nomes dos campos, nunca os valores. |
| `PUT /api/processes/{id}/parties` | `process:write` | Corpo `{"parties": [PartyIn]}`. Substitui as partes declaradas e chama `refresh`. |
| `PATCH /api/processes/{id}/documents/{doc}` | `process:write` | `PieceIn` ganha `reviewed: bool \| None`. Todo `PATCH` grava `reviewed: true`, salvo quando o corpo traz `reviewed: false`. |

O título automático muda quando as partes mudam, enquanto `title_auto` for verdadeiro.

A amostra `POST /api/processes/sample?completo=true` passa a preencher a ficha:
- cliente Nexora Serviços Financeiros S.A. no polo ativo e DataCloud Tecnologia Ltda. no polo passivo, ambas declaradas;
- `area: "empresarial"`, `phase: "saneamento"`, `risk: "possível"`, `owner` igual ao ator e `contracts: ["CTR-2026-042"]`;
- `objective`: "Receber a cláusula penal e os prejuízos do incidente; avaliar proposta de acordo."

### 3.5 IA e dados pessoais

Em `analysis_sources`:
- os fatos ganham `ficha_do_caso`, com `area`, `phase`, `risk` e `objective`;
- `objective` só entra quando `objective_ai` é verdadeiro;
- `provision` nunca entra.

Em todos os fatos enviados à IA, as partes levam só `name`, `side`, `role` e `cnpj`. **`cpf`, `doc` e `counsel` nunca saem do servidor.** Faça um teste que procure qualquer CPF da ficha no payload.

Os nomes de `counsel` também entram na lista de mascaramento (`names`), caso apareçam no texto das peças.

### 3.6 Testes de aceite (`backend/tests/test_case_profile.py`)

- `test_cria_sala_com_ficha_partes_equipe_e_prazo`: cria a sala com tudo preenchido. O detalhe traz `profile`, partes com `sources == ["informado"]`, `members`, `owner` e uma tarefa aberta com `due` calculado. `readiness.done` bate com os itens preenchidos.
- `test_parte_informada_aparece_sem_peca_e_mescla_com_extraida`: declara a Nexora e anexa a contestação de exemplo. Há uma só Nexora, com `sources` contendo `"informado"` e o ID da peça.
- `test_conflito_de_polo_gera_alerta`: declara a DataCloud no polo ativo e anexa a contestação. Surge o alerta `polo_divergente`, e a parte continua no polo ativo.
- `test_validacoes_da_ficha`: CPF e CNPJ com dígito errado, cliente no polo oposto, `provision` sem `risk`, contrato inexistente e `owner` fora da equipe. Cada caso dá 422.
- `test_valor_e_classe_informados_prevalecem`: `profile.value` e `profile.classe` vencem os extraídos, e `value.source == "informado"`.
- `test_conferencia_de_cnj_nao_revela_sala_alheia`: para quem é da equipe, `room.visible` é verdadeiro e traz o ID. Para quem não é, `{"visible": false}`, sem ID nem título.
- `test_consulta_datajud_preenche_sem_criar_sala`: simula `httpx.post` com um corpo de exemplo. A resposta traz `classe`, `court_unit` e `filed`. Nenhuma sala é criada, e há uma transmissão `datajud` gravada.
- `test_consulta_datajud_bloqueada_da_503`: sem `datajud` em `LEXGRAPH_APPROVED_PROVIDERS`.
- `test_objetivo_e_dados_pessoais_na_ia`: captura os fatos com `monkeypatch.setattr(main, "synthesize", ...)`. Com `objective_ai: false`, o objetivo não aparece. Com `true`, aparece. Nenhum CPF nem nome de advogado aparece em caso algum.
- `test_situacao_e_checklist`: com a amostra completa, `phase_hint` é nulo (fase já é saneamento), `last_event` existe e `next_task` reflete a tarefa criada. Com uma tarefa vencida, `business_days < 0`.
- `test_peca_conferida`: upload sem tipo, polo e data dá `reviewed: false`. Depois do `PATCH`, `true`. Upload com os três campos já dá `true`.
- `test_rotulo_do_grafo_nao_usa_titulo_livre`: sala sem número com título "Fulano × Beltrano". O nó `LegalCase` não contém "Fulano".
- `test_listagem_ordena_por_prazo`: três salas, uma com tarefa vencida e uma com prazo em 3 dias úteis. A ordem segue a regra de 3.3, e `phase` e `due_soon` vêm na linha.
- `test_amostra_completa_preenche_a_ficha`.
- Teste de `prazos.business_days_between`, incluindo recesso e feriado.

## 4. Fase U2: assistente "Nova sala"

### 4.1 Forma

- **Componente.** `frontend/src/pages/processes/NewRoomWizard.tsx`, aberto numa `Drawer` com `width="max-w-[760px]"`. Substitui `NewRoomForm`, que deve ser apagado.
- **Estrutura.** No topo, um indicador de etapas: `<ol>` com `aria-current="step"` na etapa atual, que mostra quais etapas estão completas. No rodapé fixo, os botões "Voltar", "Pular" (só nas etapas opcionais) e "Continuar", que vira "Criar sala" na revisão.
- **Validação.** É feita por etapa. Se um campo estiver errado, o foco vai para ele e a mensagem fica abaixo do campo, ligada por `aria-describedby`. Erro 422 do servidor é mostrado no campo citado; se não houver campo, aparece num `Notice` no topo da etapa.
- **Rascunho.** O rascunho fica só na memória, no estado de `Processes`. Fechar a gaveta não perde o que foi digitado enquanto a página estiver aberta. **Não grave rascunho em `localStorage` nem `sessionStorage`**, porque ele pode ter CPF e estratégia do cliente.
- **Fechar.** Fechar com alterações não salvas pede confirmação.
- **Campos obrigatórios.** Só três: polo do cliente, nome do cliente e número CNJ válido (este só quando a opção "sem número" não está marcada). Todo o resto é opcional e entra no checklist da sala.

### 4.2 Etapas e campos

**Etapa 1 · Processo**
- **Número CNJ.**
  - Máscara automática `NNNNNNN-DD.AAAA.J.TR.OOOO`. Aceita colar com ou sem pontuação.
  - Ao completar 20 dígitos, chama `GET /processes/cnj`, com 300 ms de espera depois da última tecla.
  - Número válido: mostra uma linha de confirmação, por exemplo "TJSP · Justiça dos Estados · 2025 · Unidade de origem 0100".
  - Dígito errado: mostra "Dígito verificador inválido: o esperado é 79."
- **Sala existente.**
  - `room.visible`: mostra um `Notice` "Este processo já tem sala." com o botão "Abrir sala", que fecha o assistente e seleciona a sala.
  - `room.visible === false`: mostra "Já existe uma sala para este processo. Peça acesso à equipe dela." e bloqueia "Continuar".
- **Opção "Ainda não tem número (pré-processual ou não distribuído)".** Esconde o campo do número e põe a fase em pré-processual.
- **Botão "Buscar dados no DataJud".**
  - Só aparece quando o número é válido e `datajud === true`.
  - Chama `POST /processes/lookup` e preenche os campos vazios: classe, vara, data de distribuição e assuntos.
  - Se `secret_level > 0`, marca o segredo e explica o motivo.
  - Cada campo preenchido assim leva o selo "DataJud". Editar o campo tira o selo, e `sources[campo]` passa a ser `informado`.
  - Mostra "N movimentações encontradas. Elas entram na sala quando ela for criada."
  - Sem `datajud`, a etapa mostra só uma dica: "Consulta ao DataJud desativada. Peça a liberação em Configurações."
- **Campos.** Classe, Vara ou órgão julgador, Data de distribuição (`max` = `today` do servidor), Assuntos (chips: Enter adiciona, × remove).
- **Segredo de justiça.** Interruptor com o texto "Com segredo de justiça, só o modelo local recebe o conteúdo da sala."

**Etapa 2 · Partes e cliente**
- **"Quem é o seu cliente?"** Dois cartões de escolha, como rádio acessível:
  - "Autor · polo ativo", com o subtítulo "quem propôs a ação";
  - "Réu · polo passivo", com o subtítulo "quem foi processado".
- **Cliente.** Nome (obrigatório), CPF ou CNPJ (com máscara e validação no cliente e no servidor) e Papel. O papel é uma lista que depende do polo:
  - polo ativo: autor, autora, requerente, exequente, reclamante, impetrante, apelante;
  - polo passivo: réu, ré, requerido, requerida, executado, reclamado, impetrado, apelado;
  - nos dois casos, a lista termina com "outro".
- **Parte contrária.** Nome, CPF ou CNPJ, e Advogado (nome e OAB, texto livre).
- **Mais partes.** "Adicionar parte" acrescenta uma linha com polo próprio. Uma parte do mesmo polo do cliente pode ser marcada como cliente.
- **Título.** Abaixo das partes, a linha "Nome da sala: Nexora Serviços Financeiros × DataCloud Tecnologia" é atualizada enquanto a pessoa digita. O ícone de lápis permite um título próprio; com título próprio, `title_auto` fica falso.

**Etapa 3 · Caso** (opcional)
- **Área** (lista) e **Fase atual** (lista). Cada fase tem uma dica de uma linha, por exemplo "Saneamento: decisão saneadora, especificação de provas".
- **Valor da causa.** Máscara em reais.
- **Objetivo do cliente.**
  - Caixa de texto com contador até 1000 caracteres.
  - Exemplo no placeholder: "Afastar a multa de 20%; aceitar acordo até R$ 200 mil".
  - Abaixo, a caixa "Usar nas análises com IA", marcada por padrão, com o texto "O texto vai para a IA com os nomes de pessoas mascarados."
- **Classificação de risco.** Controle segmentado: provável, possível, remota ou "não avaliado". "Valor provisionado" só aparece quando há risco escolhido, com o texto "Não é enviado à IA."
- **Contratos relacionados.** Seleção múltipla com os dados de `GET /contracts`: ID, fornecedor e status.

**Etapa 4 · Equipe, prazo e peças** (opcional)
- **Equipe.**
  - Lista dos perfis de `roles`, com caixas de marcação. Quem está criando aparece marcado e travado.
  - **Responsável:** um botão de rádio entre os marcados. O padrão é quem está criando.
- **"Há prazo correndo?"** Escolha entre "Sim", "Não" e "Não sei". "Não" grava `no_deadline: true`.
- **Com "Sim":**
  - Campo **Prazo** com sugestões:
    - Contestação: 15 dias úteis (CPC, art. 335);
    - Réplica: 15 dias úteis (arts. 350 e 351);
    - Apelação ou contrarrazões: 15 dias úteis (art. 1.003, § 5º);
    - Embargos de declaração: 5 dias úteis (art. 1.023);
    - Manifestação sem prazo fixado: 5 dias úteis (art. 218, § 3º);
    - Outro.
  - Campos **Data de início da contagem**, com a dica "publicação, intimação ou juntada do mandado", **Quantidade** e **Unidade**.
  - Prévia ao vivo, que chama `GET /api/prazos` (rota já existente), com o tribunal do número: "Vence em 27/01/2026 (terça-feira)". A regra e os feriados ficam num `Disclosure`.
  - Dica fixa: "Prazo em dobro (Fazenda Pública, Ministério Público, Defensoria: CPC, arts. 180, 183 e 186; litisconsortes com advogados de escritórios diferentes, só em autos físicos: art. 229) não é aplicado automaticamente. Ajuste a quantidade."
- **Peças.**
  - Área de arrastar, com várias peças de uma vez: até 10 arquivos de até 15 MiB, nos formatos `.pdf`, `.txt`, `.md` e `.json`.
  - Cada arquivo vira uma linha com nome, tipo, polo, data de protocolo e "remover".
  - O tipo é adivinhado pelo nome do arquivo (inicial, contestação, réplica, decisão, sentença, laudo, ata, apelação, agravo, embargos). Sem palpite, fica "outra".
  - O polo segue o mesmo mapa de `default_side` do backend. Espelhe esse mapa em `catalog.ts`, com comentário apontando a origem.

**Etapa 5 · Revisão**
- Um cartão por etapa, com o resumo do que foi preenchido e um botão "Editar" que volta à etapa.
- Os itens que ficaram em branco aparecem em cinza: "Fase: não informada (você pode completar depois)".

### 4.3 Envio

Execute em ordem e mostre o andamento na própria gaveta, numa lista com estado por linha e `aria-live="polite"`:

1. `POST /processes/rooms` com número, título, partes, ficha, equipe e prazo. Se falhar, mostre o erro e pare. Nada foi criado.
2. Para cada arquivo, em sequência: `POST /processes/{id}/documents` com `piece`, `side` e `filed`. A falha de um arquivo marca só aquela linha, com a mensagem do servidor (por exemplo 409 "Esta peça já está nos autos."), e o envio continua.
3. Se a consulta ao DataJud foi feita na etapa 1: `POST /processes/{id}/datajud`.
4. Para cada peça de polo ou do juízo anexada: `afterAttach`, que é a extração de teses já existente quando a IA está pronta.
5. Ao terminar, mostre "Sala criada" com o total de peças anexadas e as falhas, e o botão "Abrir sala". O botão fecha a gaveta, seleciona a sala e abre o Painel.

Durante o envio, a gaveta não fecha, e "Voltar" fica desativado.

Para não depender de `run`, que mostra a mensagem global a cada chamada, faça o envio com `api` direto e só no fim aumente a revisão. Exponha um `refresh()` vindo de `App.tsx`; se não houver, crie um.

### 4.4 Outros pontos de entrada

- **Cabeçalho da página (D2).** Um único botão primário, "Nova sala", que abre o assistente. "Anexar peça avulsa" fica como botão secundário e mantém o fluxo atual, que acha ou cria a sala pelo número. "Carregar exemplo" sai do cabeçalho: fica no `Onboarding` e num link discreto no rodapé da lista.
- **Depois de anexar uma peça avulsa que criou sala nova** (`matched: false`): selecione a sala e mostre um `Notice` "Sala criada a partir da peça. Complete a ficha para ver prazos, teses e análises no lugar certo." com o botão "Completar ficha".
- **`Onboarding`.**
  - Botão primário: "Criar sala".
  - Botões secundários: "Anexar uma peça" e "Ver exemplo".
  - As frases das quatro capacidades continuam.

## 5. Fase U3: tela da sala

### 5.1 Disposição geral

```
┌ Cabeçalho da sala ─────────────────────────────────────────────────────────────┐
│ selos                                              [Perguntar à sala] [⋯]      │
│ Nexora Serviços Financeiros  ×  DataCloud Tecnologia                           │
│ 1023456-79.2025.8.26.0100 ⧉ · TJSP · 2ª Vara Empresarial · Proc. Comum · R$ … │
│ ┌ Cliente · Polo ativo ───────────┐   ┌ Parte contrária · Polo passivo ──────┐ │
│ └─────────────────────────────────┘   └──────────────────────────────────────┘ │
├ Fase ───────────┬ Próximo prazo ──┬ Último andamento ─┬ Teses ────────────────┤
└─────────────────┴──────────────────┴───────────────────┴───────────────────────┘
┌ Abas: Painel · Andamento · Teses · Análises · Prazos · Fundamentos · Relações ┐ ┌ Autos ┐
│                                                                                │ │       │
└────────────────────────────────────────────────────────────────────────────────┘ └───────┘
```

### 5.2 Cabeçalho (`RoomHeader.tsx`, reescrever) — D3

- **Selos:** segredo de justiça, CNJ válido ou inválido, "Exemplo sintético" e alertas críticos (`Badge`, com o mesmo critério de hoje).
- **Título:** `item.title`, em `font-display`, até 2 linhas. Com cliente definido, o nome do cliente vem primeiro.
- **Linha 2:**
  - número CNJ em fonte monoespaçada, com botão "Copiar número" (`IconButton`, `navigator.clipboard`, aviso "Copiado" por 2 s);
  - tribunal, vara (`profile.court_unit`), classe e valor (`value.text`);
  - sem número: "Sem número CNJ".
- **Partes:**
  - Duas colunas: a do cliente fica à esquerda, com borda na cor da marca e rótulo "Cliente · <polo>". A outra tem o rótulo "Parte contrária · <polo>".
  - Sem cliente definido, as colunas ficam como "Polo ativo" e "Polo passivo", e um `Notice` com os botões "O cliente é o Polo ativo" e "O cliente é o Polo passivo" (reaproveite `ClientNotice` de `arguments.tsx`, movendo-o para um arquivo comum).
  - Em cada parte: nome, papel e documento. CNPJ aparece inteiro. CPF aparece mascarado: `***.456.789-**`.
  - O advogado aparece em texto menor.
  - A origem aparece como selos: "informado" e um `PieceTag` para cada peça.
- **Ações:**
  - "Perguntar à sala" abre o chat numa `Drawer` com `width="max-w-[720px]"` e o `ChatPanel` atual dentro.
  - O menu "⋯" usa `<details>` ou um popover acessível, com: "Editar ficha", "Equipe", "Sincronizar com o DataJud" (só com número e DataJud liberado) e "Remover sala", em vermelho, com confirmação.
  - O seletor "Lado do cliente" e o editor de equipe saem do cabeçalho.
- **"Editar ficha".**
  - É uma `Drawer` com as seções Processo, Partes, Caso e Equipe, os mesmos campos do assistente, sem etapas.
  - Salva com `PATCH /processes/{id}`, `PUT /processes/{id}/parties` e `PUT /processes/{id}/members`, nessa ordem, e mostra o erro no campo.
  - Componentes de campo comuns ao assistente e à ficha ficam em `frontend/src/pages/processes/profileFields.tsx`.

### 5.3 Faixa de situação — D4

Substitua os `kpis` por quatro células clicáveis, usando o mesmo `Stat` ou uma variante `SituationCell` em `ui.tsx` se `Stat` não couber. Os dados vêm só de `item.situation`, sem cálculo no cliente.

| Célula | Valor | Nota | Clique |
|---|---|---|---|
| Fase | `phase` ou "Não informada" | com `phase_hint`: "Sugerido: <fase> · <reason>" e o botão "Usar", que faz `PATCH` de `profile.phase` | abre "Editar ficha" |
| Próximo prazo | `next_task.title` | "vence dd/mm/aaaa · em N dias úteis", "vence hoje" ou "vencido há N dias úteis". Cor vermelha com `overdue`, âmbar com `soon`. Sem prazo: "Nenhum prazo aberto" e o botão "Cadastrar" | aba Prazos |
| Último andamento | `day(last_event.date)` | texto do evento, cortado em 1 linha, com a origem: DataJud ou selo da peça | aba Andamento |
| Teses | "N a favor · N contra" | "N sem resposta", em âmbar quando N > 0. Sem lado do cliente: "Defina o cliente" | aba Teses |

### 5.4 Abas — D5

Use sete abas, nesta ordem: `painel` (Painel), `andamento` (Andamento), `teses` (Teses), `analises` (Análises), `prazos` (Prazos), `fundamentos` (Fundamentos), `relacoes` (Relações).

- O chat sai das abas e vira a gaveta do cabeçalho.
- A cronologia vira a aba Andamento.
- Os contadores das abas são:
  - Andamento: número de peças;
  - Teses: teses sem resposta, ou o total quando não há sem resposta;
  - Prazos: abertos;
  - Fundamentos: citações com problema, ou o total.
- Guarde a aba aberta por sala na memória do componente. Ao trocar de sala, volte para o Painel.

### 5.5 Painel (`OverviewPanel`, reescrever) — D7

Grade de 2 colunas em `lg`: principal `minmax(0,2fr)` e lateral `minmax(0,1fr)`.

**Coluna principal:**
1. **"Complete a sala"**, só quando `readiness.done < readiness.total`.
   - Barra de progresso, com `role="progressbar"` e `aria-valuenow`.
   - Lista dos itens pendentes, cada um com o botão da ação:
     - `number`, `client`, `adverse`, `phase`, `objective` e `owner`: "Editar ficha", rolando até o campo;
     - `pieces`: "Anexar peça";
     - `reviewed`: "Conferir peças", que abre a primeira peça não conferida;
     - `deadline`: "Cadastrar prazo" ou "Não há prazo", que faz `PATCH` de `no_deadline`.
   - O botão "Ocultar" grava `lexgraph:checklist-oculto:<id da sala>` em `localStorage`. Esse dado não é sensível.
2. **"Exige atenção":** uma lista única, nesta ordem:
   1. prazo vencido;
   2. alerta de nível alto;
   3. prazo em até 5 dias úteis;
   4. propostas a confirmar ("N tarefas propostas", "N teses propostas pela IA"), com botão para a aba certa;
   5. alerta de nível médio.
   - Mostre 4 itens e depois "Mostrar mais N". Sem nada: `Notice` verde "Nada exige atenção agora."
3. **"Teses sem resposta"**, só com lado do cliente: até 3 teses da coluna `sem_resposta` do quadro. Cada uma tem `PieceTag` e o botão "Preparar resposta", que abre Análises no modo `responder`.
4. **"Pedidos"**, em dois grupos, "Pedidos do cliente" e "Pedidos da parte contrária", pelo polo da peça de origem. Pedido de peça sem polo fica em "Outros".

**Coluna lateral:**
1. **"Ficha do caso"**, uma lista de definições (`<dl>`):
   - Área, Fase, Valor da causa (com origem), Risco (com provisão) e Responsável;
   - Contratos, com link para a revisão;
   - Objetivo, com o selo "usado pela IA" ou "não enviado à IA".
   - Campo vazio mostra "Não informado" em cinza. O botão "Editar ficha" fica no fim.
2. **"Análises com IA"**: botões "Resumo", "Pontos críticos" e "Próximos passos", e o link "Todas as análises".
3. **"Notas da equipe"**: o `NotesPanel` atual.

**O que sai do Painel:**
- O aviso "Acervo normativo não importado" vai para o topo de Fundamentos.
- "Prazos mencionados" vai para Prazos (5.7).

### 5.6 Andamento (nova aba, substitui Cronologia)

- **Linha do tempo vertical,** com cabeçalhos de mês e ano e o marcador "Hoje" na posição de `item.today`. Ela mistura três tipos de evento:
  1. **Peça.** Marcador maior: tipo, polo e data de protocolo. O resumo por IA, quando há, aparece em 2 linhas com "ler mais". Ações: abrir a peça e conferir.
  2. **Movimentação do DataJud.** Marcador médio, com o selo "DataJud".
  3. **Data citada numa peça.** Marcador pequeno, em cinza, com `PieceTag`.
- **Futuro.** Tarefas abertas com vencimento entram depois do "Hoje", com o selo "Prazo" e a cor de `overdue` ou `soon`.
- **Filtro** (`Segmented`): Tudo, Peças, Movimentações, Datas citadas.
- **Ordem.** Do mais recente para o mais antigo. Coloque um botão para inverter.
- **Fonte dos dados.** Use `item.timeline`, `case_documents` e as tarefas já carregadas. Não crie rota nova.

### 5.7 Prazos

Mantenha `TasksPanel` e acrescente a seção "Mencionados nas peças (não calculados)" com `item.deadlines`. Cada item tem o botão "Criar tarefa", que abre `TaskForm` com quantidade, unidade e título preenchidos.

### 5.8 Autos (`CaseFiles.tsx`, reescrever) — D6, D9

- **Linha compacta por peça:**
  - número de ordem, tipo e `day(filed)` ou "sem data";
  - selo do polo e ícones de estado: alertas (com número), resumo pronto e teses extraídas;
  - o selo "Confira" quando `reviewed` é falso.
- **Peça nova.** A linha inteira é um botão que abre a gaveta "Peça". Ela fica em destaque por 6 s depois de anexada.
- **Aviso no topo da coluna.** Quando há peças não conferidas: "N peças com tipo, polo ou data detectados automaticamente." com o botão "Conferir", que abre a primeira.
- **Gaveta "Peça"** (`Drawer` com 560 px), com:
  - título da peça e o link para abrir o texto (`docLink`);
  - Tipo, Polo e Protocolo, com o `max` do protocolo igual a `item.today`;
  - o botão "Confirmar", que faz `PATCH` com os valores, marca `reviewed` e passa para a próxima não conferida, se houver;
  - "Resumir com IA" ou "Gerar resumo de novo", com o resumo aberto;
  - "Extrair teses", só em peças de polo ou do juízo, com o andamento;
  - "Remover peça", em vermelho, com confirmação.
- **"Anexar peça"** aceita vários arquivos e envia em sequência, como em 4.3, passo 2.
- **Telas menores que `xl`.** A coluna Autos vira um `Disclosure` "Autos · N peças" acima das abas, fechado por padrão, ou aberto quando há peça não conferida.

## 6. Fase U4: lista de salas — D8

- **Linha da sala:**
  1. Título, com o cliente em negrito, até 2 linhas.
  2. Número CNJ (monoespaçado e pequeno) e tribunal.
  3. Selos:
     - prazo: vermelho "Prazo vencido" com `overdue > 0`, âmbar "Vence dd/mm" com `due_soon`, neutro "Próx. prazo dd/mm" com outro `next_due`;
     - fase;
     - cadeado com segredo;
     - alertas altos.
  4. "N peças", em texto pequeno.
- **Filtros** (`Segmented`), só com mais de 3 salas: "Todas", "Prazo em 5 dias úteis" (`due_soon`) e "Vencidas" (`overdue > 0`), cada um com o contador.
- **Busca:** número, título, partes, classe, tribunal e vara.
- **Agrupamento.** Saem os grupos "Com/Sem número CNJ". A ordem é a do servidor (3.3).
- **Lista vazia depois do filtro:** "Nenhuma sala neste filtro." com o botão "Limpar filtro".

## 7. Fase U5: estados, acessibilidade e acabamento

- **Estados vazios.** Toda aba sem dados mostra uma frase e o botão da ação que resolve:
  - Teses sem peça de polo: "Anexe a inicial ou a contestação para extrair as teses.";
  - Análises sem peças: botão "Anexar peça";
  - Andamento vazio: "Anexe peças ou sincronize com o DataJud."
- **Carregamento.** `Skeleton` com a forma final: faixa de situação com 4 blocos, painel com 2 colunas.
- **Teclado.**
  - Todas as gavetas fecham com Esc e devolvem o foco ao botão que as abriu.
  - O indicador de etapas permite voltar a uma etapa já completa, mas não pular para uma etapa futura.
- **Cor.** Cor nunca é o único sinal: prazo vencido, conferência pendente e risco sempre têm texto.
- **Formatos (pt-BR).**
  - Datas: `dd/mm/aaaa`, com `day()`.
  - Valores: `Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'})`, com centavos.
  - Dias úteis: "1 dia útil" e "N dias úteis", com `plural`.
- **Movimento.** Animações de `motion` com duração até 250 ms. Com `prefers-reduced-motion`, sem deslocamento: use `useReducedMotion` de `motion/react`.
- **Data de referência (D9).** Toda data limite (`max`) e todo cálculo de "hoje" na tela usam `item.today`, nunca `new Date()`.

## 8. Testes e verificação do frontend

Não há testes de frontend no projeto. Não adicione framework de teste. A verificação é:

1. `npm run build --prefix frontend` sem erro.
2. `npx tsc --noEmit -p tsconfig.json --noUnusedLocals --noUnusedParameters` em `frontend/` sem erro.
3. **Roteiro no navegador**, com o servidor de `scripts/start.ps1`, perfil Mariana:
   1. Sem salas, a tela inicial mostra "Criar sala".
   2. Crie uma sala pelo assistente com o número `1023456-79.2025.8.26.0100`:
      - digite o número com um dígito errado e confira a mensagem;
      - corrija o dígito;
      - escolha o polo ativo e preencha Nexora e DataCloud;
      - preencha fase, objetivo e risco;
      - cadastre um prazo de 15 dias úteis e confira a prévia do vencimento;
      - anexe os quatro arquivos `data/fixtures/processo-exemplo*.md`;
      - crie a sala.
   3. Na sala, confira:
      - o título com o cliente primeiro;
      - a faixa de situação com fase, próximo prazo, último andamento e teses;
      - o checklist;
      - "Exige atenção";
      - a ficha.
   4. Abra o mesmo número de novo em "Nova sala" e confira o aviso "Este processo já tem sala".
   5. Troque para um perfil fora da equipe e confira que a etapa 1 bloqueia sem mostrar o ID.
   6. Abra "Perguntar à sala" a partir da aba Prazos e confira que a aba continua a mesma ao fechar.
   7. Reduza a janela para menos de 1280 px e confira que Autos vira um bloco recolhível acima das abas.
   8. Confira a peça não conferida pela gaveta "Peça" e veja o selo "Confira" sumir.
4. Se o agente não tiver ferramenta de navegador, **diga isso no relatório final** e liste os passos do roteiro que ficaram sem verificar. Não declare a interface testada.

## 9. Pronto quando

- Todos os testes de 3.6 passam, e a suíte inteira passa **depois da última alteração**. Rode de novo ao fim, não só o arquivo alterado.
- `ruff check backend`, build e `tsc` com as opções da seção 0 sem erro.
- `NewRoomForm` foi removido. `ClientNotice` está num arquivo comum. Não há código morto das abas antigas (chat como aba, Cronologia).
- O README, na seção de processos, descreve a ficha, o assistente e os limites:
  - consulta ao DataJud só com chave e aprovação;
  - prazo em dobro não aplicado sozinho;
  - CPF e advogado nunca vão para a IA.
- O relatório final lista:
  - o que foi feito por fase;
  - os comandos rodados e as saídas;
  - o que ficou sem verificar;
  - cada desvio desta especificação, com o motivo.
