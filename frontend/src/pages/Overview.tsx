import { useState, type ReactNode } from 'react'
import { ArrowRight, CalendarClock, ClipboardCheck, ListChecks, TriangleAlert } from 'lucide-react'
import { MAIN } from '../lib/catalog'
import { cn, money, plural, type Row } from '../lib/utils'
import { useDataState } from '../lib/api'
import type { AgendaItem, RoomListRow } from '../lib/types'
import type { RoomTab } from './processes'
import { Badge, Button, Card, PageHeader, Segmented, Skeleton } from '../components/ui'

type Band = AgendaItem['band']
type AgendaData = {items: AgendaItem[]; counts: Partial<Record<Band, number>>}

const rowClass = 'group flex w-full items-center justify-between gap-4 px-5 py-4 text-left transition-colors hover:bg-sunk/70'
const Count = ({n}: {n: number}) => <span className="rounded-md bg-sunk px-1.5 text-xs font-medium text-mute tabular-nums ring-1 ring-line">{n}</span>
const Empty = ({children}: {children: ReactNode}) => <p className="px-5 py-10 text-center text-sm text-mute">{children}</p>
const RowsSkeleton = () => <div className="space-y-3 p-5"><Skeleton className="h-14 rounded-xl"/><Skeleton className="h-14 rounded-xl"/></div>

