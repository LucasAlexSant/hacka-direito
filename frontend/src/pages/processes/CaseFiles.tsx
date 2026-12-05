import { FileText, TriangleAlert } from 'lucide-react'
import { cn, day } from '../../lib/utils'
import type { CaseDocument, DocLink } from '../../lib/types'
import { Badge, Button, Hint, Notice, SectionTitle } from '../../components/ui'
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

/** Autos da sala: uma linha por peça, na ordem do processo. Clicar na linha abre a gaveta "Peça" para conferir. Peça
 * sem conferência (tipo, polo ou data detectados automaticamente) traz o selo "Confira". */
export function CaseFiles({documents, busy, fresh, attach, openPiece}: {documents: CaseDocument[]; busy: boolean; fresh: string;
  attach: (files: File[]) => void; openPiece: (doc: string) => void}) {
  const unreviewed = documents.filter(d => !d.reviewed)
  return <section aria-label="Autos da sala" className="min-w-0 space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <SectionTitle count={documents.length}>Autos</SectionTitle>
      <FilePicker disabled={busy} onFiles={attach} label="Anexar peças" multiple/>
    </div>
    {unreviewed.length > 0 && <Notice tone="warn" icon={<TriangleAlert size={16} aria-hidden="true"/>}
      action={<Button size="sm" variant="secondary" onClick={() => openPiece(unreviewed[0].id)}>Conferir</Button>}>
      {unreviewed.length === 1 ? '1 peça com tipo, polo ou data detectados automaticamente.'
        : `${unreviewed.length} peças com tipo, polo ou data detectados automaticamente.`}
    </Notice>}
    {!documents.length ? <Hint>Nenhuma peça nos autos. Anexe a petição inicial ou a contestação para começar.</Hint>
      : <ol className="space-y-2">
        {documents.map((doc, i) => <li key={doc.id}>
          <button type="button" onClick={() => openPiece(doc.id)} aria-label={`Abrir a peça ${cap(doc.piece)}`}
            className={cn('flex w-full min-w-0 flex-col gap-2 rounded-xl px-3.5 py-3 text-left ring-1 ring-inset transition-colors hover:bg-paper',
              doc.id === fresh ? 'bg-brand-soft/50 ring-brand/30' : 'bg-sunk/60 ring-line')}>
            <span className="flex min-w-0 items-start justify-between gap-2">
              <span className="min-w-0 text-sm font-semibold text-ink">
                <span className="mr-1.5 font-mono text-xs font-normal text-mute tabular-nums">{i + 1}.</span>{cap(doc.piece)}
              </span>
              {doc.alerts > 0 && <Badge tone="amber">{doc.alerts} {doc.alerts === 1 ? 'alerta' : 'alertas'}</Badge>}
            </span>
            <span className="flex flex-wrap items-center gap-1.5 text-xs text-mute">
              <span>{doc.filed ? day(doc.filed) : 'sem data'}</span>
              <span aria-hidden="true">·</span>
              <span>{doc.side || 'sem polo'}</span>
              {!doc.reviewed && <Badge tone="amber">Confira</Badge>}
              {doc.summary && <span className="inline-flex items-center gap-1 text-ink-2"><FileText size={12} aria-hidden="true"/>resumo pronto</span>}
            </span>
            <span className="truncate text-xs text-faint">{doc.title}</span>
          </button>
        </li>)}
      </ol>}
  </section>
}
