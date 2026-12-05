import { useState } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { ArrowDownUp, FileText } from 'lucide-react'
import { cn, day, type Row } from '../../lib/utils'
import type { CaseDocument, DocLink, Task } from '../../lib/types'
import { Badge, Button, Hint, Segmented } from '../../components/ui'
import { PieceTag, pieceLabel } from './CaseFiles'

type Kind = 'peca' | 'datajud' | 'citada' | 'prazo'
type Entry = {key: string; date: string; kind: Kind; document?: string | null; section?: string | null; text: string; piece?: CaseDocument;
  task?: Task}
type Filter = 'tudo' | 'pecas' | 'datajud' | 'citadas'
type Row2 = {kind: 'hoje'} | {kind: 'mes'; text: string} | {kind: 'item'; entry: Entry}

/** Andamento da sala: peças protocoladas, movimentações do DataJud, datas citadas nas peças e os prazos abertos.
 * Mais recente primeiro por padrão. O marcador "Hoje" usa a data do servidor (`item.today`). */
export function AndamentoPanel({item, tasks, pieces, docLink, openPiece}: {item: Row; tasks: Task[]; pieces: Map<string, CaseDocument>;
  docLink: DocLink; openPiece: (doc: string) => void}) {
  const today: string = item.today || ''
  const [newest, setNewest] = useState(true)
  const [filter, setFilter] = useState<Filter>('tudo')
  const reduce = useReducedMotion()
  const documents: CaseDocument[] = item.case_documents || []
  const events: Row[] = item.timeline || []

  const entries: Entry[] = [
    ...documents.filter(d => d.filed).map(d => ({key: 'p' + d.id, date: d.filed as string, kind: 'peca' as const, document: d.id,
      text: pieceLabel(d), piece: d})),
    ...events.filter(e => e.source === 'datajud').map((e, i) => ({key: 'd' + i, date: e.date, kind: 'datajud' as const, document: null,
      text: e.text})),
    ...events.filter(e => e.source === 'peça').map((e, i) => ({key: 'c' + i, date: e.date, kind: 'citada' as const, document: e.document,
      section: e.section, text: e.text})),
    ...tasks.filter(t => t.status === 'aberta' && t.due).map(t => ({key: 't' + t.id, date: t.due as string, kind: 'prazo' as const,
      document: null, text: t.title, task: t})),
  ].sort((a, b) => a.date.localeCompare(b.date) || a.key.localeCompare(b.key))

  const visible = entries.filter(e => filter === 'tudo' || (filter === 'pecas' && e.kind === 'peca')
    || (filter === 'datajud' && e.kind === 'datajud') || (filter === 'citadas' && e.kind === 'citada'))
  const past = visible.filter(e => e.date <= today)
  const future = visible.filter(e => e.date > today)
  // "Hoje" separa o futuro do passado: em ordem crescente vai antes do primeiro item futuro; em decrescente, antes do primeiro passado.
  const ordered: Entry[] = newest ? [...future].reverse().concat([...past].reverse()) : past.concat(future)
  const boundary = newest ? ordered.findIndex(e => e.date <= today) : ordered.findIndex(e => e.date > today)
  const rows: Row2[] = []
  let lastMonth = ''
  ordered.forEach((entry, i) => {
    if (i === boundary) rows.push({kind: 'hoje'})
    const month = monthLabel(entry.date)
    if (month !== lastMonth) rows.push({kind: 'mes', text: month})
    lastMonth = month
    rows.push({kind: 'item', entry})
  })
  if (boundary === -1) rows.push({kind: 'hoje'})

  if (!entries.length) return <Hint>Anexe peças ou sincronize com o DataJud.</Hint>

  return <div className="space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <Segmented label="Filtrar andamento" value={filter} onChange={v => setFilter(v as Filter)}
        options={[['tudo', 'Tudo', entries.length], ['pecas', 'Peças', documents.length],
          ['datajud', 'Movimentações', entries.filter(e => e.kind === 'datajud').length],
          ['citadas', 'Datas citadas', entries.filter(e => e.kind === 'citada').length]]}/>
      <Button size="sm" variant="ghost" onClick={() => setNewest(n => !n)}>
        <ArrowDownUp size={14} aria-hidden="true"/>{newest ? 'Mais recentes primeiro' : 'Mais antigas primeiro'}</Button>
    </div>
    {!visible.length ? <Hint>Nenhum evento neste filtro.</Hint> : <ol className="relative ml-2 space-y-5 border-l border-line pl-7">
      {rows.map((row, i) => {
        if (row.kind === 'hoje') return <li key="hoje" className="relative py-0.5">
          <span aria-hidden="true" className="absolute -left-[29px] top-1.5 size-2.5 -translate-x-1/2 rounded-full bg-ink ring-4 ring-paper"/>
          <span className="text-[11px] font-semibold tracking-[.16em] text-ink uppercase">Hoje · {day(today)}</span>
        </li>
        if (row.kind === 'mes') return <li key={'mes' + i} className="-ml-7 pl-7 text-[11px] font-semibold tracking-[.16em] text-mute uppercase">
          {row.text}</li>
        const entry = row.entry
        return <motion.li key={entry.key} initial={reduce ? false : {opacity: 0, y: 4}} animate={{opacity: 1, y: 0}}
          transition={{duration: 0.2}} className="relative">
          <span aria-hidden="true" className={cn('absolute -left-[29px] top-1.5 -translate-x-1/2 rounded-full ring-4 ring-paper', markerSize(entry.kind),
            markerColor(entry))}/>
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-xs font-semibold tracking-wide text-mute tabular-nums">{day(entry.date)}</p>
            <KindBadge entry={entry}/>
            {entry.kind === 'citada' && entry.document && <PieceTag doc={entry.document} section={entry.section} pieces={pieces} docLink={docLink}/>}
          </div>
          {entry.kind === 'peca' && entry.piece ? <PieceEntry piece={entry.piece} docLink={docLink} openPiece={openPiece}/>
            : entry.kind === 'prazo' && entry.task ? <TaskEntry task={entry.task}/>
              : <p className="mt-1 text-[15px] leading-relaxed text-ink">{entry.text}</p>}
        </motion.li>
      })}
    </ol>}
  </div>
}

