# Especificação: esqueleto de minuta e banco de teses

Rodada do planejador de 2026-12-05. Cobre as lacunas L11 (não há minuta) e L12 (não há banco de teses) de `escritorio-visao.md`, onda 3, itens 3 e 4. A onda 3 já entregou os itens 1 e 2: o quadro de teses (T039, T041), o roteiro da audiência (T033, T035) e o relatório da sala (T042, T043), todos em DOCX.

## 1. Regras que valem para as duas partes

- Nenhuma fase desta especificação usa IA nem rede. A redação da minuta com IA fica para depois (seção 4) e segue a governança do README: provedor aprovado em `LEXGRAPH_APPROVED_PROVIDERS` e `mask_names(record)` nos nomes.
- Os testes usam dados sintéticos e `TestClient`, como em `backend/tests/test_hearing*.py`. Nada de peça real.
- O DOCX sai de `backend/app/exports.py`, com os auxiliares que já existem (`_parties`, `_sources`, `_br`). Cada DOCX tem teste que abre o arquivo com `python-docx` e confere os títulos e as fontes.
- Sala sigilosa é a sala em que a IA hoje roda só com `only={"local"}`. Use o mesmo critério.

## 2. Esqueleto de minuta (L11)

### 2.1 O que é

Um DOCX de trabalho com a estrutura da peça e as teses confirmadas da sala no lugar certo, cada uma com a peça de origem e as normas citadas. Entre os itens há marcadores `[Redigir: ...]` para o advogado escrever. O sistema não redige argumento.

### 2.2 Tipos e lado do cliente

| `tipo` | Lado do cliente exigido | Seções, nesta ordem |
|---|---|---|
| `contestação` | Polo passivo | Preliminares; Dos fatos; Impugnação dos fatos da parte autora; Do direito; Dos pedidos |
| `réplica` | Polo ativo | Das preliminares arguidas; Da impugnação aos fatos da contestação; Do direito; Dos pedidos |
| `memorial` | qualquer um | Síntese do processo; Dos fatos provados; Do direito; Das teses da parte contrária |

Todos os tipos terminam com a seção **Notas internas (apagar antes de protocolar)**.

- Sem lado do cliente: 409, com a mensagem `NOTICE` de `arguments.py`.
- Tipo fora da tabela: 422.
- Tipo incompatível com o lado (por exemplo, `contestação` com cliente no Polo ativo): 409, com a mensagem "Este tipo de peça é do outro polo."

### 2.3 Que tese vai para onde

Usa só teses confirmadas, com `status` calculado por `arguments.board` (ou `annotate`). Propostas ficam de fora.

- **Do cliente**, sem as de status `rejeitada` e `prejudicada`:
  - `preliminar` vai para Preliminares (contestação) ou Do direito (réplica e memorial);
  - `fato` vai para Dos fatos (contestação) ou Dos fatos provados (memorial, só as que têm `evidence`);
  - `direito` vai para Do direito.
- **Da parte contrária**, sem as de status `rejeitada` e `prejudicada`, cada item com o prefixo "Responder: ":
  - `fato` vai para Impugnação dos fatos da parte autora (contestação) ou Da impugnação aos fatos da contestação (réplica);
  - `preliminar` vai para Das preliminares arguidas (réplica);
  - no memorial, todas vão para Das teses da parte contrária;
  - nos outros casos, vão para Do direito.
  - Quando uma tese confirmada do cliente já rebate a tese (`rebuts`), o item mostra "Já respondida em: <texto da tese do cliente>".
- **Notas internas**: cada tese das colunas `contra` e `sem_resposta` do quadro, com os motivos de `classify`. Também entram as teses do cliente rejeitadas ou prejudicadas.
- **Dos pedidos** e **Síntese do processo**: só o marcador `[Redigir: ...]`. A síntese traz antes a ficha (partes por `_parties`, CNJ e tribunal).

Cada item de tese tem três partes:
1. o texto da tese;
2. a linha "Fontes:", com o título da peça de origem e as normas citadas e sua situação (`law`), como no quadro em DOCX;
3. o marcador `[Redigir: desenvolver esta tese]`, ou `[Redigir: resposta]` nas teses da parte contrária.

Seção sem tese: "Nenhuma tese nesta seção." O rodapé diz: "Esqueleto gerado sem IA a partir do quadro de teses em <data>. Confira antes de usar."

### 2.4 API

`GET /api/processes/{id}/minuta.docx?tipo=<tipo>`, perto de `/board.docx` e `/relatorio.docx`, com as mesmas regras de acesso (404 para sala sem acesso). O arquivo se chama `minuta-<tipo sem acento>-<id>.docx`.

