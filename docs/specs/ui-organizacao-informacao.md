# Diagnóstico: organização da informação na interface

Tarefa T005, rodada de 2026-12-05. Telas revisadas: Início (Visão geral), Processos, Revisão, Consultas e Documentos.

Este documento não repete `sala-pre-cadastro-e-ux.md`: o diagnóstico da sala (seção 1 de lá), a ficha, o assistente, as 7 abas, os Autos e a lista de salas já estão especificados e, em grande parte, no código (T006 a T011). Também não repete as lacunas estruturais de `escritorio-visao.md` (L1 a L14). Aqui ficam só os problemas de hierarquia, repetição e dispersão que sobram nas telas.

## 1. Problemas que atravessam as telas

- **O rótulo acima do título (eyebrow) não segue o menu.** `pageEyebrow` existe em `lib/catalog.ts`, mas nenhuma tela o usa. Cada `PageHeader` escreve o seu: o Início diz "Painel", Processos diz "Acervo e análise", Documentos e Grafo dizem "Acervo e regras". O menu diz "Escritório" e "Acervo". O advogado vê dois nomes para o mesmo lugar.
- **A demo de contratos ainda ocupa o lugar mais nobre.** O menu já põe o Escritório primeiro (T017), mas o Início abre com o contrato DataCloud em destaque, e as perguntas sugeridas de Consultas também são da DataCloud.
- **Há dois lugares para perguntar e nenhum diz o seu alcance.** Consultas pergunta ao acervo inteiro; o chat da sala, na gaveta do cabeçalho, pergunta sobre um processo. Nenhuma das duas telas aponta para a outra (lacuna L9).
- **O destino de um clique nem sempre é o certo.** A Agenda abre a sala no Painel, e não em Prazos (resultado da T016). O simulador de audiência só é alcançado por Teses, depois pelo seletor "Simulador"; o Painel não o mostra.

## 2. Diagnóstico por tela

### 2.1 Início (`pages/Overview.tsx`, `Overview`)

- O título é "Revisão de contratos" e o eyebrow é "Painel". O primeiro bloco, que ocupa a largura toda, é o contrato DataCloud.
- "Processos com alerta" soma alertas altos e médios num só selo e não mostra prazo. Prazo é a informação mais urgente do escritório e não aparece no Início, embora `GET /api/agenda` já exista.
- "Contratos em revisão" tem o mesmo peso visual de "Processos com alerta".
- Os "Atalhos" repetem o menu (Consultas, Impacto, Processos). Um deles leva à demo de governança.

Hierarquia proposta: (1) prazos vencidos, de hoje e dos próximos 5 dias úteis; (2) salas com alerta alto; (3) peças não conferidas (precisa de campo no backend, ver seção 4); (4) a demo de contratos, como card compacto no fim. Os atalhos saem.

### 2.2 Processos (`pages/processes/`, só o que a sala-pre-cadastro não cobre)

- O cabeçalho da página tem eyebrow "Acervo e análise" e uma descrição de três frases sobre o que é uma sala. A lista e a sala logo abaixo já mostram isso.
- A aba aberta é estado local de `ProcessDetail`. Por isso, ninguém de fora (Agenda, Início) consegue abrir a sala direto em Prazos ou em Teses.
- O preparo da audiência está em dois lugares: o modo "Audiência" em Análises (texto gerado) e o Simulador em Teses (dossiê e pontos fracos). O Painel oferece "Resumo", "Pontos críticos", "Próximos passos" e "Preparar resposta", mas não oferece o simulador, que é a função que o advogado usa antes da audiência.

### 2.3 Revisão (`pages/Review.tsx`)

- É a demo de contratos e está fora do menu (o item ativo vira "Contratos").
- A barra de ações mistura, num só card, ações de análise ("Analisar contrato", "Receber versão revisada") e documentos gerados ("Parecer", "Redline", "Abrir contrato original").
- A troca de perfil ("Usar perfil de Mariana Costa…") aparece em dois lugares da tela.
- "Alertas jurídicos" fica separado do "Resultado da revisão"; o contexto e o histórico ficam em blocos recolhidos no fim.

