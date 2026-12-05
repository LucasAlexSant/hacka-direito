import {
  Activity, BookOpen, CalendarClock, ClipboardCheck, Database, FileSearch, FileText, Gavel, LayoutDashboard,
  Network, PenLine, Scale, Search, Settings, ShieldCheck, TestTube2, TriangleAlert, Users, Zap, type LucideIcon,
} from 'lucide-react'
import type { PartySide, Side, Tone } from './types'

export const MAIN = 'CTR-2026-042'

export const pages = [
  ['overview', 'Início', LayoutDashboard], ['contracts', 'Contratos', FileText],
  ['review', 'Revisão jurídica', ClipboardCheck], ['processes', 'Processos judiciais', Gavel], ['agenda', 'Agenda', CalendarClock],
  ['knowledge', 'Documentos', Database],
  ['graph', 'Grafo de conhecimento', Network], ['policies', 'Políticas e regras', BookOpen],
  ['decisions', 'Decisões e exceções', Scale], ['impact', 'Análise de impacto', Zap],
  ['context', 'Consultas', Search], ['audit', 'Auditoria', Activity],
  ['evaluation', 'Avaliação do sistema', TestTube2], ['settings', 'Configurações', Settings],
] as const satisfies readonly (readonly [string, string, LucideIcon])[]

export const pageEyebrow: Record<string, string> = {
  overview: 'Escritório', contracts: 'Contratos', review: 'Revisão jurídica', processes: 'Escritório', agenda: 'Escritório',
  knowledge: 'Acervo e regras', policies: 'Acervo e regras', graph: 'Acervo e regras',
  decisions: 'Governança', impact: 'Governança', context: 'Pesquisa', audit: 'Operação',
  evaluation: 'Operação', settings: 'Operação',
}

/** Menu lateral: seções sempre visíveis, na ordem do trabalho (fazer, decidir, consultar, operar). */
export const navSections = [
  {name: 'Escritório', pages: ['overview', 'processes', 'agenda', 'context']},
  {name: 'Contratos e governança', pages: ['contracts', 'decisions', 'impact', 'policies']},
  {name: 'Acervo', pages: ['knowledge', 'graph']},
  {name: 'Sistema', pages: ['audit', 'evaluation', 'settings']},
]

export const steps = [
  ['review', 'Identifique o que impede a formalização', 'Analise o contrato da DataCloud e abra a verificação da multa para comparar a cláusula com a política vigente.'],
  ['context', 'Confira a origem da resposta', 'Use a pergunta sugerida sobre a DataCloud e abra as fontes citadas para verificar o escopo da autorização anterior.'],
  ['review', 'Registre uma exceção para este contrato', 'Na verificação da multa, use o perfil de Ricardo Almeida para autorizar até 12%. A cláusula de 20% ainda precisa mudar.'],
  ['review', 'Receba a nova versão e conclua as aprovações', 'Como Mariana Costa, receba a versão revisada. Depois registre as aprovações de Financeiro, Privacidade e Segurança.'],
  ['decisions', 'Consulte o registro das decisões', 'Confira o escopo da exceção e a versão vinculada a cada aprovação da DataCloud.'],
  ['impact', 'Veja o efeito de uma nova política', 'Simule o novo limite de 8%. Com Ricardo Almeida, você pode publicar a v5 e conferir as reavaliações.'],
] as const

export const analysisModes: [string, string, string, LucideIcon][] = [
  ['resumo', 'Resumo', 'O caso, os pedidos, a conferência das citações e os prazos.', FileText],
  ['criticos', 'Pontos críticos', 'O que exige ação, do mais grave para o menos grave.', TriangleAlert],
  ['legais', 'Pontos legais', 'Cada lei e súmula: vigência, o que diz e como a peça a usa.', Scale],
  ['favor_cliente', 'Favor do cliente', 'Argumentos do cliente e fragilidades da parte contrária. Exige o lado do cliente.', Gavel],
  ['favor_adversario', 'Favor da parte contrária', 'Argumentos da parte contrária e fragilidades do cliente. Exige o lado do cliente.', ShieldCheck],
  ['responder', 'Responder teses', 'Teses da parte contrária sem resposta, com fatos, provas e dispositivos; esqueleto de minuta.', PenLine],
  ['audiencia', 'Audiência', 'Fatos controvertidos, perguntas às partes e às testemunhas, provas a apresentar.', Users],
  ['contratos', 'Impacto nos contratos', 'Como o processo afeta a revisão contratual em curso.', FileSearch],
  ['providencias', 'Próximos passos', 'Prazos, citações a corrigir, provas e documentos a reunir.', CalendarClock],
]

