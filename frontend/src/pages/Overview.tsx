import { useState, type ReactNode } from 'react'
import { ArrowRight, ClipboardCheck, Gavel, Search, TriangleAlert, Zap, type LucideIcon } from 'lucide-react'
import { MAIN } from '../lib/catalog'
import { money, plural, type Row } from '../lib/utils'
import { useDataState } from '../lib/api'
import { Badge, Card, PageHeader, Segmented, Skeleton } from '../components/ui'

const alertsOf = (r: Row) => (r.alerts?.alta || 0) + (r.alerts?.['média'] || 0)
const rowClass = 'group flex w-full items-center justify-between gap-4 px-5 py-4 text-left transition-colors hover:bg-sunk/70'
const Count = ({n}: {n: number}) => <span className="rounded-md bg-sunk px-1.5 text-xs font-medium text-mute tabular-nums ring-1 ring-line">{n}</span>
const Empty = ({children}: {children: ReactNode}) => <p className="px-5 py-10 text-center text-sm text-mute">{children}</p>
const RowsSkeleton = () => <div className="space-y-3 p-5"><Skeleton className="h-14 rounded-xl"/><Skeleton className="h-14 rounded-xl"/></div>

export function Overview({contract, revision, open, openReview, openProcess, nav}: {contract: Row; revision: number; open: () => void;
  openReview: (id: string) => void; openProcess: (id: string) => void; nav: (page: string) => void}) {
  const version = contract.version
  const contracts = useDataState<Row[]>('/contracts', [], revision)
  const processes = useDataState<Row[]>('/processes', [], revision)
  const inReview = contracts.data.filter(c => c.status === 'em revisão')
  const flagged = processes.data.filter(r => alertsOf(r) > 0).sort((a, b) => (b.alerts?.alta || 0) - (a.alerts?.alta || 0))
  const tools: {page: string; icon: LucideIcon; title: string}[] = [
    {page: 'context', icon: Search, title: 'Consultar fontes'},
    {page: 'impact', icon: Zap, title: 'Simular mudança de política'},
    {page: 'processes', icon: Gavel, title: 'Analisar processo judicial'},
  ]
  return <div className="space-y-8">
    <PageHeader eyebrow="Painel" title="Revisão de contratos"
      description="Regras aplicáveis, aprovações e decisões, com as evidências de cada resposta." />
    <section aria-labelledby="featured-case-title"
      className="relative isolate overflow-hidden rounded-3xl bg-brand text-white shadow-float">
      <div aria-hidden="true" className="absolute inset-0 -z-10 bg-[radial-gradient(circle_at_88%_8%,rgb(201_162_90/.30),transparent_38%),linear-gradient(135deg,#1f3a5f_0%,#11223b_100%)]"/>
      <div className="grid gap-8 p-7 md:p-10 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md bg-white/10 px-2 py-1 text-[11px] font-semibold tracking-[.16em] text-gold-soft uppercase ring-1 ring-white/10">Caso da demonstração</span>
            {contract.status && <span className="rounded-md bg-white/10 px-2 py-1 text-xs font-medium ring-1 ring-white/10">
              {contract.ready ? 'Apto para formalização' : contract.status}</span>}
          </div>
          <h2 id="featured-case-title" className="font-display text-4xl leading-[1.05] font-medium tracking-tight md:text-5xl">Contrato DataCloud</h2>
          <p className="max-w-xl text-[15px] leading-relaxed text-white/75">
            {version?.number === 1
              ? <>A minuta propõe multa de <strong className="font-semibold text-white">{version.fields.penalty}%</strong>. Confira o limite vigente e se a autorização anterior vale para este contrato.</>
              : 'Confira as verificações da versão atual e as decisões registradas durante a revisão.'}
          </p>
        </div>
        <div className="flex flex-col items-start gap-3 lg:items-end">
          <button type="button" onClick={open}
            className="group inline-flex h-11 items-center gap-2 rounded-lg bg-white px-5 text-sm font-semibold text-brand shadow-sm transition hover:bg-white/90 active:scale-[.98]">
            Abrir revisão <ArrowRight size={16} aria-hidden="true" className="transition-transform group-hover:translate-x-0.5"/>
          </button>
          <p className="font-mono text-xs text-white/60">{MAIN}{version && ' · Versão ' + version.number}</p>
        </div>
      </div>
    </section>

    <div className="grid gap-5 lg:grid-cols-2">
      <Card title="Contratos em revisão" icon={<ClipboardCheck size={16}/>} extra={contracts.ready && <Count n={inReview.length}/>}>
        {!contracts.ready ? <RowsSkeleton/> : inReview.length ? <ul className="divide-y divide-line">
          {inReview.map(c => <li key={c.id}>
            <button type="button" onClick={() => openReview(c.id)} className={rowClass}>
              <span className="min-w-0">
                <span className="block font-mono text-[13px] text-ink">{c.id}</span>
                <span className="mt-0.5 block truncate text-sm text-mute">{c.supplier}</span>
              </span>
              <span className="flex shrink-0 items-center gap-3 text-sm text-ink-2 tabular-nums">
                Multa {c.penalty}%
                <ArrowRight size={16} aria-hidden="true" className="text-faint transition-all group-hover:translate-x-0.5 group-hover:text-brand"/>
              </span>
            </button>
          </li>)}
        </ul> : <Empty>Nenhum contrato em revisão.</Empty>}
      </Card>

      <Card title="Processos com alerta" icon={<TriangleAlert size={16}/>} extra={processes.ready && <Count n={flagged.length}/>}>
        {!processes.ready ? <RowsSkeleton/> : flagged.length ? <ul className="divide-y divide-line">
          {flagged.map(r => <li key={r.id}>
            <button type="button" onClick={() => openProcess(r.id)} className={rowClass}>
              <span className="min-w-0">
                <span className="block font-mono text-[13px] break-words text-ink">{r.number || r.title}</span>
                <span className="mt-0.5 block truncate text-sm text-mute">{[r.classe, r.court].filter(Boolean).join(' · ')}</span>
              </span>
              <span className="flex shrink-0 items-center gap-3">
                <Badge tone={r.alerts?.alta ? 'red' : 'amber'}>{plural(alertsOf(r), 'alerta', 'alertas')}</Badge>
                <ArrowRight size={16} aria-hidden="true" className="text-faint transition-all group-hover:translate-x-0.5 group-hover:text-brand"/>
              </span>
            </button>
          </li>)}
        </ul> : <Empty>Nenhum processo com alerta.</Empty>}
      </Card>
    </div>

    <div className="flex flex-wrap items-center gap-2">
      <span className="mr-2 text-[11px] font-semibold tracking-[.16em] text-mute uppercase">Atalhos</span>
      {tools.map(({page, icon: Icon, title}) => <button key={page} type="button" onClick={() => nav(page)}
        className="inline-flex items-center gap-2 rounded-full bg-paper px-4 py-2 text-sm font-medium text-ink-2 ring-1 ring-line transition hover:-translate-y-px hover:text-brand hover:shadow-card hover:ring-line-strong">
        <Icon size={15} aria-hidden="true"/>{title}
      </button>)}
    </div>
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
