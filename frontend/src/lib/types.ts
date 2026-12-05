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
