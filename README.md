# LexGraph

Workbench local de inteligência contextual jurídica para o **BLIS II — Building the Brazilian Ontology for Law**. O cenário usa a Nexora Serviços Financeiros S.A. e a data de referência de **5 de dezembro de 2026**, definida pelos scripts pela variável `LEXGRAPH_DATE`.

## Executar

Pré-requisitos: Python 3.11+ e Node.js 22.12+ com npm. A instalação inicial baixa as dependências. A interface, a API, o Swagger e os dados da demonstração funcionam offline depois da instalação.

### Windows PowerShell

Na raiz do projeto:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1
```

### Linux e macOS

```sh
sh scripts/start.sh
```

| Serviço | Endereço |
| --- | --- |
| Aplicação | [http://127.0.0.1:5173](http://127.0.0.1:5173) |
| Swagger | [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) |
| Saúde da API | [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health) |

O script inicia os dois servidores. O SQLite é criado e populado automaticamente no primeiro acesso ao backend. Um banco criado antes desta versão não recebe as regras novas (teto e alçada da multa): abra **Configurações → Reiniciar demonstração** uma vez, ou apague `data/lexgraph.sqlite` com a API parada. Use **Configurações → Reiniciar demonstração** para restaurar os dados iniciais após confirmar a operação. O banco padrão é `data/lexgraph.sqlite`. A variável de ambiente `LEXGRAPH_DB` pode apontar para outro arquivo.

O acesso é por perfil simulado: escolha o perfil no menu lateral. Cada perfil recebe uma sessão de 8 horas, e a API usa o perfil do token, não o que a tela informa no corpo da requisição.

**Para as respostas de IA, crie o arquivo `.env` na raiz com `LEXGRAPH_APPROVED_PROVIDERS=neuralake`.** Sem essa aprovação, nenhum dado sai da máquina e as consultas que dependem de IA respondem `503` com o motivo. Veja [Configuração e governança](#configuração-e-governança).

Também é possível iniciar os serviços em terminais separados após a instalação:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

```powershell
npm run dev --prefix frontend
```

No Linux ou macOS, substitua o executável Python por `.venv/bin/python`.

### Acervo normativo (opcional)

O grafo pode incluir a legislação brasileira do repositório [ctresb/leis](https://github.com/ctresb/leis): Constituição, normas federais, estaduais, municipais, atos de reguladores, jurisprudência e tratados, cerca de 1,2 milhão de arquivos Markdown. Depois de rodar `start` uma vez, execute na raiz:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\importar-leis.ps1
```

```sh
sh scripts/importar-leis.sh
```

O script faz um clone parcial em `data/leis/` (só os `.md` das normas, sem histórico nem arquivos de origem) e gera `data/leis.duckdb`. O download tem alguns GB, e a gravação de 1,2 milhão de arquivos pode levar dezenas de minutos no Windows. Para reconstruir só o banco a partir de um clone existente, use `-SemClone` (PowerShell), `--sem-clone` (sh) ou `python -m backend.app.corpus_build`. Pare o backend antes de reconstruir: o arquivo fica aberto para leitura enquanto a API roda. A primeira importação baixa a extensão de busca `fts` do DuckDB; sem ela, a API usa busca por substring.

Sem o acervo, a demonstração funciona como antes. `LEXGRAPH_CORPUS` aponta para outro banco (vazio desativa o acervo) e `LEXGRAPH_LEIS` para outro clone.

## Roteiro da demonstração

1. Na página inicial, escolha **Abrir revisão** no caso DataCloud (CTR-2026-042) ou clique em **Ver roteiro** para acompanhar as etapas. Como Mariana Costa, use **Analisar contrato**. A v1 gera três violações, três pendências e três conformidades. Abra a verificação de multa para comparar a cláusula, a seção 4.2 da política v4, a política v3 e a autorização de 2024.
2. Em **Consultas**, use a pergunta sugerida sobre a multa da DataCloud e abra as fontes citadas. Em **Como as fontes foram encontradas**, confira o caminho no grafo e os trechos enviados ao NeuraLake.
3. Na verificação de multa, use o perfil de **Ricardo Almeida** para registrar uma exceção exclusiva de até **12%**. A cláusula de 20% continua em violação.
4. Como **Mariana Costa**, clique em **Receber versão revisada**. Compare as mudanças na multa, no anexo e no prazo de incidentes. Nas pendências, use **André Lima** para Financeiro, **Beatriz Santos** para Privacidade e **Camila Rocha** para Segurança. Após as aprovações, a revisão fica apta para encaminhamento à formalização.
5. Em **Decisões e exceções**, confira o escopo da autorização da DataCloud e a versão vinculada a cada aprovação.
6. Em **Análise de impacto**, clique em **Simular impacto**. CloudBridge, SecureNet, NovaStack e DataCloud aparecem com impactos potenciais. A InfraTech funciona como controle negativo e o contrato encerrado de 2024 fica fora da análise. Publique a v5 como Ricardo Almeida. O limite passa a 8%, os contratos em revisão são reavaliados e as tarefas de revisão humana ficam registradas.

7. Em **Processos judiciais**, clique em **Carregar exemplo**. A sala Nexora × DataCloud abre com quatro peças sintéticas (inicial, contestação, réplica e decisão saneadora), com polo e data de protocolo em cada uma. A contestação tem número CNJ válido do TJSP e cita a lei revogada do Código Civil de 1916, o CPC/73, o art. 72 da LGPD (que não existe) e a Súmula 999 do STJ (que não está no acervo). Com o acervo importado, cada uma dessas citações vira um alerta, com o dispositivo vigente correspondente quando ele é conhecido. Volte à revisão do CTR-2026-042: o card **Alertas jurídicos** mostra o litígio com a DataCloud, e a verificação de multa mostra os arts. 412 e 413 do Código Civil e o alerta de que o processo discute esse mesmo fundamento.