Sem tarefa nesta rodada: a tela não serve ao advogado de contencioso, e a prioridade 1 é o escritório. Os pontos ficam registrados para quando a demo de contratos voltar à fila.

### 2.4 Consultas (`pages/Context.tsx`, `ContextPanel`)

- É a única tela principal sem `PageHeader`: tem um `h1` "Consultas" e, logo abaixo, um `h2` "Pergunte ao acervo jurídico". São dois títulos para a mesma coisa, e não há eyebrow.
- O texto de apoio fala em "contratos, políticas e decisões", e as perguntas sugeridas são da DataCloud. Nada diz que, para perguntar sobre um processo, o lugar é o chat da sala.
- A linha acima da resposta mostra `provedor · contrato`. O id do contrato não diz nada a quem perguntou sobre outro assunto.

### 2.5 Documentos (`pages/Documents.tsx`, `Knowledge`)

- As peças das salas aparecem misturadas aos documentos de contratos e políticas, só com o tipo "Processo judicial" para diferenciar. Não há ligação da peça para a sala dela.
- O filtro "Estado" lista 11 estados de origens diferentes (contrato, política e peça) numa só lista.
- O eyebrow "Acervo e regras" não é o nome da seção do menu ("Acervo").

## 3. Tarefas de executor

Cinco tarefas, uma tela ou um componente por tarefa, na ordem de prioridade do produto. Estão na fila como T020 a T024.

| Id | Tela | Entrega | Prioridade |
|---|---|---|---|
| T020 | Início | Início do escritório: prazos e salas com alerta alto primeiro, demo de contratos no fim | 1 |
| T021 | Processos | Abrir a sala numa aba escolhida; a Agenda abre em Prazos | 2 |
| T022 | Sala, Painel | Atalho "Preparar audiência" no Painel, que abre Teses no Simulador | 2 |
| T023 | Consultas | Cabeçalho padrão e aviso de alcance, com caminho para o chat da sala | 3 |
| T024 | Documentos | Peça de processo com ligação para a sala; eyebrow "Acervo" | 3 |

T021 e T022 mexem no estado da aba em `processes/index.tsx`. Rodam nessa ordem: T022 reaproveita o que T021 criar, se servir.

## 4. Fica para depois (sem tarefa nesta rodada)

1. **Peças não conferidas no Início.** Primeiro, `processes.summary` passa a devolver `unreviewed` (número de peças sem `reviewed`), com teste em `backend/tests`. Depois, um card no Início. Vem depois da T020.
2. **Eyebrow único.** Derivar `pageEyebrow` de `navSections` e usá-lo nos `PageHeader` que sobrarem (Grafo, Governança, Operações, Contratos e Revisão). As telas do escritório já são corrigidas nas T020, T021, T023 e T024.
3. **Revisão.** Separar ações de análise e documentos gerados, e mostrar a troca de perfil num lugar só (seção 2.3).
4. **Audiência em dois lugares.** Depois da fase 3 do simulador, decidir se o modo "Audiência" de Análises continua ou passa a apontar para o Simulador.

Decisões de 2026-12-05:
- Item 1: vira as T030 e T031. A lista de salas traz as pendências resumidas, e o Início mostra um card "Pendências". Peças não conferidas entram como um dos códigos (`peca_nao_conferida`), sem campo `unreviewed` à parte.
- Item 4: o modo "Audiência" de Análises continua, porque é texto rápido com fontes e o backend o usa em `hearing.law_sources`. Quando ele estiver selecionado, a aba Análises mostra uma linha que aponta para o Simulador, aberto pelo mesmo caminho do botão "Preparar audiência" (T022). Isso vira a T034.

## 5. Critérios de aceite deste diagnóstico

- Cada tela da T005 tem diagnóstico na seção 2.
- As tarefas da seção 3 estão na fila, cada uma com critério verificável por `grep` ou build.
- Nenhum arquivo de `frontend/src` foi alterado nesta rodada.
