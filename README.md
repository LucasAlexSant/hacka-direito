# LexGraph

Workbench local de inteligência contextual jurídica para o **BLIS II — Building the Brazilian Ontology for Law**. O cenário usa a Nexora Serviços Financeiros S.A. e uma data fixa de **5 de dezembro de 2026**.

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

O script inicia os dois servidores. O SQLite é criado e populado automaticamente no primeiro acesso ao backend. Use **Configurações → Reiniciar demonstração** para restaurar os dados iniciais após confirmar a operação. O banco padrão é `data/lexgraph.sqlite`. A variável de ambiente `LEXGRAPH_DB` pode apontar para outro arquivo.

Também é possível iniciar os serviços em terminais separados após a instalação:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

```powershell
npm run dev --prefix frontend
```

No Linux ou macOS, substitua o executável Python por `.venv/bin/python`.

## Roteiro da demonstração

1. Na página inicial, escolha **Abrir revisão** no caso DataCloud (CTR-2026-042) ou clique em **Ver roteiro** para acompanhar as etapas. Como Mariana Costa, use **Analisar contrato**. A v1 gera três violações, três pendências e três conformidades. Abra a verificação de multa para comparar a cláusula, a seção 4.2 da política v4, a política v3 e a autorização de 2024.
2. Em **Consultas**, use a pergunta sugerida sobre a multa da DataCloud e abra as fontes citadas. Em **Como as fontes foram encontradas**, confira o caminho no grafo e os trechos enviados ao NeuraLake.
3. Na verificação de multa, use o perfil de **Ricardo Almeida** para registrar uma exceção exclusiva de até **12%**. A cláusula de 20% continua em violação.
4. Como **Mariana Costa**, clique em **Receber versão revisada**. Compare as mudanças na multa, no anexo e no prazo de incidentes. Nas pendências, use **André Lima** para Financeiro, **Beatriz Santos** para Privacidade e **Camila Rocha** para Segurança. Após as aprovações, a revisão fica apta para encaminhamento à formalização.
5. Em **Decisões e exceções**, confira o escopo da autorização da DataCloud e a versão vinculada a cada aprovação.
6. Em **Análise de impacto**, clique em **Simular impacto**. CloudBridge, SecureNet, NovaStack e DataCloud aparecem com impactos potenciais. A InfraTech funciona como controle negativo e o contrato encerrado de 2024 fica fora da análise. Publique a v5 como Ricardo Almeida. O limite passa a 8%, os contratos em revisão são reavaliados e as tarefas de revisão humana ficam registradas.

Abra **Acervo e regras → Grafo de conhecimento** para explorar vínculos e usar **Ver ontologia**. Em **Mais ferramentas → Avaliação do sistema**, execute o experimento com as dez perguntas e compare os documentos esperados com os recuperados por cada modo.

### Arquivos originais e ingestão

Em **Documentos** ou no **Grafo de conhecimento**, envie um PDF, TXT, Markdown ou JSON de até 10 MiB. O LexGraph preserva o arquivo byte a byte, identifica reenvios pelo SHA-256, extrai texto localmente e vincula menções a entidades conhecidas. A classificação sugerida fica disponível para revisão humana. PDFs com texto preservam a referência à página original em cada trecho. PDFs digitalizados continuam disponíveis para leitura, com indicação de quando falta texto para indexar.

Abra um documento a partir do acervo, de uma citação ou de uma relação do grafo para acessar o trecho e abrir ou baixar o arquivo. No PDF, o link de um trecho abre a página correspondente. Os registros sintéticos do acervo inicial apontam para o JSON da demonstração. Uploads feitos antes da preservação dos arquivos precisam ser reenviados para que seus bytes originais fiquem disponíveis.

## Arquitetura

| Caminho | Responsabilidade |
| --- | --- |
| `frontend/` | React, TypeScript, Vite, Tailwind, Lucide e React Flow |
| `backend/app/main.py` | FastAPI, modelos de entrada Pydantic, perfis simulados e operações por domínio |
| `backend/app/store.py` | Persistência SQLAlchemy/SQLite, esquema de relações, procedência e ingestão |
| `backend/app/ingestion.py` | Validação e extração local de texto e páginas de arquivos enviados |
| `backend/app/seed.py` | Construção do estado inicial, regras, versões e autorizações históricas |
| `backend/app/context.py` | BM25, expansão em largura, roteamento por intenção e avaliação comparativa |
| `backend/app/rules.py` | Motor determinístico, evidências, revisões, exceções e impacto |
| `backend/tests/` | Testes de integração com bancos temporários |
| `data/fixtures/documents.json` | 19 documentos sintéticos e seções de origem |
| `scripts/` | Inicialização para Windows, Linux e macOS |