Abra **Acervo e regras → Grafo de conhecimento** para explorar vínculos e usar **Ver ontologia**. Com o acervo normativo importado, o nó da LGPD leva ao texto integral da Lei nº 13.709/2018 e às normas que ela cita, que a alteram ou que ela revoga. A busca do grafo encontra qualquer norma pelo número (`13.709`, `lei 8078`) ou pelo tema (`proteção de dados`). Em **Mais ferramentas → Avaliação do sistema**, execute o experimento com as dez perguntas e compare os documentos esperados com os recuperados por cada modo.

## Configuração e governança

### Variáveis de ambiente

Leia o ambiente do processo ou o `.env` da raiz (modelo em `.env.example`).

| Variável | Efeito | Padrão |
| --- | --- | --- |
| `LEXGRAPH_DATE` | Data de referência do cenário | data do sistema (os scripts usam 2026-12-05) |
| `LEXGRAPH_APPROVED_PROVIDERS` | Provedores que podem receber dados: `neuralake`, `local`, `typesafe`, `datajud`, `brasilapi`, `webhook` | vazio: nenhum |
| `NEURALAKE_API_KEY` | Chave do NeuraLake | — |
| `LEXGRAPH_LLM_ORDER` | Ordem de tentativa dos modelos de IA | `neuralake` |
| `LEXGRAPH_LOCAL_LLM_URL`, `LEXGRAPH_LOCAL_LLM_KEY`, `LEXGRAPH_LOCAL_LLM_MODEL` | Modelo local com API de chat compatível com a da OpenAI (URL completa do endpoint) | — |
| `LEXGRAPH_AUTH_SECRET` | Segredo dos tokens de sessão | aleatório a cada início: os tokens expiram ao reiniciar |
| `LEXGRAPH_DEMO_LOGIN` | Login por perfil simulado (`0` desliga) | `1` |
| `LEXGRAPH_JEV`, `TYPESAFE_API_KEY` | Verificação de premissas pelo Jev | desligado |
| `DATAJUD_API_KEY` | Chave pública do DataJud | — |
| `LEXGRAPH_WEBHOOK_URL` | Destino das notificações | — |
| `LEXGRAPH_DB`, `LEXGRAPH_CORPUS`, `LEXGRAPH_LEIS` | Banco SQLite, acervo DuckDB e clone das leis | `data/…` |

**Para a demonstração com IA, adicione ao `.env` a linha `LEXGRAPH_APPROVED_PROVIDERS=neuralake`.** A aprovação é explícita de propósito: enquanto ela não existe, nenhum dado do cenário sai da máquina.

### Sessão e perfis

`POST /api/auth/login` com `{"profile": "mariana"}` devolve um token assinado (HMAC-SHA256, 8 horas). Enviado no cabeçalho `Authorization: Bearer`, o token define o ator de cada operação. Os perfis de demonstração são Mariana Costa (jurídico), Ricardo Almeida (diretoria jurídica), Beatriz Santos (privacidade), Camila Rocha (segurança), André Lima (financeiro) e Felipe Martins (compras). A matriz de permissões está em `backend/app/permissions.py`, e `data/permissions.json`, se existir, substitui o conjunto de cada perfil. Quando a sessão expira, a interface entra de novo com o mesmo perfil e tenta a requisição uma vez. Toda rota `/api` exige o token, exceto `/api/health`, `/api/auth/login` e `/api/auth/profiles`. No Swagger (`/docs`), obtenha o token com `POST /api/auth/login` e envie o cabeçalho `Authorization: Bearer <token>` nas chamadas de teste.

### Governança de dados

- **Aprovação.** Um provedor só recebe dados se estiver em `LEXGRAPH_APPROVED_PROVIDERS`. A mesma regra vale para NeuraLake, modelo local, Jev, DataJud, BrasilAPI e webhook.
- **Mascaramento.** Antes do envio, CPF, e-mail, telefone e nomes de pessoas físicas das partes saem como rótulos. Empresas não são mascaradas.
- **Registro.** Cada tentativa de envio fica em `GET /api/governance/transmissions`: provedor, finalidade, fontes, bytes, hash SHA-256, quantidade de dados mascarados e status. Cada chamada de modelo fica em `GET /api/governance/llm-calls`, com modelo, versão do prompt, tokens e latência. `GET /api/governance/providers` mostra quais provedores estão aprovados.
- **Ordem e falha.** Com `LEXGRAPH_LLM_ORDER=local,neuralake`, o modelo local é tentado primeiro. Uma falha passa ao provedor seguinte, e a resposta traz as tentativas em `telemetry.attempts`.

### Tarefas longas

A análise de consistência roda como tarefa, e a API responde `202` com o identificador. Os jobs rodam em threads do processo da API. Um job idêntico (mesma peça e mesma versão do prompt) devolve o resultado gravado, sem nova chamada ao modelo. Uma falha fica registrada no job, com o motivo. A leitura de PDF roda em processo filho, com tempo limite de 30 segundos e no máximo 500 páginas, para que um arquivo travado não prenda a API.

### Infraestrutura

- `.github/workflows/ci.yml`: `ruff check backend`, `pytest backend/tests`, `npm run build` (verificação de tipos e build) e a construção da imagem Docker, com teste de saúde da API.
- `Dockerfile`: build em dois estágios. Um estágio compila a interface com Node. A imagem Python serve a API, a interface em `/` e o Swagger em `/docs`, com usuário sem privilégios e estado no volume `/app/state`.
- `docker-compose.yml`: um serviço, `api`, com o volume `lexgraph-state`. Não há Postgres, worker separado nem OCR nesta entrega.
- `deploy/ec2/`: implantação numa EC2 da AWS. Há um template CloudFormation (sem SSH) e o `deploy.sh`, que instala o Docker, gera o `.env`, baixa o acervo e sobe a API atrás do Caddy, com HTTPS automático. O passo a passo está em [deploy/ec2/README.md](deploy/ec2/README.md).

