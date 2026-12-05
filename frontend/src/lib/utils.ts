import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export type Row = Record<string, any>

export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs))
export const money = (value: number) => new Intl.NumberFormat('pt-BR', {style:'currency',currency:'BRL',maximumFractionDigits:0}).format(value)
export const day = (v?: string) => v ? v.split('-').reverse().join('/') : '—'
export const count = (value?: number) => (value || 0).toLocaleString('pt-BR')
export const percent = (value?: number | null) => value == null ? '—' : new Intl.NumberFormat('pt-BR', {style:'percent', maximumFractionDigits:0}).format(value)
export const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join('').toUpperCase()
export const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
/** Espelha a regra do backend: só documentos importados (UP-) ou peças de processo podem sair do acervo. */
export const removable = (doc: Row) => String(doc.id || '').startsWith('UP-') || Boolean(doc.metadata?.process)
