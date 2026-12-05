import { useState } from 'react'
import { useDataState } from '../lib/api'
import { cn } from '../lib/utils'
import type { AgendaItem } from '../lib/types'
import type { RoomTab } from './processes'
import { Card, PageHeader, SectionTitle, Segmented, Skeleton } from '../components/ui'

type Band = AgendaItem['band']
type Scope = 'minhas' | 'todas'
type AgendaData = {items: AgendaItem[]; counts: Partial<Record<Band, number>>}

/** Mesma ordem das faixas do servidor (`tasks.AGENDA_BANDS`). */
const bands: [Band, string][] = [
  ['vencidas', 'Vencidas'], ['hoje', 'Hoje'], ['proximos', 'Próximos 5 dias úteis'], ['depois', 'Depois'],
  ['sem_vencimento', 'Sem vencimento'],
]
const empty: AgendaData = {items: [], counts: {}}
/** AAAA-MM-DD vira dd/mm. Sem vencimento, traço. */
const shortDay = (iso: string | null) => iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}` : '—'

/** Agenda do escritório: tarefas abertas de todas as salas que a pessoa pode ver, por faixa de vencimento.
 * Lê `GET /api/agenda?mine=` (`tasks.agenda`); a faixa e a ordem vêm do servidor. */
export function Agenda({revision, roles, open}: {revision: number; roles: Record<string, string[]>; open: (id: string, tab: RoomTab) => void}) {
  const [scope, setScope] = useState<Scope>('todas')
  const {data, ready, error} = useDataState<AgendaData>('/agenda?mine=' + (scope === 'minhas'), empty, revision)
  // Com falha, o aviso global de carregamento (App) já aparece: não mostra "nenhum prazo" por engano.
  const loaded = ready && !error

  return <div className="space-y-8">
    <PageHeader eyebrow="Escritório" title="Agenda" description="Prazos e tarefas abertos nas salas que você pode ver, do mais urgente ao mais distante.">
      <Segmented label="Quais salas" value={scope} onChange={value => setScope(value as Scope)}
        options={[['minhas', 'Minhas'], ['todas', 'Todas']]}/>
    </PageHeader>
    {!ready && <Skeleton className="h-48"/>}
    {loaded && !data.items.length && <Card>
      <p className="px-5 py-10 text-center text-sm text-mute">Nenhum prazo aberto nas suas salas.</p>
    </Card>}
    {loaded && bands.map(([band, title]) => {
      const count = data.counts[band] ?? 0
      if (!count) return null
      return <section key={band} className="space-y-3">
        <SectionTitle count={count}>{title}</SectionTitle>
        <Card>
          <ul className="divide-y divide-line">
            {data.items.filter(item => item.band === band).map(item => {
              const who = item.owner ? (roles[item.owner]?.[0] ?? item.owner) : 'Sem responsável'
              return <li key={item.id}>
                {/* O clique abre a sala na aba Prazos. */}
                <button type="button" onClick={() => open(item.process, 'prazos')}
                  className="flex w-full min-w-0 flex-col gap-2 px-5 py-3.5 text-left transition-colors hover:bg-sunk sm:flex-row sm:items-center sm:justify-between sm:gap-4">
                  <span className="min-w-0">
                    <span className="block truncate font-medium text-ink">{item.title}</span>
                    <span className="block truncate text-xs text-mute">{item.process_number || item.process_title || 'Sala sem número'}</span>
                  </span>
                  <span className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 text-sm">
                    <span className={cn('font-mono tabular-nums', item.overdue ? 'font-semibold text-danger' : item.soon ? 'text-warn' : 'text-ink-2')}>
                      {shortDay(item.due)}</span>
                    <span className="text-mute">{who}</span>
                  </span>
                </button>
              </li>
            })}
          </ul>
        </Card>
      </section>
    })}
  </div>
}