## Arquitetura

| Caminho | Responsabilidade |
| --- | --- |
| `frontend/` | React, TypeScript, Vite, Tailwind, Lucide e React Flow |
| `backend/app/main.py` | FastAPI, modelos de entrada Pydantic, perfis simulados e operações por domínio |
| `backend/app/store.py` | Persistência SQLAlchemy/SQLite, esquema de relações, procedência e ingestão |
| `backend/app/seed.py` | Construção do estado inicial, regras, versões e autorizações históricas |
| `backend/app/context.py` | BM25, expansão em largura, roteamento por intenção e avaliação comparativa |
| `backend/app/rules.py` | Motor determinístico, evidências, revisões, exceções e impacto |
| `backend/app/corpus.py` | Acervo normativo em DuckDB: leitura dos Markdown, extração de citações, busca e vizinhança |
| `backend/app/corpus_build.py` | Importação paralela de `data/leis/` para `data/leis.duckdb` |
| `backend/app/legal.py` | Base legal das regras, conferência de citações (normas, artigos e precedentes) e trechos de lei para a IA |
| `backend/app/processes.py` | Processos judiciais: leitura de PDF/TXT/JSON do DataJud, número CNJ, partes, prazos, pedidos e vínculos |
| `backend/app/config.py` | Configuração: variável de ambiente ou o `.env` da raiz |
| `backend/app/auth.py`, `backend/app/permissions.py` | Sessão por token assinado (8 horas) e permissões por perfil, com override em `data/permissions.json` |
| `backend/app/governance.py`, `backend/app/llm.py` | Provedores aprovados, mascaramento, registro de envios e chamadas, ordem dos provedores de IA e versão dos prompts |
| `backend/app/extraction.py`, `backend/app/contracts.py` | Extração de campos da versão contratual: proposta, conferência do trecho e confirmação humana |
| `backend/app/prazos.py` | Prazos processuais (CPC, arts. 219, 220 e 224) com feriados nacionais, móveis e locais |
| `backend/app/jobs.py`, `backend/app/pdf_worker.py` | Tarefas em segundo plano (com SSE) e leitura de PDF em processo filho |
| `backend/app/datajud.py`, `backend/app/notify.py`, `backend/app/exports.py` | Monitor DataJud, notificações por webhook e exportações DOCX |
| `backend/tests/` | Testes de integração com bancos temporários |
| `data/fixtures/documents.json` | 19 documentos sintéticos e seções de origem |
| `data/fixtures/processo-exemplo.md` | Contestação sintética usada em **Carregar exemplo** |
| `scripts/` | Inicialização e importação do acervo para Windows, Linux e macOS |

### Ontologia e dados

A ontologia distingue tipos como `Contract`, `ContractVersion`, `Clause`, `PolicyVersion`, `Rule`, `Exception`, `Decision` e `Evidence`. O esquema define os pares de tipos aceitos para cada relação. O repositório valida as pontas antes de gravar e expõe o esquema em `/api/ontology`. Os nós e as arestas persistem em tabelas próprias. A API pode expandir vizinhos, filtrar relações e vigência e recuperar caminhos com referências às fontes.

As tabelas do domínio usam chave estável e payload JSON. Elas armazenam fontes, documentos, seções, fornecedores, contratos, versões, cláusulas, políticas, regras, exceções, aprovações, revisões, findings, evidências, decisões, auditoria, tarefas de impacto e estado da simulação. A ingestão gera SHA-256, índice de frequências e vínculos para entidades reconhecidas. As operações de escrita usam transações SQLite. Cada revisão persiste a versão analisada e os trechos de evidência recuperados naquela execução.

### Acervo normativo e grafo

Os dados da demonstração (contratos, políticas, revisões) continuam no SQLite: são poucos registros, com escrita transacional e reset. O acervo normativo é grande e somente leitura, por isso fica em um DuckDB separado, colunar e consultado sob demanda. O banco guarda metadados de cada norma (tipo, número, data, esfera, jurisdição, ementa, situação, URN e fonte), as arestas entre normas e um índice BM25 com stemming em português sobre título e ementa. O texto integral é lido do arquivo em `data/leis/` quando a norma é aberta e dividido em seções por artigo.

A importação lê os arquivos em processos paralelos e extrai as referências do texto (`Lei nº 13.853, de 8/7/2019`, `Lei Complementar nº 101/2000`, `Constituição Federal`). O DuckDB resolve cada referência pela espécie, pelo número e pelo ano, quando citado. Sem escopo explícito, uma norma estadual ou municipal resolve primeiro para a própria jurisdição. O texto anterior à referência define a relação: `redação dada pela` e `incluído pela` geram `NORM_AMENDS_NORM`, `revogado pela` e `revoga-se` geram `NORM_REVOKES_NORM`, e as demais menções geram `NORM_CITES_NORM`. A resolução é heurística e pode errar em números repetidos entre jurisdições sem ano citado.

`GET /api/graph` expande nós do acervo (`lex:…`) pelas arestas do DuckDB. Cada norma traz até `limit` vizinhos, 40 por padrão, com revogações e alterações antes das citações mais frequentes. Uma consulta inclui até 600 normas novas, e a resposta informa em `limits` quando uma norma tem mais relações do que as exibidas. Documentos ingeridos, inclusive uploads, ganham `DOCUMENT_CITES_NORM` para as normas federais que citam. `GET /api/graph/search` busca entidades da demonstração e normas; `GET /api/corpus` e `GET /api/corpus/search` expõem o acervo. A avaliação comparativa continua restrita aos documentos da demonstração.

