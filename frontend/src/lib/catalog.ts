import {
  Activity, BookOpen, CalendarClock, ClipboardCheck, Database, FileSearch, FileText, Gavel, LayoutDashboard,
  Network, Scale, Search, Settings, ShieldCheck, TestTube2, TriangleAlert, Zap, type LucideIcon,
} from 'lucide-react'
import type { Tone } from './types'

export const MAIN = 'CTR-2026-042'

export const pages = [
  ['overview', 'Início', LayoutDashboard], ['contracts', 'Contratos', FileText],
  ['review', 'Revisão jurídica', ClipboardCheck], ['processes', 'Processos judiciais', Gavel], ['knowledge', 'Documentos', Database],
  ['graph', 'Grafo de conhecimento', Network], ['policies', 'Políticas e regras', BookOpen],
  ['decisions', 'Decisões e exceções', Scale], ['impact', 'Análise de impacto', Zap],
  ['context', 'Consultas', Search], ['audit', 'Auditoria', Activity],
  ['evaluation', 'Avaliação do sistema', TestTube2], ['settings', 'Configurações', Settings],
] as const satisfies readonly (readonly [string, string, LucideIcon])[]

export const pageEyebrow: Record<string, string> = {
  overview: 'Painel', contracts: 'Contratos', review: 'Revisão jurídica', processes: 'Acervo e análise',
  knowledge: 'Acervo e regras', policies: 'Acervo e regras', graph: 'Acervo e regras',
  decisions: 'Governança', impact: 'Governança', context: 'Pesquisa', audit: 'Operação',
  evaluation: 'Operação', settings: 'Operação',
}

/** Menu lateral: seções sempre visíveis, na ordem do trabalho (fazer, decidir, consultar, operar). */
export const navSections = [
  {name: 'Trabalho', pages: ['overview', 'contracts', 'processes', 'context']},
  {name: 'Governança', pages: ['decisions', 'impact', 'policies']},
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
  ['acusacao', 'Polo ativo', 'Argumentos do polo ativo e fragilidades da outra parte.', Gavel],
  ['defesa', 'Polo passivo', 'Teses do polo passivo e fragilidades das alegações do autor.', ShieldCheck],
  ['contratos', 'Impacto nos contratos', 'Como o processo afeta a revisão contratual em curso.', FileSearch],
  ['providencias', 'Próximos passos', 'Prazos, citações a corrigir, provas e documentos a reunir.', CalendarClock],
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