/** Faixas do Início: só prazos que pedem ação agora. Ordem e contagem vêm de `GET /api/agenda` (`tasks.agenda`). */
const urgentBands: [Band, string][] = [['vencidas', 'Vencidas'], ['hoje', 'Hoje'], ['proximos', 'Próximos 5 dias úteis']]
const DEADLINE_LIMIT = 8
/** Códigos de `processes.pendencias` (backend), do mais grave ao menos grave. O primeiro item de cada sala decide a posição. */
const PENDENCIA_ORDER = ['prazo_vencido', 'peca_nao_conferida', 'tese_sem_resposta', 'propostas', 'consistencia_desatualizada', 'ficha_incompleta']
const PENDENCIA_LIMIT = 8
const gravidade = (code: string) => PENDENCIA_ORDER.indexOf(code) < 0 ? PENDENCIA_ORDER.length : PENDENCIA_ORDER.indexOf(code)
const somaContagens = (room: RoomListRow) => room.pendencias.reduce((total, item) => total + item.count, 0)
const agendaEmpty: AgendaData = {items: [], counts: {}}
/** AAAA-MM-DD vira dd/mm. Sem vencimento, traço. */
const shortDay = (iso: string | null) => iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}` : '—'

export function Overview({contract, revision, open, openProcess, nav}: {contract: Row; revision: number; open: () => void;
  openProcess: (id: string, tab?: RoomTab) => void; nav: (page: string) => void}) {
  const version = contract.version
  const agenda = useDataState<AgendaData>('/agenda?mine=false', agendaEmpty, revision)
  const contracts = useDataState<Row[]>('/contracts', [], revision)
  const processes = useDataState<RoomListRow[]>('/processes', [], revision)
  const inReview = contracts.data.filter(c => c.status === 'em revisão')
  const flagged = processes.data.filter(r => (r.alerts?.alta || 0) > 0).sort((a, b) => (b.alerts?.alta || 0) - (a.alerts?.alta || 0))
  const pending = processes.data.filter(r => r.pendencias.length > 0)
    .sort((a, b) => gravidade(a.pendencias[0].code) - gravidade(b.pendencias[0].code) || somaContagens(b) - somaContagens(a))
  const pendingShown = pending.slice(0, PENDENCIA_LIMIT)
  const urgent = agenda.data.items.filter(item => urgentBands.some(([band]) => band === item.band))
  const shown = urgent.slice(0, DEADLINE_LIMIT)
  const urgentTotal = urgentBands.reduce((total, [band]) => total + (agenda.data.counts[band] ?? 0), 0)
  // Com falha, o aviso global de carregamento (App) já aparece: não mostra "nenhum prazo" por engano.
  const agendaLoaded = agenda.ready && !agenda.error
  return <div className="space-y-8">
    <PageHeader eyebrow="Escritório" title="Início" description="Prazos e salas que pedem atenção primeiro." />
    <div className="grid gap-5 lg:grid-cols-2">
      <Card title="Prazos" icon={<CalendarClock size={16}/>} extra={<span className="flex items-center gap-3">
        {agendaLoaded && <Count n={urgentTotal}/>}
        <button type="button" onClick={() => nav('agenda')}
          className="text-sm font-medium text-brand hover:underline underline-offset-4">Ver agenda</button>
      </span>}>
        {!agenda.ready ? <RowsSkeleton/> : agenda.error ? <Empty>Não foi possível carregar os prazos.</Empty> : shown.length ? <div className="pb-2">
          {urgentBands.map(([band, title]) => {
            const rows = shown.filter(item => item.band === band)
            if (!rows.length) return null
            return <section key={band}>
              <h3 className="flex items-center justify-between gap-3 px-5 pt-4 pb-2 text-[11px] font-semibold tracking-[.16em] text-mute uppercase">
                {title}<Count n={agenda.data.counts[band] ?? rows.length}/></h3>
              <ul className="divide-y divide-line">
                {rows.map(item => <li key={item.id}>
                  <button type="button" onClick={() => openProcess(item.process)} className={rowClass}>
                    <span className="min-w-0">
                      <span className="block truncate text-sm font-medium text-ink">{item.title}</span>
                      <span className="mt-0.5 block truncate text-xs text-mute">{item.process_number || item.process_title || 'Sala sem número'}</span>
                    </span>
                    <span className={cn('shrink-0 font-mono text-[13px] tabular-nums', item.overdue ? 'font-semibold text-danger' : item.soon ? 'text-warn' : 'text-ink-2')}>
                      {shortDay(item.due)}</span>
                  </button>
                </li>)}
              </ul>
            </section>
          })}
        </div> : <Empty>{agenda.data.items.length ? 'Nenhum prazo vencido ou nos próximos 5 dias úteis.' : 'Nenhum prazo aberto nas suas salas.'}</Empty>}
      </Card>

      <Card title="Pendências" icon={<ListChecks size={16}/>} extra={processes.ready && <Count n={pending.length}/>}>
        {!processes.ready ? <RowsSkeleton/> : pending.length ? <ul className="divide-y divide-line">
          {pendingShown.map(r => <li key={r.id} className="space-y-2.5 px-5 py-4">
            <p className="truncate text-sm font-medium text-ink">{r.title}</p>
            <div className="flex flex-wrap gap-2">
              {r.pendencias.map(item => <button key={item.code} type="button" onClick={() => openProcess(r.id, item.tab as RoomTab)}
                className="inline-flex items-center gap-2 rounded-lg px-2.5 py-1 text-xs font-medium text-ink-2 ring-1 ring-line transition-colors hover:bg-sunk hover:text-brand">
                {item.label}<Count n={item.count}/></button>)}
            </div>
          </li>)}
        </ul> : <Empty>Sem pendências</Empty>}
      </Card>

      <Card title="Salas com alerta alto" icon={<TriangleAlert size={16}/>} extra={processes.ready && <Count n={flagged.length}/>}>
        {!processes.ready ? <RowsSkeleton/> : flagged.length ? <ul className="divide-y divide-line">
          {flagged.map(r => <li key={r.id}>
            <button type="button" onClick={() => openProcess(r.id)} className={rowClass}>
              <span className="min-w-0">
                <span className="block font-mono text-[13px] break-words text-ink">{r.number || r.title}</span>
                <span className="mt-0.5 block truncate text-sm text-mute">{[r.classe, r.court].filter(Boolean).join(' · ')}</span>
              </span>
              <span className="flex shrink-0 items-center gap-3">
                <Badge tone="red">{plural(r.alerts?.alta || 0, 'alerta alto', 'alertas altos')}</Badge>
                <ArrowRight size={16} aria-hidden="true" className="text-faint transition-all group-hover:translate-x-0.5 group-hover:text-brand"/>
              </span>
            </button>
          </li>)}
        </ul> : <Empty>Nenhuma sala com alerta alto.</Empty>}
      </Card>
    </div>

    <Card title="Demonstração: contratos" icon={<ClipboardCheck size={16}/>}>
      <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
        <p className="min-w-0 text-sm text-mute">
          <span className="font-mono text-xs text-ink-2">{MAIN}{version && ' · Versão ' + version.number}</span>
          {contracts.ready && <> · {plural(inReview.length, 'contrato em revisão', 'contratos em revisão')}</>}
        </p>
        <Button size="sm" onClick={open}>Abrir revisão</Button>
      </div>
    </Card>
  </div>
}

export function Contracts({revision, open}: {revision: number; open: (id: string) => void}) {
  const {data: rows, ready} = useDataState<Row[]>('/contracts', [], revision)
  const [filter, setFilter] = useState('todos')
  const count = (status: string) => rows.filter(c => c.status === status).length
  const shown = filter === 'todos' ? rows : rows.filter(c => c.status === filter)
  return <div className="space-y-8">
    <PageHeader eyebrow="Contratos" title="Contratos" description="Contratos em revisão e já formalizados.">
      <Segmented label="Filtrar por estado" value={filter} onChange={setFilter} options={[
        ['todos', 'Todos', rows.length], ['em revisão', 'Em revisão', count('em revisão')],
        ['assinado', 'Assinados', count('assinado')], ['encerrado', 'Encerrados', count('encerrado')]]}/>
    </PageHeader>
    <Card>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] border-collapse text-left text-sm">
          <thead><tr>{['Contrato', 'Fornecedor', 'Valor', 'Multa', 'Estado', ''].map((h, i) => <th key={i}
            className="border-b border-line bg-sunk px-4 py-2.5 text-[11px] font-semibold tracking-wider whitespace-nowrap text-mute uppercase first:rounded-tl-2xl first:pl-5 last:pr-5">{h}</th>)}</tr></thead>
          <tbody>{shown.map(c => <tr key={c.id} className="transition-colors last:[&>td]:border-0 hover:bg-sunk/70">
            <td className="px-4 py-3.5 pl-5 font-mono text-[13px] text-ink">{c.id}</td>
            <td className="px-4 py-3.5 font-medium text-ink">{c.supplier}</td>
            <td className="px-4 py-3.5 text-ink-2 tabular-nums">{money(c.value)}</td>
            <td className="px-4 py-3.5 text-ink-2 tabular-nums">{c.penalty}%</td>
            <td className="px-4 py-3.5"><Badge>{c.ready ? 'Apto para formalização' : c.status}</Badge></td>
            <td className="px-4 py-3.5 pr-5 text-right">
              <button type="button" onClick={() => open(c.id)} className="cursor-pointer text-sm font-medium text-brand hover:underline underline-offset-4">
                {c.status === 'em revisão' ? 'Abrir revisão' : 'Abrir contrato'}</button>
            </td>
          </tr>)}</tbody>
        </table>
        {!ready && <div className="space-y-3 p-5"><Skeleton className="h-12 rounded-xl"/><Skeleton className="h-12 rounded-xl"/><Skeleton className="h-12 rounded-xl"/></div>}
        {ready && !shown.length && <p className="px-5 py-10 text-center text-sm text-mute">Nenhum registro encontrado.</p>}
      </div>
    </Card>
  </div>
}