### Base legal, consultas e processos judiciais

Com o acervo importado, cada regra interna ganha uma aresta `RULE_BASED_ON_NORM` para o dispositivo que a fundamenta: multa para os arts. 412 e 413 do Código Civil, anexo de proteção de dados para o art. 39 da LGPD, incidentes para o art. 48 e controles de segurança para os arts. 46 e 47. `GET /api/contracts/{id}/legal` devolve esses dispositivos com o texto do acervo e os alertas jurídicos do contrato. O status das verificações continua vindo só do motor de regras.

As consultas recebem até três trechos de lei como fontes `LEX-n`, além dos documentos da demonstração: artigos citados na pergunta, a base legal das regras do tema e, por correspondência textual forte, artigos de normas declaradas no contrato. O caminho exibido segue o grafo (contrato → regra → norma → artigo). A explicação de uma verificação recebe a base legal da regra. Quando a pergunta trata de processos, os processos ligados ao contrato ou ao fornecedor também entram como fontes. As citações são resolvidas numa única consulta ao DuckDB, e o texto de cada norma fica em cache por artigo.

**Sala do processo.** Uma sala (`LegalCase`, `PROC-…`) reúne as peças de um mesmo número CNJ: petição inicial, contestação, réplica, decisão e as demais. `POST /api/processes/rooms` cria a sala, com número CNJ opcional, título, lado do cliente e segredo de justiça. `POST /api/processes` anexa uma peça: se já existe sala com o mesmo número, a peça entra nela; senão, a sala é criada. Tipo, polo e data de protocolo da peça são detectados e podem ser corrigidos por `PATCH /api/processes/{id}/documents/{doc}`. Os agregados (partes, normas, precedentes, alertas, cronologia, pedidos e prazos) são recalculados a cada mudança, a partir das peças. Cada alerta, norma, evento e pedido mostra a peça de origem. Peça de número CNJ divergente entra e gera alerta. Mesma peça duas vezes responde `409`. Remover uma peça tira só ela da sala; remover a sala remove as peças.

**Ficha e assistente de criação.** A sala nasce de uma ficha, e não só do número CNJ. O botão **Nova sala** abre o assistente `NewRoomWizard.tsx` em cinco etapas: processo, partes e cliente, caso, equipe com prazo e peças, e revisão. Só três campos são obrigatórios: polo do cliente, nome do cliente e número CNJ válido (ou a opção de sala sem número, pré-processual). O restante entra no checklist da sala, que mostra o que falta e leva ao campo. A ficha guarda área, fase, vara ou órgão julgador, classe, assuntos, data de distribuição, valor da causa, objetivo, risco e provisão, contratos, responsável e a confirmação de que não há prazo correndo. As partes declaradas (cliente, parte contrária e advogados) entram antes das peças e se mesclam com as extraídas: nome, polo e papel informados prevalecem, e uma parte que aparece no polo oposto ao da ficha gera alerta. Dado trazido do DataJud leva o selo de origem, e editar o campo troca a origem para informado. A ficha se edita na gaveta **Editar ficha**. `GET /api/processes/cnj` confere o número sem criar sala e diz se a sala já existe, sem revelar a sala de quem não é da equipe. `POST /api/processes/lookup` consulta o DataJud sem criar sala. A fase sugerida pela última peça aparece na faixa de situação, mas só muda quando a pessoa aciona **Usar**.

**Limites.** A consulta ao DataJud só acontece quando a pessoa pede (**Buscar dados no DataJud** no assistente, ou **Sincronizar com o DataJud** no menu da sala), com `DATAJUD_API_KEY` configurada e o provedor `datajud` aprovado. Sem isso, a rota responde `503`. O prazo em dobro (Fazenda Pública, Ministério Público e Defensoria, arts. 180, 183 e 186 do CPC; litisconsortes com advogados de escritórios diferentes, em autos físicos, art. 229) não é aplicado sozinho: a pessoa ajusta a quantidade do prazo. CPF e nome de advogado nunca são enviados à IA: os fatos levam só nome, polo, papel e CNPJ das partes. O objetivo do cliente entra nas análises só com **Usar nas análises com IA** marcado, e o texto sai com os nomes de pessoas mascarados. O valor provisionado não vai à IA.

Acesso por equipe: a sala só aparece para quem está em `members` ou tem `process:all` (perfil Ricardo). Para os demais, a sala responde `404`, para não revelar que existe. `PUT /api/processes/{id}/members` define a equipe. `GET /api/documents` e `GET /api/documents/{id}` ocultam as peças de salas inacessíveis.

Segredo de justiça: sala com `secret=true` só usa o modelo local (`LEXGRAPH_LOCAL_LLM_URL`, aprovado em `LEXGRAPH_APPROVED_PROVIDERS=local`). Sem ele, a análise responde `503`. O Jev não recebe o texto dessa sala.

Com `POST /api/processes/sample?completo=true`, a sala de demonstração abre com quatro peças sintéticas (petição inicial, contestação, réplica e decisão saneadora), com datas de protocolo e polos.

