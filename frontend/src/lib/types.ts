import type { ReactNode } from 'react'
import type { Row } from './utils'

export type DocLink = (id: string, label?: string, section?: string) => ReactNode
export type Tone = 'red' | 'amber' | 'green' | 'muted' | 'brand'
export type SourceDoc = {id: string; title: string; status?: string; ref?: {id: string; section?: string | null}}
export type Analysis = {loading?: boolean; result?: Row; error?: string}
export type ChatAnswer = {answer: string; provider: string; contract: string; documents: (SourceDoc & {status: string})[]}
export type GraphStep = {id: string; label: string; type: string; reverse: boolean}
export type RetrievedContext = {
  label: string
  documents: (ChatAnswer['documents'][number] & {steps: GraphStep[]; selection_reasons: string[]})[]
  payload: {question: string; reference_date: string; sources: Record<string, {title: string; status: string; text: string}>}
}
export type ChatTurn = {question: string; answer?: ChatAnswer; error?: string; context?: RetrievedContext}
export type QueryEvent = ({type: 'context'} & RetrievedContext) | {type: 'answer'; answer: ChatAnswer} | {type: 'error'; message: string}
export type GraphEntity = {id: string; label: string; type: string; document?: string; corpus?: boolean; tipo?: string; data?: string
  ementa?: string; fonte?: string; situacao?: string; revogada?: boolean; in_degree?: number; out_degree?: number}
export type GraphRelation = {id: string; source: string; target: string; type: string; document?: string; section?: string; count?: number}
export type GraphData = {nodes: GraphEntity[]; edges: GraphRelation[]; paths: Record<string, string[]>
  limits?: Record<string, {shown: number; total: number}>}

export type Side = 'Polo ativo' | 'Polo passivo' | 'Juízo' | 'Perito' | 'Terceiro'
export type PartySide = 'Polo ativo' | 'Polo passivo'
/** Situação da sala calculada pelo servidor (`processes.situation`): nada disto é calculado no cliente. */
export type Situation = {phase: string | null; phase_hint: {phase: string; reason: string} | null
  next_task: {id: string; title: string; due: string; overdue: boolean; soon: boolean; business_days: number} | null
  last_event: {date: string; text: string; source: string; document: string | null} | null
  theses: Record<Column, number> | null; proposals: {tasks: number; arguments: number}}
export type Readiness = {done: number; total: number; items: {key: string; label: string; done: boolean}[]}
/** Pendência da sala (`processes.pendencias`, sem IA): `tab` é a aba da sala que a resolve; `ids` lista os registros envolvidos. */
export type Pendencia = {code: string; label: string; count: number; tab: string; ids: string[]}
/** Foco da fase (`processes.focus`): abas na ordem de importância, pendências que saem do Painel e a orientação. */
export type Focus = {phase: string | null; headline: string; tabs: string[]; hide: string[]}
export type CaseDocument = {id: string; title: string; piece: string; side: Side | null; filed: string | null
  format: string; pages: number | null; chars: number; alerts: number; synthetic?: boolean; reviewed: boolean
  summary?: {answer: string; date: string} | null}
export type Room = Row & {id: string; number: string | null; title: string; court: string | null
  client: {side: 'Polo ativo' | 'Polo passivo' | null; party: string | null}; secret: boolean
  members: string[]; documents: string[]; case_documents: CaseDocument[]; consistency_outdated?: boolean; pendencias: Pendencia[]}
/** Linha da lista de salas (`GET /api/processes`): `pendencias` vem resumido, sem `ids`, do mais grave ao menos grave. */
export type RoomListRow = Row & {id: string; pendencias: Omit<Pendencia, 'ids'>[]}
export type Run = (path: string, payload: object | FormData, label: string, method?: 'DELETE' | 'PATCH' | 'PUT')
  => Promise<Row | undefined>

export type Kind = 'fato' | 'direito' | 'preliminar'
export type Ruling = {document: string; section: string | null; result: 'acolhida' | 'rejeitada' | 'prejudicada'}
export type ArgumentLaw = {id?: string; norma: string; artigo: string | null; status: string}
export type Argument = {id: string; text: string; side: Side; kind: Kind; document: string; section: string | null
  premises: string[]; citations: string[]; status: string; confirmed: boolean; origin: string; rebuts: string[]
  evidence: {document: string; section: string; excerpt: string}[]; law: ArgumentLaw[]
  ruled: Ruling | null; ruling_proposal: Ruling | null}
