import { roleLists } from './catalog'
import type { PartySide } from './types'
import type { Row } from './utils'

/** Ficha do processo no formulário: máscaras, validação imediata e conversão de/para a API. O servidor valida de
 * novo tudo o que vai para ele; aqui só se dá retorno antes de enviar. */

export const digits = (value: string) => value.replace(/\D/g, '')

/** NNNNNNN-DD.AAAA.J.TR.OOOO, aceitando colar com ou sem pontuação. */
export function maskCnj(value: string) {
  const d = digits(value).slice(0, 20)
  const groups = [d.slice(0, 7), d.slice(7, 9), d.slice(9, 13), d.slice(13, 14), d.slice(14, 16), d.slice(16, 20)]
  const separators = ['', '-', '.', '.', '.', '.']
  return groups.map((group, i) => group ? separators[i] + group : '').join('')
}

/** CPF enquanto há até 11 dígitos; CNPJ a partir do 12º. */
export function maskDoc(value: string) {
  const d = digits(value).slice(0, 14)
  if (d.length <= 11) {
    const [a, b, c, e] = [d.slice(0, 3), d.slice(3, 6), d.slice(6, 9), d.slice(9, 11)]
    return a + (b ? '.' + b : '') + (c ? '.' + c : '') + (e ? '-' + e : '')
  }
  const [a, b, c, e, f] = [d.slice(0, 2), d.slice(2, 5), d.slice(5, 8), d.slice(8, 12), d.slice(12, 14)]
  return a + (b ? '.' + b : '') + (c ? '.' + c : '') + (e ? '/' + e : '') + (f ? '-' + f : '')
}

/** CPF mascarado para exibição: `***.456.789-**`. O número inteiro nunca vai para a tela. */
export const maskedCpf = (cpf: string) => `***.${cpf.slice(3, 6)}.${cpf.slice(6, 9)}-**`

function checkDigit(d: string, weights: number[]) {
  const sum = weights.reduce((total, weight, i) => total + weight * Number(d[i]), 0)
  const rest = sum % 11
  return rest < 2 ? 0 : 11 - rest
}
export function validCpf(d: string) {
  if (!/^\d{11}$/.test(d) || /^(\d)\1{10}$/.test(d)) return false
  return checkDigit(d, [10, 9, 8, 7, 6, 5, 4, 3, 2]) === Number(d[9])
    && checkDigit(d, [11, 10, 9, 8, 7, 6, 5, 4, 3, 2]) === Number(d[10])
}
export function validCnpj(d: string) {
  if (!/^\d{14}$/.test(d) || /^(\d)\1{13}$/.test(d)) return false
  return checkDigit(d, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]) === Number(d[12])
    && checkDigit(d, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]) === Number(d[13])
}
/** Mensagem para o documento quando já tem 11 ou 14 dígitos e o dígito verificador está errado. Incompleto não erra. */
export function docError(value: string) {
  const d = digits(value)
  if (d.length === 11 && !validCpf(d)) return 'CPF com dígito verificador inválido.'
  if (d.length === 14 && !validCnpj(d)) return 'CNPJ com dígito verificador inválido.'
  return ''
}

/** Valor digitado em centavos: "125000" vira "1.250,00". Vazio enquanto não há dígito. */
export function maskMoney(value: string) {
  const d = digits(value).replace(/^0+(?=\d)/, '')
  if (!d) return ''
  return (Number(d) / 100).toLocaleString('pt-BR', {minimumFractionDigits: 2, maximumFractionDigits: 2})
}
export const moneyValue = (masked: string) => masked ? Number(masked.replace(/\./g, '').replace(',', '.')) : null
export const moneyText = (value: number | null | undefined) => value == null ? '' : maskMoney(String(Math.round(value * 100)))

/** Texto sem espaços nas pontas; vazio vira null, como no servidor. */
export const text = (value: string) => value.trim() || null

export type PartyDraft = {key: string; id?: string; name: string; side: PartySide; roleChoice: string; roleText: string;
  doc: string; client: boolean; counsel: string}

let sequence = 0
export const newKey = () => 'k' + (++sequence)

export function newParty(side: PartySide, client = false): PartyDraft {
  return {key: newKey(), name: '', side, roleChoice: '', roleText: '', doc: '', client, counsel: ''}
}