`POST /api/processes` aceita PDF com camada de texto, TXT, Markdown ou o JSON da API pública do DataJud, até 15 MiB. A peça vira documento (`DOC-PROC-…`) dentro da sala. A extração confere o número CNJ pelo dígito verificador (módulo 97) e decodifica segmento, tribunal e origem. Ela também extrai classe, peça, partes, valor da causa, datas, prazos citados e pedidos. Cada norma, artigo e súmula, tema ou ADI citado é conferido no acervo. Normas revogadas, artigos que não existem no texto, dispositivos revogados e precedentes não localizados ou cancelados geram alertas. Para as codificações substituídas mais comuns, o alerta indica a norma sucessora. As partes são ligadas aos fornecedores e à organização. Os contratos citados ou em revisão com a mesma parte recebem `CASE_RELATES_TO_CONTRACT`, e a revisão contratual mostra o litígio. `POST /api/processes/{id}/analyze` gera, com o NeuraLake, uma de sete análises:
- resumo;
- pontos críticos;
- pontos legais;
- pontos para a acusação;
- pontos para a defesa;
- impacto nos contratos;
- próximos passos.

As leis enviadas à IA vêm sempre de caminhos do grafo que partem do processo:
- artigos citados na peça;
- dispositivo que substitui uma norma revogada citada;
- base legal das regras dos contratos ligados;
- nas análises de acusação, defesa e próximos passos, artigos das normas citadas que tratam do tema, marcados como não citados na peça.

A resposta traz o caminho de cada lei. Ela também lista as leis ou súmulas que a IA mencionou e que não estão nas fontes nem na peça.

**Anexos.** Antes de ler, a API confere o formato. Um PDF sem o cabeçalho `%PDF-` é recusado sem gastar o processo de leitura. TXT, Markdown e JSON aceitam UTF-8 (com ou sem BOM), UTF-16 com BOM e cp1252; conteúdo binário ou codificação não reconhecida é recusado com o motivo. Arquivo vazio ou acima de 15 MiB também é recusado. A interface envia no máximo 10 arquivos por vez. A leitura de PDF roda fora do loop da API, então um arquivo lento não trava as outras telas.

**Peças no grafo.** Cada peça é um nó `Document`, ligada à sala por `CASE_HAS_DOCUMENT`. Além do resumo da sala (`CASE_CITES_NORM`, `CASE_CITES_PRECEDENT`), a peça tem a própria aresta `DOCUMENT_CITES_NORM` para cada norma ou precedente que cita, na seção onde aparece. Assim, o grafo responde qual peça cita qual dispositivo. Recalcular a sala substitui essas arestas, sem duplicar.

**Foco por fase.** A ficha define a fase (`processes.PHASE_FOCUS`). Cada fase põe em primeiro as abas que importam naquele momento, tira do Painel as pendências que não são urgentes ali (por exemplo, teses sem resposta depois do encerramento) e mostra uma frase de orientação. Nada é apagado: o botão **Mostrar tudo** na faixa acima das abas desliga o foco, e a escolha fica salvo no navegador. Prazo vencido nunca sai do Painel, em nenhuma fase. Sem fase definida, a sala mostra a ordem padrão e pede a fase na ficha.

**Situação do CNPJ.** Com o provedor `brasilapi` aprovado, **Consultar situação do CNPJ** no menu da sala consulta a Receita Federal pela BrasilAPI (`POST /api/processes/{id}/cnpj`). Só o CNPJ das partes com dígitos verificadores válidos sai, sem nome, CPF ou texto de peça. A situação fica na sala, e situação baixada (alerta alto), inapta, suspensa ou nula (alerta médio) vira alerta. Cada consulta aparece em `GET /api/governance/transmissions`. Sem provedor aprovado, a rota responde `503`.

**Quadro de argumentos.** `POST /api/processes/{id}/documents/{doc}/arguments/extract` lê uma peça de polo (teses) ou do juízo (decisão) como tarefa. As teses voltam como propostas: ficam fora do grafo até `POST /api/processes/{id}/arguments/confirm`. Cada tese traz texto, tipo (fato, direito ou preliminar), seção da peça e provas. Uma prova só vale se o trecho aparece literalmente na seção indicada. Seção inexistente e rebate para tese que não é da parte contrária são descartados. Teses cadastradas à mão (`POST /api/processes/{id}/arguments`) já nascem confirmadas.

O status é calculado na leitura, não gravado: proposta, alegada, impugnada (a outra parte rebateu), sem impugnação (a outra parte se manifestou depois sem rebater), acolhida, rejeitada ou prejudicada. Os três últimos vêm da decisão do juízo. A proposta de resultado só vira decisão com `PATCH /api/arguments/{arg}` e `accept_ruling=true`.

Com o lado do cliente definido, `GET /api/processes/{id}/board` separa as teses em quatro colunas: a favor, contra, sem resposta e em disputa. Cada item traz `reasons`, com os motivos literais. Tese de fato do Polo ativo que a contestação posterior não impugnou entra em contra com o art. 341 do CPC. Tese de fato sem prova indicada entra em contra com o art. 373. Sem lado do cliente, o quadro devolve `notice` e as teses por polo.

Cada citação da tese é conferida no acervo (`law`). As normas e precedentes encontrados ligam a tese no grafo por `ARGUMENT_BASED_ON_NORM`. Depois de anexar peça de polo ou do juízo, a extração roda sozinha se houver IA aprovada e configurada; senão, o botão "Extrair teses" nos autos faz o mesmo. A aba **Argumentos** mostra as propostas no topo e o quadro abaixo.