/** Escopos de análise: quais peças da sala entram. */
export const analysisScopes: [string, string, string][] = [
  ['todas', 'Todas as peças', 'Toda a sala, na ordem dos autos.'],
  ['selecao', 'Peças escolhidas', 'Só as peças marcadas abaixo.'],
  ['desde_ultima_decisao', 'Desde a última decisão', 'A última peça de juízo e as que vieram depois.'],
]

export const origins: Record<string, {label: string; tone?: Tone}> = {
  citado: {label: 'Citado na peça'}, sucessor: {label: 'Vigente · substitui a revogada', tone: 'green'},
  precedente: {label: 'Precedente citado'}, regra: {label: 'Base de regra do contrato', tone: 'muted'},
  relacionado: {label: 'Relacionado · não citado na peça', tone: 'amber'},
}

export const levels: Record<string, {tone: Tone; label: string; accent: string}> = {
  alta: {tone: 'red', label: 'Atenção alta', accent: 'border-l-danger'},
  'média': {tone: 'amber', label: 'Atenção', accent: 'border-l-warn'},
  info: {tone: 'muted', label: 'Informação', accent: 'border-l-faint'},
}

// Espelham `PIECE_TYPES`, `SIDES` e `CLIENT_SIDES` do backend (`processes.py`).
export const pieceTypes = ['petição inicial', 'contestação', 'réplica', 'decisão interlocutória', 'sentença', 'acórdão',
  'recurso de apelação', 'agravo de instrumento', 'embargos de declaração', 'laudo pericial', 'ata de audiência',
  'prova documental', 'movimentação processual', 'outra']
export const sides: Side[] = ['Polo ativo', 'Polo passivo', 'Juízo', 'Perito', 'Terceiro']
export const clientSides: [string, string][] = [['', 'Não definido'], ['Polo ativo', 'Polo ativo'], ['Polo passivo', 'Polo passivo']]

// Espelham `AREAS`, `PHASES`, `RISKS` e `PHASE_HINTS` de `backend/app/processes.py`: mudança de um lado pede a do outro.
export const areas: [string, string][] = [['', 'Não informada'], ['cível', 'Cível'], ['consumidor', 'Consumidor'],
  ['empresarial', 'Empresarial'], ['trabalhista', 'Trabalhista'], ['tributário', 'Tributário'],
  ['administrativo', 'Administrativo'], ['penal', 'Penal'], ['outra', 'Outra']]
export const phases: [string, string, string][] = [
  ['', 'Não informada', ''],
  ['pré-processual', 'Pré-processual', 'Ainda não há processo distribuído.'],
  ['postulatória', 'Postulatória', 'Petição inicial, contestação e réplica.'],
  ['saneamento', 'Saneamento', 'Decisão saneadora, especificação de provas.'],
  ['instrutória', 'Instrutória', 'Produção de provas, perícia e audiência.'],
  ['decisória', 'Decisória', 'Sentença ou julgamento pendente.'],
  ['recursal', 'Recursal', 'Apelação, agravo ou embargos em andamento.'],
  ['cumprimento de sentença', 'Cumprimento de sentença', 'Cobrança do título judicial.'],
  ['execução', 'Execução', 'Penhora e atos de expropriação.'],
  ['encerrado', 'Encerrado', 'Trânsito em julgado ou baixa definitiva.'],
]
export const phaseLabel = (value: string) => phases.find(([id]) => id === value)?.[1] ?? value
export const risks: [string, string][] = [['provável', 'Provável'], ['possível', 'Possível'], ['remota', 'Remota']]