function markerSize(kind: Kind) {
  return kind === 'peca' || kind === 'prazo' ? 'size-3.5' : kind === 'datajud' ? 'size-3' : 'size-2'
}

/** Cor do marcador: a cor acompanha a situação, e o texto ao lado diz a mesma coisa (cor não é o único sinal). */
function markerColor(entry: Entry) {
  if (entry.kind === 'prazo') return entry.task?.overdue ? 'bg-danger' : entry.task?.soon ? 'bg-warn' : 'bg-brand'
  if (entry.kind === 'peca') return 'bg-brand'
  if (entry.kind === 'datajud') return 'bg-ink-2'
  return 'bg-faint'
}

function monthLabel(date: string) {
  const [year, month] = date.split('-').map(Number)
  if (!year || !month) return ''
  const text = new Date(year, month - 1, 1).toLocaleDateString('pt-BR', {month: 'long', year: 'numeric'})
  return text.charAt(0).toUpperCase() + text.slice(1)
}

function KindBadge({entry}: {entry: Entry}) {
  if (entry.kind === 'peca') return <Badge tone="brand">Peça</Badge>
  if (entry.kind === 'datajud') return <Badge tone="muted">DataJud</Badge>
  if (entry.kind === 'prazo') return entry.task?.overdue ? <Badge tone="red">Prazo vencido</Badge>
    : entry.task?.soon ? <Badge tone="amber">Prazo · até 5 dias úteis</Badge> : <Badge tone="muted">Prazo</Badge>
  return <Badge tone="muted">Data citada</Badge>
}

function PieceEntry({piece, docLink, openPiece}: {piece: CaseDocument; docLink: DocLink; openPiece: (doc: string) => void}) {
  return <div className="mt-1.5 space-y-2">
    <p className="text-[15px] font-semibold text-ink">{piece.title}</p>
    <p className="text-sm text-mute">{piece.side || 'sem polo'}{piece.reviewed ? '' : ' · a conferir'}</p>
    {piece.summary && <p className="line-clamp-2 text-sm leading-relaxed text-ink-2"><FileText size={13} aria-hidden="true" className="mr-1 inline text-mute"/>
      {piece.summary.answer}</p>}
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="secondary" onClick={() => openPiece(piece.id)}>Abrir peça</Button>
      {docLink(piece.id, 'Texto da peça')}
    </div>
  </div>
}

function TaskEntry({task}: {task: Task}) {
  return <p className={cn('mt-1 text-[15px] leading-relaxed', task.overdue ? 'font-medium text-danger' : 'text-ink')}>
    {task.title}{task.owner ? <span className="text-sm text-mute"> · {task.owner}</span> : null}</p>
}
