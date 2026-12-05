import { useState } from 'react'
import { motion } from 'motion/react'
import { Lock, Search } from 'lucide-react'
import { cn, day, plural, type Row } from '../../lib/utils'
import { Badge, Button, Hint, Segmented, fieldClass } from '../../components/ui'

type RoomFilter = 'todas' | 'prazo' | 'vencidas'

const matchesQuery = (r: Row, q: string) => [r.number, r.title, r.classe, r.court, r.court_unit, ...(r.parties || []).map((p: Row) => p.name)]
  .filter(Boolean).join(' ').toLowerCase().includes(q.trim().toLowerCase())

/** Título da linha: o cliente em negrito, à esquerda, e a parte contrária depois. Sem cliente declarado, mostra o título. */
function caseTitle(r: Row) {
  const parties: Row[] = r.parties || []
  const clients = parties.filter(p => p.client).map(p => p.name)
  if (!clients.length) return r.title
  const others = parties.filter(p => !p.client).map(p => p.name)
  return <>
    <strong className="font-semibold text-ink">{clients.join(' e ')}</strong>
    {others.length > 0 && ` × ${others.join(' × ')}`}
  </>
}

/** Selo do prazo: vencido, a vencer nos próximos 5 dias úteis (`due_soon`) ou o próximo prazo sem alerta. */
function deadlineBadge(r: Row) {
  if (r.overdue > 0) return <Badge tone="red">Prazo vencido</Badge>
  if (!r.next_due) return null
  const date = day(r.next_due).slice(0, 5)
  return r.due_soon ? <Badge tone="amber">Vence {date}</Badge> : <Badge tone="muted">Próx. prazo {date}</Badge>
}

/** Lista de salas na ordem que o servidor manda (prazo vencido, depois o próximo prazo). Filtros e busca só escondem linhas. */
export function RoomList({rows, id, select, busy, sample}: {rows: Row[]; id: string; select: (id: string) => void;
  busy: boolean; sample: () => void}) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<RoomFilter>('todas')
  const dueSoon = rows.filter(r => r.due_soon).length
  const overdue = rows.filter(r => r.overdue > 0).length
  const visible = rows.filter(r => (filter === 'todas' || (filter === 'prazo' ? r.due_soon : r.overdue > 0))
    && (!query.trim() || matchesQuery(r, query)))

  function clearFilter() {
    setFilter('todas')
    setQuery('')
  }

  return <aside className="space-y-3 xl:sticky xl:top-24">
    <div className="flex items-center justify-between px-1">
      <h2 className="text-sm font-semibold text-ink">Salas</h2>
      <span className="text-xs text-mute tabular-nums">{rows.length}</span>
    </div>
    {rows.length > 3 && <>
      <div className="overflow-x-auto">
        <Segmented label="Filtrar salas" value={filter} onChange={v => setFilter(v as RoomFilter)} options={[
          ['todas', 'Todas', rows.length], ['prazo', 'Prazo em 5 dias úteis', dueSoon], ['vencidas', 'Vencidas', overdue]]}/>
      </div>
      <label className="relative block">
        <Search size={15} aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint"/>
        <span className="sr-only">Buscar processo</span>
        <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Número, título, parte, classe, tribunal ou vara"
          className={cn(fieldClass, 'pl-9')}/>
      </label>
    </>}
    <ul className="space-y-1.5">
      {visible.map(r => {
        const active = r.id === id
        return <li key={r.id}>
          <button type="button" aria-pressed={active} onClick={() => select(r.id)}
            className={cn('group relative w-full rounded-xl px-4 py-3.5 text-left transition-all duration-200',
              active ? 'bg-paper shadow-card ring-1 ring-line' : 'hover:bg-paper/70')}>
            {active && <motion.span layoutId="process-active" aria-hidden="true" className="absolute inset-y-3 left-0 w-[3px] rounded-full bg-brand"
              transition={{type: 'spring', stiffness: 500, damping: 40}}/>}
            <span className={cn('line-clamp-2 block text-sm leading-snug', active ? 'text-ink' : 'text-ink-2')}>{caseTitle(r)}</span>
            <span className="mt-1 flex flex-wrap items-baseline gap-x-1.5 text-xs text-mute">
              {r.number ? <span className="font-mono text-[12px] text-ink-2">{r.number}</span> : <span>Sem número CNJ</span>}
              {r.court && <span>· {r.court}</span>}
            </span>
            <span className="mt-2 flex flex-wrap gap-1.5">
              {deadlineBadge(r)}
              {r.phase && <Badge tone="muted">{r.phase}</Badge>}
              {r.secret && <Badge tone="muted"><Lock size={12} aria-hidden="true"/>Segredo</Badge>}
              {r.alerts?.alta > 0 && <Badge tone="red">{plural(r.alerts.alta, 'alerta alto', 'alertas altos')}</Badge>}
            </span>
            <span className="mt-2 block text-xs text-mute">{plural(r.documents || 0, 'peça', 'peças')}</span>
          </button>
        </li>
      })}
    </ul>
    {!visible.length && <div className="space-y-2 px-1">
      <Hint>Nenhuma sala neste filtro.</Hint>
      <Button size="sm" variant="secondary" onClick={clearFilter}>Limpar filtro</Button>
    </div>}
    <div className="px-1 pt-1">
      <Button size="sm" variant="link" disabled={busy} onClick={sample}>Carregar exemplo</Button>
    </div>
  </aside>
}
