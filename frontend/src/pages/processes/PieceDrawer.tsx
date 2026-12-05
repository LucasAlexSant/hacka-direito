import { useState } from 'react'
import { ChevronDown, Sparkles, Trash2, FileText } from 'lucide-react'
import { defaultSide, pieceTypes, sides } from '../../lib/catalog'
import type { CaseDocument, DocLink, Run } from '../../lib/types'
import { cn, day, type Row } from '../../lib/utils'
import { AnswerMarkdown } from '../../components/Legal'
import { Badge, Button, Drawer, Field, Notice, Select, fieldClass } from '../../components/ui'
import { cap } from './CaseFiles'
import { extractable, type Progress } from './extraction'

/** Gaveta "Peça": confere tipo, polo e data detectados. "Confirmar" grava com `reviewed: true` e segue para a próxima
 * peça não conferida. Resumo, teses e remoção ficam aqui, para a linha dos autos não carregar os botões. */
export function PieceDrawer({doc, next, processId, today, busy, run, docLink, progress, extract, summarize, drop, openPiece, close}: {
  doc: CaseDocument; next: CaseDocument | null; processId: string; today: string; busy: boolean; run: Run; docLink: DocLink;
  progress: Record<string, Progress>; extract: (processId: string, doc: string) => void;
  summarize: (processId: string, doc: string) => void; drop: (doc: CaseDocument) => Promise<void>; openPiece: (doc: string) => void;
  close: () => void}) {
  const [piece, setPiece] = useState(doc.piece)
  const [side, setSide] = useState(doc.side || '')
  const [filed, setFiled] = useState(doc.filed || '')
  const base = '/processes/' + encodeURIComponent(processId) + '/documents/' + encodeURIComponent(doc.id)
  const resumo: Progress | undefined = progress['resumo:' + doc.id]
  const teses: Progress | undefined = progress[doc.id]

  async function confirm() {
    const result: Row | undefined = await run(base, {piece, side: side || null, filed: filed || null, reviewed: true}, 'Conferência da peça', 'PATCH')
    if (!result) return
    if (next) openPiece(next.id)
    else close()
  }

  return <Drawer title="Peça" close={close} width="max-w-[560px]">
    <div className="space-y-7">
      <div className="space-y-2">
        <p className="text-base font-semibold break-words text-ink">{docLink(doc.id, doc.title)}</p>
        <div className="flex flex-wrap items-center gap-2">
          {!doc.reviewed ? <Badge tone="amber">Confira o tipo, o polo e a data</Badge> : <Badge tone="green">Conferida</Badge>}
          {doc.alerts > 0 && <Badge tone="amber">{doc.alerts} {doc.alerts === 1 ? 'alerta' : 'alertas'}</Badge>}
        </div>
      </div>

      <section className="grid gap-4" aria-label="Classificação da peça">
        <Field label="Tipo">
          <Select value={piece} disabled={busy} onChange={e => {
            setPiece(e.target.value)
            setSide(defaultSide(e.target.value) ?? side)
          }}>
            {pieceTypes.map(type => <option key={type} value={type}>{cap(type)}</option>)}
          </Select>
        </Field>
        <Field label="Polo">
          <Select value={side} disabled={busy} onChange={e => setSide(e.target.value)}>
            <option value="">Sem polo</option>
            {sides.map(s => <option key={s} value={s}>{s}</option>)}
          </Select>
        </Field>
        <Field label="Data de protocolo">
          <input type="date" value={filed} max={today || undefined} disabled={busy} className={fieldClass}
            onChange={e => setFiled(e.target.value)}/>
        </Field>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" disabled={busy} onClick={confirm}>{next ? 'Confirmar e ir à próxima' : 'Confirmar'}</Button>
          {next && <span className="text-xs text-mute">Próxima a conferir: {next.title}</span>}
        </div>
      </section>

      <section className="space-y-3" aria-label="Resumo e teses">
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={busy || (!!resumo && !resumo.error)} onClick={() => summarize(processId, doc.id)}>
            <FileText size={14} aria-hidden="true"/>{doc.summary ? 'Gerar resumo de novo' : 'Resumir com IA'}</Button>
          {extractable(doc.side) && <Button size="sm" disabled={busy || (!!teses && !teses.error)} onClick={() => extract(processId, doc.id)}>
            <Sparkles size={14} aria-hidden="true"/>Extrair teses</Button>}
        </div>
        {resumo && <p role="status" className={cn('text-xs', resumo.error ? 'text-danger' : 'text-mute')}>{resumo.text}</p>}
        {teses && <p role="status" className={cn('text-xs', teses.error ? 'text-danger' : 'text-mute')}>{teses.text}</p>}
        {doc.summary && <details className="group rounded-xl bg-sunk/60 ring-1 ring-line">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-xl px-4 py-2.5 text-sm font-semibold text-ink [&::-webkit-details-marker]:hidden">
            Resumo por IA · {day(doc.summary.date)}
            <ChevronDown size={15} aria-hidden="true" className="text-mute transition-transform group-open:rotate-180"/>
          </summary>
          <div className="space-y-2 px-4 pb-4 text-sm">
            <AnswerMarkdown text={doc.summary.answer} documents={[{id: doc.id, title: doc.title}]} docLink={docLink}/>
            <small className="block text-xs text-mute">Gerado por IA a partir da peça: cite a peça, não o resumo.</small>
          </div>
        </details>}
      </section>

      <section className="border-t border-line pt-5">
        <Notice tone="neutral" action={<Button size="sm" variant="danger" disabled={busy} onClick={() => drop(doc)}>
          <Trash2 size={14} aria-hidden="true"/>Remover peça</Button>}>
          Remover a peça tira ela dos autos e recalcula as relações no grafo.
        </Notice>
      </section>
    </div>
  </Drawer>
}