/** Papéis por polo, para a lista da ficha. "outro" abre um campo de texto. */
export const roleLists: Record<PartySide, string[]> = {
  'Polo ativo': ['autor', 'autora', 'requerente', 'exequente', 'reclamante', 'impetrante', 'apelante', 'outro'],
  'Polo passivo': ['réu', 'ré', 'requerido', 'requerida', 'executado', 'reclamado', 'impetrado', 'apelado', 'outro'],
}

/** Espelha `AUTHOR`, `JUDGE_PIECES` e `default_side` de `backend/app/processes.py`: polo que apresenta a peça. */
export function defaultSide(piece: string): Side | null {
  if (piece === 'contestação') return 'Polo passivo'
  if (piece === 'réplica' || piece === 'petição inicial') return 'Polo ativo'
  if (piece === 'decisão interlocutória' || piece === 'sentença' || piece === 'acórdão') return 'Juízo'
  if (piece === 'laudo pericial') return 'Perito'
  return null
}

const pieceHints: [RegExp, string][] = [
  [/inicial/, 'petição inicial'], [/contesta/, 'contestação'], [/replica/, 'réplica'], [/decis/, 'decisão interlocutória'],
  [/sentenc/, 'sentença'], [/acord/, 'acórdão'], [/laudo|pericia/, 'laudo pericial'], [/\bata\b|audiencia/, 'ata de audiência'],
  [/apela/, 'recurso de apelação'], [/agravo/, 'agravo de instrumento'], [/embargos/, 'embargos de declaração'],
]
/** Palpite do tipo pelo nome do arquivo. Sem palpite, "outra". O usuário confirma na revisão. */
export function guessPiece(filename: string) {
  const name = filename.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
  return pieceHints.find(([pattern]) => pattern.test(name))?.[1] ?? 'outra'
}

/** Prazos sugeridos no assistente. A contagem é feita pelo servidor (`GET /api/prazos`). */
export const deadlinePresets: {label: string; amount: number; basis: string}[] = [
  {label: 'Contestação', amount: 15, basis: 'CPC, art. 335'},
  {label: 'Réplica', amount: 15, basis: 'CPC, arts. 350 e 351'},
  {label: 'Apelação ou contrarrazões', amount: 15, basis: 'CPC, art. 1.003, § 5º'},
  {label: 'Embargos de declaração', amount: 5, basis: 'CPC, art. 1.023'},
  {label: 'Manifestação sem prazo fixado', amount: 5, basis: 'CPC, art. 218, § 3º'},
  {label: 'Outro', amount: 0, basis: ''},
]
export const doubleTermNotice = 'Prazo em dobro (Fazenda Pública, Ministério Público, Defensoria: CPC, arts. 180, 183 e 186; ' +
  'litisconsortes com advogados de escritórios diferentes, só em autos físicos: art. 229) não é aplicado automaticamente. ' +
  'Ajuste a quantidade.'
export const verdictTone: Record<string, Tone> = {'compatível': 'green', 'contraditório': 'red', 'sem evidência': 'amber'}
export const checkTone: Record<string, [Tone, string]> = {
  falha: ['red', 'falha'], atencao: ['amber', 'atenção'], ok: ['green', 'ok'], 'não verificável': ['muted', 'não verificável'],
}
export const checkOrder: Record<string, number> = {falha: 0, atencao: 1, 'não verificável': 2, ok: 3}
export const lawState = (status: string) => /revogad|não localizad|cancelad/.test(status) ? 'bad'
  : /não conferid|não reconhecid/.test(status) ? 'warn' : ''