**Análises e chat da sala.** `POST /api/processes/{id}/analyses` roda uma análise como tarefa, com o modo (`resumo`, `criticos`, `legais`, `favor_cliente`, `favor_adversario`, `responder`, `audiencia`, `contratos` ou `providencias`) e o escopo: todas as peças, peças escolhidas (`documents`) ou desde a última peça de juízo. `acusacao` e `defesa` continuam aceitos e viram `favor_cliente` quando o cliente é, respectivamente, o Polo ativo e o Polo passivo. Os modos de favor exigem o lado do cliente na sala (409 sem ele). Cada análise grava as peças usadas com o hash de cada uma. `GET /api/processes/{id}/analyses` marca como desatualizada a análise cujas peças mudaram ou saíram do escopo, e lista as peças novas do escopo. A IA recebe trechos das seções que respondem ao modo, até 3 000 caracteres por seção e 24 000 no total, não as peças inteiras. O modo `responder` envia só as teses da parte contrária sem resposta do cliente e pede um esqueleto de minuta com `[COMPLETAR]` onde falta prova. `POST /api/processes/{id}/documents/{doc}/digest` faz o resumo de cada peça, em até 150 palavras, como tarefa. O resumo aparece em Autos e, nas análises, em `resumos_das_pecas` com a observação de que não é fonte. Ele só vale para o texto atual da peça. `POST /api/processes/{id}/ask` responde uma pergunta sobre a sala em NDJSON: primeiro as fontes, depois a resposta, com as peças e as leis conferidas. Cada pergunta fica em `GET /api/processes/{id}/chats`. A sala em segredo de justiça usa só o modelo local, como nas demais chamadas de IA. A aba **Análises** mostra escopo, histórico e o selo de análise desatualizada; a aba **Chat** mostra a conversa com as fontes clicáveis.

**Prazos, tarefas e notas.** A aba **Prazos** lista as tarefas da sala por vencimento. Uma tarefa com início, quantidade e unidade (`dias úteis` ou `dias corridos`) tem o vencimento calculado por `backend/app/prazos.py`: art. 219 (só contam dias úteis), art. 224 (exclui o dia de início, prorroga vencimento em dia sem expediente), recesso de 20/12 a 20/1 e feriados nacionais, além dos feriados do tribunal em `data/feriados.json`. A explicação da contagem sai junto com a data. `GET/POST /api/processes/{id}/tasks` e `PATCH/DELETE /api/tasks/{task}` tratam as tarefas. Há três origens de propostas: movimentos do DataJud com intimação, publicação ou citação (a pessoa informa o prazo ao confirmar), prazos das decisões de juízo (contados do protocolo da peça) e a tese sem resposta, que cria tarefa de resposta. Tarefa aberta que vence em até cinco dias úteis gera um aviso no webhook, com o número do processo, o título e o vencimento, sem nome de parte. `GET /api/processes` traz `next_due` e `overdue` por sala. Notas da equipe (`GET/POST /api/processes/{id}/notes`, `PATCH/DELETE /api/notes/{note}`) ficam fora da IA a menos que o campo "Usar nas análises de IA" esteja marcado; só elas entram em `notas_da_equipe`. Editar ou apagar cabe ao autor e a quem tem `process:all`. O botão **Nota** aparece no visualizador de peça, na seção aberta, e nos cartões de tese.

### Context Engine e motor de regras

**Consultas contextuais** usa o NeuraLake para gerar todas as respostas. Configure `NEURALAKE_API_KEY` no ambiente do backend ou no arquivo local `.env` na raiz, e aprove o provedor com `LEXGRAPH_APPROVED_PROVIDERS=neuralake`. A consulta exige acesso à internet e envia a pergunta, até seis documentos do acervo sintético selecionados pela busca e até três trechos de lei do acervo normativo. Uploads genéricos e decisões registradas ficam no ambiente local. Processos anexados só são enviados quando a pergunta trata de litígios ou quando a análise do processo é pedida. A tela exibe a síntese e as fontes citadas. Uma falha do provedor é informada na tela. A revisão contratual continua determinística.

O Context Engine usa recuperação BM25 com normalização de acentos, expande relações a partir do contrato e utiliza autoridade, relevância textual, vigência e escopo para selecionar contexto. A resposta inclui entidades, documentos, regras, autorizações, riscos, lacunas, contradições e caminhos disponíveis. Perguntas conhecidas usam roteamento determinístico. Consultas fora dessas intenções retornam os candidatos encontrados e indicam quando faltam evidências para responder.

As regras são dados versionados com campo, operador, condição, severidade, responsável e fonte. O motor resolve a política vigente, verifica aprovações da versão corrente e aplica exceções formais quando o escopo, a autoridade, a data e o limite autorizam o caso. A publicação de política preserva a memória contratual e a autorização existente, com tarefas de reavaliação para os casos aplicáveis.

Políticas novas entram como minuta, sem código. `POST /api/policies/{família}/drafts` cria a minuta a partir de regras em formulário (famílias `procurement`, `privacy` e `security`), com os operadores `max`, `min`, `eq`, `between`, `in`, `exists`, `regex`, `date_max` e `approval`. Requisitos inválidos, como um intervalo invertido ou uma expressão regular que não compila, são recusados com 422. `POST /api/policies/{id}/simulate` mostra o efeito contrato a contrato sem publicar. `POST /api/policies/{id}/publish` publica, substitui a versão vigente da mesma família e registra as reavaliações. Cada regra com exceção tem teto e alçada próprios: a multa (RULE-001) aceita exceção até 15% e só para a Diretoria jurídica.

A [referência à LGPD](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm) dá contexto normativo. O prazo de 24 horas utilizado nas verificações vem da política interna sintética DOC-004.

### Extração de campos contratuais

A nova versão de um contrato nasce de um documento importado, em três passos. Nenhum valor entra no motor antes da confirmação:

