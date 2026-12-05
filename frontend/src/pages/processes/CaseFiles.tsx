import { FileText, TriangleAlert } from 'lucide-react'
import { cn, day, plural } from '../../lib/utils'
import type { CaseDocument, DocLink } from '../../lib/types'
import { Badge, Button, Hint, SectionTitle } from '../../components/ui'
import { FilePicker } from './AttachDocument'

export const cap = (text: string) => text ? text[0].toUpperCase() + text.slice(1) : ''
export const pieceLabel = (doc: Pick<CaseDocument, 'piece' | 'filed'>) =>
  [cap(doc.piece), doc.filed ? day(doc.filed) : ''].filter(Boolean).join(' · ')

/** Selo da peça de origem (`<tipo> · <data>`). Clicar abre a peça na seção citada, quando houver. */
export function PieceTag({doc, section, pieces, docLink}: {doc?: string | null; section?: string | null;
  pieces?: Map<string, CaseDocument>; docLink: DocLink}) {
  if (!doc) return null
  const piece = pieces?.get(doc)
  return <span className="inline-flex max-w-full items-center rounded-md bg-sunk px-2 py-0.5 text-xs font-medium text-ink-2 ring-1 ring-inset ring-line">
    {docLink(doc, piece ? pieceLabel(piece) : 'Peça', section || undefined)}
  </span>
}

/** Autos da sala: faixa horizontal com um cartão por peça, na ordem do processo. Clicar no cartão abre a gaveta "Peça"
 * para conferir. Peça sem conferência (tipo, polo ou data detectados automaticamente) fica em âmbar e traz o selo "Confira". */
export function CaseFiles({documents, busy, fresh, attach, openPiece}: {documents: CaseDocument[]; busy: boolean; fresh: string;
  attach: (files: File[]) => void; openPiece: (doc: string) => void}) {
  const unreviewed = documents.filter(d => !d.reviewed)
  return <section aria-label="Autos da sala" className="min-w-0 space-y-4 rounded-2xl bg-paper p-5 shadow-card ring-1 ring-line">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-2">
        <SectionTitle count={documents.length}>Autos</SectionTitle>
        {unreviewed.length > 0 && <span className="inline-flex items-center gap-1.5 text-xs font-medium text-warn">
          <TriangleAlert size={13} aria-hidden="true"/>
          {plural(unreviewed.length, 'peça para conferir', 'peças para conferir')} · tipo, polo ou data detectados automaticamente
        </span>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {unreviewed.length > 0 && <Button size="sm" variant="secondary" onClick={() => openPiece(unreviewed[0].id)}>Conferir</Button>}
        <FilePicker disabled={busy} onFiles={attach} label="Anexar peças" multiple/>
      </div>
    </div>
    {!documents.length ? <Hint>Nenhuma peça nos autos. Anexe a petição inicial ou a contestação para começar.</Hint>
      : <ol className="-mx-5 flex snap-x gap-3 overflow-x-auto px-5 pb-1">
        {documents.map((doc, i) => <li key={doc.id} className="flex w-[228px] shrink-0 snap-start">
          <button type="button" onClick={() => openPiece(doc.id)} aria-label={`Abrir a peça ${cap(doc.piece)}`} title={doc.title}
            className={cn('group flex w-full min-w-0 flex-col gap-2 rounded-xl p-3.5 text-left ring-1 ring-inset transition-colors hover:bg-paper hover:shadow-card',
              doc.id === fresh ? 'bg-brand-soft/50 ring-brand/30'
                : doc.reviewed ? 'bg-sunk/60 ring-line' : 'bg-warn-soft/40 ring-warn-line')}>
            <span className="flex items-center justify-between gap-2">
              <span className="font-mono text-[11px] tabular-nums text-mute">{String(i + 1).padStart(2, '0')}</span>
              {doc.alerts > 0 && <Badge tone="amber">{doc.alerts} {doc.alerts === 1 ? 'alerta' : 'alertas'}</Badge>}
            </span>
            <span className="line-clamp-2 min-h-10 text-sm leading-snug font-semibold text-ink">{cap(doc.piece)}</span>
            <span className="truncate text-xs text-mute">{doc.filed ? day(doc.filed) : 'sem data'} · {doc.side || 'sem polo'}</span>
            <span className="mt-auto flex flex-wrap items-center gap-1.5">
              {!doc.reviewed && <Badge tone="amber">Confira</Badge>}
              {doc.summary && <span className="inline-flex items-center gap-1 text-xs text-ink-2"><FileText size={12} aria-hidden="true"/>resumo pronto</span>}
            </span>
          </button>
        </li>)}
      </ol>}
  </section>
}