### Ontologia e dados

A ontologia distingue tipos como `Contract`, `ContractVersion`, `Clause`, `PolicyVersion`, `Rule`, `Exception`, `Decision` e `Evidence`. O esquema define os pares de tipos aceitos para cada relação. O repositório valida as pontas antes de gravar e expõe o esquema em `/api/ontology`. Os nós e as arestas persistem em tabelas próprias. A API pode expandir vizinhos, filtrar relações e vigência e recuperar caminhos com referências às fontes.

As tabelas do domínio usam chave estável e payload JSON. Elas armazenam fontes, documentos, seções, fornecedores, contratos, versões, cláusulas, políticas, regras, exceções, aprovações, revisões, findings, evidências, decisões, auditoria, tarefas de impacto e estado da simulação. A ingestão gera SHA-256, índice de frequências e vínculos para entidades reconhecidas. As operações de escrita usam transações SQLite. Cada revisão persiste a versão analisada e os trechos de evidência recuperados naquela execução.

### Context Engine e motor de regras

**Consultas contextuais** usa o NeuraLake para gerar todas as respostas. Configure `NEURALAKE_API_KEY` no ambiente do backend ou no arquivo local `.env` na raiz. A consulta exige acesso à internet e envia a pergunta e até seis documentos do acervo sintético selecionados pela busca. Uploads e decisões registradas ficam no ambiente local. A tela exibe a síntese e as fontes citadas. Uma falha do provedor é informada na tela. A revisão contratual continua determinística.

O Context Engine usa recuperação BM25 com normalização de acentos, expande relações a partir do contrato e utiliza autoridade, relevância textual, vigência e escopo para selecionar contexto. A resposta inclui entidades, documentos, regras, autorizações, riscos, lacunas, contradições e caminhos disponíveis. Perguntas conhecidas usam roteamento determinístico. Consultas fora dessas intenções retornam os candidatos encontrados e indicam quando faltam evidências para responder.

As regras são dados versionados com campo, operador, condição, severidade, responsável e fonte. O motor resolve a política vigente, verifica aprovações da versão corrente e aplica exceções formais quando o escopo, a autoridade, a data e o limite autorizam o caso. A publicação de política preserva a memória contratual e a autorização existente, com tarefas de reavaliação para os casos aplicáveis.

A [referência à LGPD](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm) dá contexto normativo. O prazo de 24 horas utilizado nas verificações vem da política interna sintética DOC-004.

### Avaliação

Os modos operam sobre o mesmo acervo, com o mesmo K. Precision@K usa K no denominador. Recall@K usa o total de documentos do gabarito. A cobertura exige um documento do gabarito recuperado com seção ou referência contextual. A avaliação mede o tempo de cada consulta e confere a resposta por termos esperados para cada caso. Na busca textual, resultados obsoletos aparecem entre candidatos sem filtragem. No modo contextual, documentos obsoletos podem aparecer como histórico. Os resultados descrevem apenas o cenário sintético.

## Testes e build

Depois da primeira instalação, execute na raiz:

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
npm run build --prefix frontend
```

No Linux e macOS, use `.venv/bin/python -m pytest backend/tests -q`. A suíte cobre o ciclo contratual, vigência, escopo, permissões, evidências, impacto, persistência, ingestão e reset.

## Limites do MVP

- Perfis são uma simulação de papéis. Em produção, essa fronteira precisa de autenticação e autorização associada a identidades reais.
- A ingestão de PDF usa a camada de texto existente. PDFs somente de imagem precisam de OCR antes do envio para que o texto entre na busca. TXT, Markdown e JSON usam UTF-8. Uploads entram no acervo local para consulta e revisão humana. A extração de campos contratuais e a versão revisada seguem o cenário sintético.
- A API de publicação e o comparador de impacto implementam a transição v4 → v5 do cenário. O acervo e a busca são dimensionados para uma demonstração local. O índice lexical, a persistência e a recuperação ficam em módulos próprios para futura substituição por infraestrutura corporativa.
- O Context Engine é determinístico. As recomendações representam regras internas do cenário. A formalização e a assinatura ficam a cargo dos responsáveis.