1. `POST /api/contracts/{id}/extractions` com o documento. O modelo propõe os campos (multa, prazo de incidente, anexo de proteção de dados, valor, prazo de vigência e controles de segurança). Cada proposta traz valor, confiança, seção de origem e o trecho literal usado. O trecho é conferido no texto da seção: sem trecho conferido, a confiança cai para no máximo 0,3. Sem provedor de IA aprovado, três campos (multa, incidentes e anexo) são lidos por expressão regular, com confiança 0,6.
2. A pessoa confere e corrige cada valor na revisão contratual, em **Nova versão a partir do documento revisado**.
3. `POST /api/contracts/{id}/versions` com a extração e os campos confirmados. Tipo inválido ou campo desconhecido são recusados com 422. Uma extração já confirmada devolve 409. Cada campo confirmado sem alteração aponta para a seção de origem, e a evidência da revisão cita essa cláusula.

As respostas de IA também passam por uma verificação de frases. Uma resposta sem citação válida das fontes é recusada (`unsupported`). Frases com citação que quase não aparecem no trecho citado ficam listadas como não verificadas (`grounding: parcial`). A verificação é lexical, não semântica.

`POST /api/contracts/{id}/versions/demo` continua disponível para a versão revisada do cenário DataCloud.

### Consistência dos argumentos

`POST /api/processes/{id}/consistency` analisa a consistência jurídica das teses da peça em três camadas. Como tarefa em segundo plano, a resposta é `202` com o identificador do job; o resultado sai em `GET /api/jobs/{id}` ou no fluxo `GET /api/jobs/{id}/events`.

1. **Argumentos e premissas.** A NeuraLake extrai as teses de cada polo, em uma chamada por polo (com uma nova tentativa se a resposta não trouxer argumento utilizável). O JSON é validado contra as seções reais da peça. Os artigos de cada tese vêm da própria tese e, se ela não citar nenhum, da seção em que está. Cada citação recebe a situação no acervo: vigente, revogada, artigo não localizado ou precedente não localizado.
2. **Premissas × fontes.** O Jev (TypeSafe) compara cada premissa aos documentos do estado e devolve resultado (compatível, contraditório ou sem evidência), probabilidade e confiança. Premissa com confiança abaixo de 0,6 ou sem fonte correspondente fica marcada para revisão. **Esta camada fica desativada por padrão.** Ela só roda com `LEXGRAPH_JEV=1`, `TYPESAFE_API_KEY` definida e o provedor `typesafe` em `LEXGRAPH_APPROVED_PROVIDERS`. Antes do envio, CPF, e-mail, telefone e nomes de pessoas físicas das partes saem mascarados.
3. **Conferências internas.** O código, sem IA, confere o número CNJ, o valor da causa frente à multa e ao valor do contrato declarado, as datas (inclusive as que não existem no calendário), os CNPJs (dígito verificador e partes distintas), os pedidos sem fundamento citado e os alertas de citação do acervo.

O resultado é gravado no processo e aparece na aba **Consistência**, com a situação de cada camada, a tabela de argumentos por polo (argumento, premissa, fonte, resultado, probabilidade, confiança e lei) e as conferências internas. Toda saída de IA deve ser confirmada na fonte antes do uso.

**Envio de peças ao TypeSafe.** A verificação do DPA e da retenção de dados do TypeSafe não aprovou o envio de peças reais. Os termos encontrados foram: sem prazo fixo de retenção; exclusão a critério do fornecedor e cópias de backup padrão; treinamento com dados só com consentimento no contrato, mas telemetria processada para melhorar os serviços; processamento declarado nos Estados Unidos; nenhuma menção à LGPD; sem ZDR contratual; limite de responsabilidade de US$ 50. Até que o responsável aprove a política de dados, use o Jev só com peças sintéticas, como a contestação de exemplo.
### Avaliação

Os modos operam sobre o mesmo acervo, com o mesmo K. Precision@K usa K no denominador. Recall@K usa o total de documentos do gabarito. A cobertura exige um documento do gabarito recuperado com seção ou referência contextual. A avaliação mede o tempo de cada consulta e confere a resposta por termos esperados para cada caso. Na busca textual, resultados obsoletos aparecem entre candidatos sem filtragem. No modo contextual, documentos obsoletos podem aparecer como histórico. Os resultados descrevem apenas o cenário sintético.

### Prazos, DataJud, notificações e exportações

**Prazos.** `GET /api/prazos?publicacao=AAAA-MM-DD&prazo=N&unidade=dias úteis&tribunal=TJSP` calcula o vencimento pela contagem do CPC: dias úteis (art. 219), suspensão no recesso de 20/12 a 20/1 (art. 220) e exclusão do dia da publicação, com prorrogação para o dia útil seguinte (art. 224). Os feriados nacionais fixos e móveis (Carnaval, Sexta-feira Santa, Corpus Christi) valem sem configuração. Feriados locais vêm de `data/feriados.json`, no formato `{"TJSP": ["AAAA-MM-DD"]}`, e o arquivo é opcional. A resposta traz início, vencimento, feriados excluídos e a regra aplicada. O cálculo é de apoio: a contagem de cada tribunal deve ser conferida.

**Monitor DataJud.** `POST /api/processes/{id}/datajud` consulta a API pública do CNJ pelo número do processo, que é o único dado enviado. Exige `DATAJUD_API_KEY` e o provedor `datajud` aprovado. Movimentos novos viram alerta no processo e notificação. Sem chave, a rota responde `503` com o motivo.

**Notificações.** Com `LEXGRAPH_WEBHOOK_URL` e o provedor `webhook` aprovado, publicações, exceções, aprovações, revisões aptas e movimentos do DataJud são enviados como `{"text": ...}` ao webhook, sem dados pessoais das partes. Cada envio fica nas transmissões com status `enviada` ou `falha`. Uma falha não interrompe a operação.

**Delegação de aprovação.** `POST /api/delegations` (só o titular da alçada) delega a aprovação de um campo a outro perfil. `DELETE /api/delegations/{id}` revoga. A aprovação feita por delegação registra `delegated_from`. A interface ainda não tem controles para delegar: a operação está na API.