export type Column = 'favor' | 'contra' | 'sem_resposta' | 'em_disputa'
export type Board = {client: Side | null; columns: Record<Column, {argument: Argument; reasons: string[]}[]> | null
  by_side: Record<string, Argument[]>; proposals: Argument[]; notice: string | null}

export type TaskStatus = 'proposta' | 'aberta' | 'concluída' | 'cancelada'
export type Task = {id: string; title: string; kind: 'prazo' | 'tarefa'; status: TaskStatus; start: string | null
  amount: number | null; unit: 'dias úteis' | 'dias corridos' | null; due: string | null
  computed: {regra: string; vencimento: string; feriados_excluidos: string[]; dias_em_recesso: number} | null
  origin: {type: 'movimento' | 'argumento' | 'decisão' | 'manual'; ref: string | null}
  owner: string | null; overdue: boolean; soon: boolean; created: string; actor: string}
export type Note = {id: string; text: string; document: string | null; section: string | null; argument: string | null
  ai: boolean; actor: string; date: string}
/** Item da agenda do escritório (`GET /api/agenda`): tarefa aberta com a sala e a faixa calculadas pelo servidor. */
export type AgendaItem = Task & {process: string; process_number: string | null; process_title: string | null
  band: 'vencidas' | 'hoje' | 'proximos' | 'depois' | 'sem_vencimento'}

/** Dossiê da audiência (`POST /processes/{id}/hearing/prep`, simulador fase 1): montado sem IA e sem gravação. */
export type HearingWeakness = {code: string; label: string; detail: string}
/** `kind` é null na tese em rascunho (`id` `RASCUNHO`, `status` `rascunho`), que não está no quadro. */
export type HearingThesis = Omit<Pick<Argument, 'id' | 'side' | 'kind' | 'text' | 'premises' | 'citations' | 'law' | 'evidence'
  | 'rebuts' | 'ruled' | 'status'>, 'kind'> & {kind: Argument['kind'] | null}
export type HearingDossier = {client: PartySide; adversary: PartySide
  pieces: {id: string; piece: string; side: Side | null; date: string | null; ordem: number; title: string}[]
  missing: string[]; controversies: {texto: string; document: string}[]
  theses: HearingThesis[]; opposing: HearingThesis[]; weaknesses: Record<string, HearingWeakness[]>}

/** Passo da simulação (`docs/specs/simulador-audiencia.md`, seção 5): lista, ou `indisponivel` se o modelo não respondeu. */
export type HearingStep<T> = T[] | {status: 'indisponivel'}
/** Item sem fonte válida nas peças. `passo` diz de que etapa veio; o texto está em `texto` ou, no roteiro, em `tema`. */
export type HearingLoose = {passo: string; fontes: string[]; texto?: string; tema?: string; pontos?: string[]}
export type HearingScript = {tema: string; pontos: string[]; teses: string[]; fontes: string[]}
export type HearingClaim = {texto: string; fontes: string[]}
export type HearingAnswer = {contra: string; texto: string; fontes: string[]}
export type HearingQuestion = {para: PartySide; texto: string; motivo: string; fontes: string[]}
/** Simulação gravada (`GET /processes/{id}/hearing/simulations/{sim}`, simulador fase 2). */
/** `rascunho` é o texto da tese em rascunho da simulação, ou null (simulações antigas podem não ter o campo). */
export type HearingSimulation = {id: string; process: string; theses: string[]; rascunho?: string | null; client: PartySide
  date: string; outdated?: boolean
  provider: string | null; model: string | null; dossier: HearingDossier
  result: {status: 'generated' | 'unavailable'; roteiro: HearingStep<HearingScript>; temas_sem_prova: HearingStep<HearingClaim>
    por_tese: Record<string, {contra_argumentos: HearingStep<HearingClaim>; respostas: HearingStep<HearingAnswer>
      lacunas: HearingStep<{texto: string}>; perguntas: HearingStep<HearingQuestion>; pontos_fracos: HearingStep<HearingClaim>
      sem_fonte: HearingLoose[]}>
    sem_fonte: HearingLoose[]}}
/** Resultado do modo treino (`POST .../hearing/simulations/{sim}/treino`, simulador fase 4): lacunas da resposta do
 * advogado a uma pergunta. `unavailable` quando o modelo não respondeu. A resposta do advogado não volta. */
export type HearingTraining = {status: 'generated' | 'unavailable'; lacunas: HearingClaim[]; sem_fonte: HearingLoose[]}