### 2.5 Fases e aceite

- **Fase 1, backend.** Uma função pura que monta as seções a partir do quadro, sem Store e sem rede, e `exports.draft_skeleton` para o DOCX, com a rota e os testes.
  - Os testes cobrem os títulos de cada tipo e uma tese de fato da parte contrária em Impugnação, com "Responder:".
  - Também cobrem "Já respondida em:", a tese rejeitada do cliente fora do corpo e presente em Notas internas, e a tese proposta ausente.
  - E os erros: 409 sem lado, 409 com tipo incompatível, 422 com tipo inválido e 404 de outra sala.
- **Fase 2, tela.** Na visão Quadro da aba Teses (`frontend/src/pages/processes/arguments.tsx`), ao lado de "Baixar quadro (DOCX)", fica o botão "Baixar minuta (DOCX)" com um seletor de tipo. O seletor só oferece os tipos compatíveis com o lado do cliente. Sem lado do cliente, o botão fica desabilitado, com o aviso `NOTICE`. O download usa `download()`, como `BoardButton`.
- **Fase 3, fora da fila.** Redação com IA por seção, com provedor aprovado e mascaramento. Exige especificação própria.

## 3. Banco de teses (L12)

### 3.1 O que é

O advogado busca, nas outras salas que pode ver, uma tese confirmada e a traz para a sala atual como **proposta**, com a origem registrada. A proposta segue o fluxo que já existe: ele a confirma ou descarta no quadro.

### 3.2 API

- `GET /api/teses?q=<texto>&tipo=<fato|direito|preliminar>` lista as teses confirmadas das salas que o ator pode ver (`processes.can_see`).
  - Ficam de fora as salas sigilosas e a sala do parâmetro `excluir=<id>`.
  - Cada item tem `{id, processo, titulo_sala, lado, tipo, texto, status}`, ordenados por data de atualização, mais recentes primeiro, no máximo 50.
  - `q` filtra por substring sem diferenciar maiúsculas e acentos.
- `POST /api/processes/{id}/arguments/import` com `{"origem": "<id da tese>"}` cria na sala `id` (com permissão de escrita) uma tese nova:
  - `confirmed=False`, `origin="banco"` e `source={"process": <sala de origem>, "argument": <id>}`;
  - copia `text`, `kind`, `premises` e `citations`;
  - o lado (`side`) é o lado do cliente da sala de destino;
  - não copia `document`, `section`, `evidence`, `rebuts`, `ruled`, `override` nem `ruling_proposal`, que ficam vazios;
  - grava auditoria "Tese importada do banco".
- Erros do import:
  - 404 quando a tese não existe ou é de sala que o ator não pode ver;
  - 409 quando a tese de origem é de sala sigilosa ("Tese de sala sigilosa não pode ser copiada.");
  - 409 quando o destino não tem lado do cliente (`NOTICE`);
  - 422 quando a origem já é da própria sala.
  - Importar de novo a mesma tese para a mesma sala não duplica: devolve a proposta que já existe.
- Tese sem `document` precisa funcionar em `annotate`, `board`, no quadro em DOCX e em `sync_graph`, que não cria `ARGUMENT_IN_DOCUMENT` para ela. Confira e cubra com teste.

### 3.3 Fases e aceite

- **Fase 1, backend.** As duas rotas e os testes:
  - a busca não mostra sala sigilosa nem sala sem acesso;
  - o filtro `q` ignora acentos;
  - o import cria uma proposta com `source` e lado do cliente;
  - os erros 404, 409 e 422;
  - não há duplicata;
  - a tese importada aparece em `board()["proposals"]`.
- **Fase 2, tela.** Na aba Teses, o botão "Buscar no banco de teses" abre um painel com busca, filtro de tipo e a lista. Cada item mostra a sala de origem e tem o botão "Trazer como proposta". Depois do import, o quadro recarrega e a tese aparece entre as propostas. Use um componente novo, `frontend/src/pages/processes/ThesisBank.tsx`.

## 4. Tarefas de executor que decorrem

1. **Minuta, backend (T049).** Fase 1 da seção 2.
2. **Minuta, tela (T051).** Fase 2 da seção 2. Depende da T049.
3. **Banco de teses, backend (T052).** Fase 1 da seção 3. Não rode junto com a T049, porque as duas mexem em `main.py`.
4. **Banco de teses, tela.** Ainda fora da fila. Entra depois da T052.