**Exportações.** `GET /api/contracts/{id}/opinion.docx` gera o parecer com as verificações, as evidências e as fontes citadas. `GET /api/contracts/{id}/redline.docx?rule=RULE-001` gera o redline da cláusula: o texto a retirar aparece riscado em vermelho, e a sugestão aparece sublinhada em azul. `GET /api/audit/export` exporta a auditoria em CSV (separador `;`, UTF-8 com BOM). Os documentos são rascunhos para o responsável e não substituem a análise jurídica nem a assinatura.

## Testes e build

Depois da primeira instalação, execute na raiz:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
.\.venv\Scripts\ruff.exe check backend
npm run build --prefix frontend
```

No Linux e macOS, use `.venv/bin/python -m pytest backend/tests -q`. A suíte cobre o ciclo contratual, vigência, escopo, permissões, evidências, impacto, persistência, ingestão e reset. `backend/tests/test_corpus.py` gera um acervo sintético pequeno e testa a importação, a resolução de citações, a busca e a expansão do grafo. `backend/tests/test_processes.py` usa outro acervo sintético para testar o número CNJ, a extração da peça, os alertas de citação, a base legal da revisão, as fontes `LEX` das consultas e explicações e os uploads em PDF e JSON do DataJud. A suíte da demonstração roda com o acervo desativado. `test_auth_governance.py` cobre sessão, perfis, mascaramento, aprovação de provedores, fallback de modelos e transmissões. `test_contracts_policies.py` cobre extração, confirmação, operadores, minutas e alçada de exceção. `test_operacao.py` cobre prazos, DataJud, webhook, delegação, DOCX e CSV. `test_jobs_pdf.py` cobre a falha de um job, o fluxo SSE e o tempo limite da leitura de PDF. `test_case_analysis.py` cobre a busca por seção, o limite das fontes, as citações conferidas, a desatualização das análises, o modo `responder`, o lado do cliente, o resumo da peça e o chat com a equipe. `test_case_tasks.py` cobre o prazo com feriado e recesso, a proposta vinda do DataJud, a proposta da decisão, a nota fora da IA, o aviso sem nome de parte, a recontagem e a autoria das notas. Os testes apagam as chaves de provedor do `.env`, para que nenhuma chamada de rede aconteça.

## Limites do MVP

- Perfis são simulados: o login escolhe um perfil de demonstração, sem senha. Em produção, a identidade precisa vir de um provedor real (OIDC ou SSO), que não está integrado.
- Ingestão local aceita TXT, Markdown e JSON em UTF-8, até 1 MiB. A extração cobre um conjunto fixo de campos contratuais e exige confirmação humana. Um documento sem esses campos entra para consulta e revisão.
- A publicação de políticas é genérica (minuta, simulação e publicação por família), mas a tela de impacto ainda mostra o limite de multa, e não há editor de regras na interface: ele existe só na API. O acervo e a busca são dimensionados para uma demonstração local. O índice lexical, a persistência e a recuperação ficam em módulos próprios para futura substituição por infraestrutura corporativa.
- Sala do processo: `GET /api/graph`, a busca do grafo, o detalhe de nó e o painel de base legal do contrato escondem as salas que o ator não vê, com as peças e os argumentos delas. Partes e fornecedores continuam visíveis por serem entidades dos contratos. A consistência dos argumentos ainda lê só a peça principal (a primeira em ordem de protocolo). A análise com IA lê trechos de todas as peças, por busca nas seções, e não a peça inteira. Segredo de justiça é definido na criação da sala e não muda pela interface.
- Quadro de argumentos: as teses são propostas do modelo e só entram no grafo depois de confirmadas pela pessoa. A interface ainda não cadastra tese à mão (a API cadastra). Enquanto a proposta de decisão não for aceita, a tese mantém o status que tinha antes da decisão. A extração lê cada peça inteira em blocos de 12 000 caracteres, sem resumo prévio.
- A extração de processos é heurística. Ela funciona com peças em português com títulos em caixa alta ou partes rotuladas (`Autor:`, `Ré:`). PDFs digitalizados sem camada de texto não são lidos, porque não há OCR. Os prazos mencionados nas peças são transcritos, não calculados. Só as tarefas calculam o vencimento, e apenas com início, quantidade e unidade informados pela pessoa. O feriado local entra só se estiver em `data/feriados.json`; sem ele, a contagem considera apenas os feriados nacionais. A ausência de uma súmula no acervo pode refletir só uma lacuna do acervo importado.
- A consistência dos argumentos depende da resposta do modelo. Uma chamada pode trazer lista vazia ou premissas fora do formato: o sistema tenta de novo e marca como parcial a análise em que um polo continua sem argumentos. Com o Jev desativado, nenhuma premissa é confirmada contra as fontes.
- O Context Engine é determinístico. As recomendações representam regras internas do cenário. A formalização e a assinatura ficam a cargo dos responsáveis.
- Sem provedor de IA aprovado, a extração de campos usa só três expressões regulares, e os demais campos ficam para preenchimento manual.
- A verificação de frases das respostas é lexical. Ela aponta frases sem apoio aparente, mas não substitui a leitura da fonte.

### Pendências com dependências externas

Estes itens não foram implementados porque dependem de contas, decisões ou infraestrutura que não existem no projeto: login por OIDC ou SSO e provedor de identidade; Postgres com Alembic e multi-tenant; OCR para PDF digitalizado; busca híbrida com embeddings; fonte de jurisprudência; verificação de citações no LexML; assinatura eletrônica (Clicksign, D4Sign ou DocuSign); suplemento de Word; fila distribuída (Arq, RQ ou Celery com Redis); telemetria com OpenTelemetry ou Sentry; atualização incremental do acervo normativo.