export const graphTypes: Record<string, string> = {
  Organization: 'Organização', Department: 'Área', Person: 'Pessoa', Supplier: 'Fornecedor',
  Contract: 'Contrato', ContractVersion: 'Versão contratual', Clause: 'Cláusula', Policy: 'Política',
  PolicyVersion: 'Versão de política', Rule: 'Regra', LegalNorm: 'Norma', Document: 'Documento',
  Evidence: 'Evidência', Approval: 'Aprovação', Exception: 'Exceção', Risk: 'Risco',
  Obligation: 'Pendência', Review: 'Revisão', Decision: 'Decisão', Conversation: 'Conversa', Email: 'E-mail',
  LegalCase: 'Processo judicial',
}

export const graphRelations: Record<string, string> = {
  CONTRACT_HAS_CLAUSE: 'Tem cláusula', CONTRACT_HAS_VERSION: 'Tem versão contratual',
  CONTRACT_WITH_SUPPLIER: 'Fornecedor do contrato', CONTRACT_REQUESTED_BY: 'Solicitado por',
  CONTRACT_GOVERNED_BY: 'Política aplicável', POLICY_HAS_VERSION: 'Tem versão de política',
  POLICY_HAS_RULE: 'Regra da política', POLICY_SUPERSEDES: 'Substitui', RULE_APPLIES_TO: 'Regra aplicável',
  CLAUSE_VIOLATES_RULE: 'Viola regra', CLAUSE_SATISFIES_RULE: 'Atende à regra',
  DOCUMENT_MENTIONS: 'Menção no documento', DOCUMENT_SUPPORTS: 'Fonte de evidência',
  EXCEPTION_APPROVED_BY: 'Exceção aprovada por', EXCEPTION_APPLIES_TO: 'Escopo da autorização',
  APPROVAL_REQUIRED_FROM: 'Aprovação exigida de', DECISION_BASED_ON: 'Decisão baseada em',
  CONTRACT_REQUIRES_OBLIGATION: 'Exige cumprimento de', CONTRACT_SUBJECT_TO_NORM: 'Sujeito à norma',
  REVIEW_IDENTIFIES_RISK: 'Identifica risco', RISK_SUPPORTED_BY_EVIDENCE: 'Risco sustentado por',
  VERSION_HAS_CLAUSE: 'Cláusula da versão', EXCEPTION_AUTHORIZES_RULE: 'Exceção à regra',
  APPROVAL_APPLIES_TO: 'Escopo da aprovação', APPROVAL_RECORDED_BY: 'Aprovação registrada por',
  PERSON_IN_DEPARTMENT: 'Integra a área', ORGANIZATION_HAS_DEPARTMENT: 'Área da organização',
  CONTRACT_HAS_REVIEW: 'Tem revisão', DOCUMENT_CITES_NORM: 'Cita a norma', NORM_FULL_TEXT: 'Texto integral no acervo',
  NORM_CITES_NORM: 'Cita a norma', NORM_AMENDS_NORM: 'Altera (no todo ou em parte)', NORM_REVOKES_NORM: 'Revoga (no todo ou em parte)',
  RULE_BASED_ON_NORM: 'Fundamento legal', NORM_HAS_ARTICLE: 'Dispositivo', CASE_CITES_NORM: 'Processo cita a norma',
  CASE_CITES_PRECEDENT: 'Processo cita o precedente', CASE_INVOLVES_PARTY: 'Parte no processo',
  CASE_RELATES_TO_CONTRACT: 'Processo relacionado ao contrato',
}

/** Cores dos nós no grafo, ajustadas para fundo claro. */
export const palette: Record<string, string> = {
  Contract: '#1f3a5f', ContractVersion: '#3d5d86', Policy: '#6b4fb0', PolicyVersion: '#6b4fb0', Rule: '#7c5cc4',
  Clause: '#7b8794', Document: '#5f6b7a', Evidence: '#8794a6', Email: '#0f7f76', Conversation: '#0f7f76',
  Supplier: '#0b7a70', Person: '#2f7d4f', Department: '#2f7d4f', Approval: '#2f7d4f',
  Risk: '#b42318', Exception: '#a86312', Obligation: '#a86312', Review: '#4a58c9', LegalNorm: '#97700f',
  LegalCase: '#b3471f',
}