export function partyFromServer(item: Row): PartyDraft {
  const role: string = item.role || ''
  const known = roleLists[item.side as PartySide]?.includes(role) ?? false
  return {key: newKey(), id: item.id, name: item.name, side: item.side, roleChoice: role ? (known ? role : 'outro') : '',
    roleText: known ? '' : role, doc: maskDoc(item.doc || ''), client: Boolean(item.client), counsel: item.counsel || ''}
}

export function partyPayload(p: PartyDraft): Row {
  const role = p.roleChoice === 'outro' ? p.roleText.trim() : p.roleChoice
  return {...(p.id ? {id: p.id} : {}), name: p.name.trim(), side: p.side, role: role || null, doc: digits(p.doc) || null,
    client: p.client, counsel: text(p.counsel)}
}

/** Campos da ficha que podem vir da consulta ao DataJud. Quem edita o campo tira a origem DataJud dele. */
export type DatajudField = 'classe' | 'courtUnit' | 'filed' | 'subjects'
export type ProfileDraft = {
  classe: string; courtUnit: string; filed: string; subjects: string[]; secret: boolean
  area: string; phase: string; value: string; objective: string; objectiveAi: boolean
  risk: string; provision: string; contracts: string[]; members: string[]; owner: string
  datajud: Partial<Record<DatajudField, true>>
}

export const emptyProfile = (creator: string): ProfileDraft => ({classe: '', courtUnit: '', filed: '', subjects: [],
  secret: false, area: '', phase: '', value: '', objective: '', objectiveAi: true, risk: '', provision: '', contracts: [],
  members: [creator], owner: creator, datajud: {}})

/** Aplica uma mudança e tira a origem DataJud dos campos alterados. */
export function withProfile(draft: ProfileDraft, patch: Partial<ProfileDraft>): ProfileDraft {
  const datajud = {...draft.datajud}
  for (const key of Object.keys(patch) as DatajudField[]) delete datajud[key]
  return {...draft, ...patch, datajud}
}

export function profileFromServer(item: Row): ProfileDraft {
  const p: Row = item.profile || {}
  const origin: Row = p.sources || {}
  const datajud: Partial<Record<DatajudField, true>> = {}
  if (origin.classe === 'datajud') datajud.classe = true
  if (origin.court_unit === 'datajud') datajud.courtUnit = true
  if (origin.filed === 'datajud') datajud.filed = true
  if (origin.subjects === 'datajud') datajud.subjects = true
  return {classe: p.classe || '', courtUnit: p.court_unit || '', filed: p.filed || '', subjects: p.subjects || [],
    secret: Boolean(item.secret), area: p.area || '', phase: p.phase || '', value: moneyText(p.value),
    objective: p.objective || '', objectiveAi: p.objective_ai !== false, risk: p.risk || '', provision: moneyText(p.provision),
    contracts: p.contracts || [], members: item.members || [], owner: p.owner || '', datajud}
}

/** Parte do caso no formato da API. A origem DataJud vai só nos campos que a consulta preencheu. */
export function profilePayload(d: ProfileDraft): Row {
  const sources: Record<string, string> = {}
  if (d.datajud.classe && d.classe) sources.classe = 'datajud'
  if (d.datajud.courtUnit && d.courtUnit) sources.court_unit = 'datajud'
  if (d.datajud.filed && d.filed) sources.filed = 'datajud'
  if (d.datajud.subjects && d.subjects.length) sources.subjects = 'datajud'
  return {area: d.area || null, phase: d.phase || null, court_unit: text(d.courtUnit), classe: text(d.classe),
    subjects: d.subjects, filed: d.filed || null, value: moneyValue(d.value), objective: text(d.objective),
    objective_ai: d.objectiveAi, risk: d.risk || null, provision: d.risk ? moneyValue(d.provision) : null,
    contracts: d.contracts, owner: d.owner || null, sources}
}

/** Título automático, igual ao do servidor (`auto_title`): clientes × contrários. */
export function autoTitle(parties: PartyDraft[], number: string | null) {
  const clients = parties.filter(p => p.client && p.name.trim()).map(p => p.name.trim())
  const adverse = parties.filter(p => !p.client && p.name.trim()).map(p => p.name.trim())
  if (clients.length && adverse.length) return `${clients.join(' e ')} × ${adverse.join(' e ')}`
  if (clients.length || adverse.length) return (clients.length ? clients : adverse).join(' e ')
  return number ? `Processo ${number}` : 'Processo sem número CNJ'
}
