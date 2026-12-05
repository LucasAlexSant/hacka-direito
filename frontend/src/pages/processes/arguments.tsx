import { useState, type FormEvent } from 'react'
import { Check, FileText, Pencil, Trash2, X } from 'lucide-react'
import { download, useDataState } from '../../lib/api'
import type { Row } from '../../lib/utils'
import type { Argument, Board, CaseDocument, Column, DocLink, Kind, Run, Ruling, Tone } from '../../lib/types'
import { Badge, Button, Field, Hint, IconButton, Notice, Segmented, Select, SectionTitle, Skeleton, linkClass } from '../../components/ui'
import { PieceTag } from './CaseFiles'
import { FilePicker } from './AttachDocument'
import { ClientNotice } from './ClientNotice'
import { extractable } from './extraction'
import { HearingPanel } from './hearing'
import { NoteAction } from './notes'

const kinds: Kind[] = ['fato', 'direito', 'preliminar']
const results: Ruling['result'][] = ['acolhida', 'rejeitada', 'prejudicada']
const columnTitles: [Column, string][] = [['favor', 'A favor'], ['contra', 'Contra'], ['sem_resposta', 'Sem resposta'],
  ['em_disputa', 'Em disputa']]
const textarea = 'w-full min-w-0 rounded-lg border border-line-strong bg-paper px-3 py-2 text-sm text-ink shadow-sm transition placeholder:text-faint hover:border-faint focus:border-brand focus:outline-none focus:ring-4 focus:ring-brand/10'

const opposite = (side: string) => side === 'Polo ativo' ? 'Polo passivo' : 'Polo ativo'
const statusTone = (status: string): Tone => status === 'impugnada' ? 'amber' : status === 'sem impugnação' ? 'brand'
  : status === 'acolhida' ? 'green' : 'muted'
const lawTone = (status: string): Tone => /revogad/.test(status) ? 'red' : /não/.test(status) ? 'amber' : 'green'

type Shared = {base: string; busy: boolean; run: Run; docLink: DocLink; pieces: Map<string, CaseDocument>
  decisions: CaseDocument[]; bySide: Record<string, Argument[]>; processId: string}

export type ArgumentsView = 'quadro' | 'simulador'

/** Aba Teses: o Quadro (propostas da IA no topo, depois a favor, contra, sem resposta e em disputa quando há lado do
 * cliente; sem lado, as teses por polo e um atalho para definir o cliente) e o Simulador de audiência (fase 1, sem IA).
 * A visão vem de ProcessDetail, que decide se a aba abre no Quadro ou no Simulador. */
export function ArgumentsPanel({item, pieces, docLink, revision, busy, run, edit, view, setView, attach}: {item: Row;
  pieces: Map<string, CaseDocument>; docLink: DocLink; revision: number; busy: boolean; run: Run;
  edit: (section?: string) => void; view: ArgumentsView; setView: (view: ArgumentsView) => void; attach: (files: File[]) => void}) {
  const base = '/processes/' + encodeURIComponent(item.id)
  const {data: board, ready, error} = useDataState<Board | null>(base + '/board', null, revision)
  if (error) return <Notice tone="danger" role="alert">Não foi possível carregar o quadro. {error}</Notice>
  if (!ready || !board) return <div role="status" aria-label="Carregando argumentos" className="space-y-4">
    <Skeleton className="h-24 rounded-xl"/><Skeleton className="h-64 rounded-xl"/></div>

  const decisions = [...pieces.values()].filter(p => p.side === 'Juízo')
  const shared: Shared = {base, busy, run, docLink, pieces, decisions, bySide: board.by_side, processId: item.id}
  const cols = board.columns
  const clientTheses = board.client ? (board.by_side[board.client] || []).filter(a => a.confirmed) : []
  const parties = [...pieces.values()].filter(p => extractable(p.side))
  const empty = !parties.length && !board.proposals.length
  return <div className="space-y-6">
    <Segmented label="Visão das teses" value={view} onChange={v => setView(v as ArgumentsView)}
      options={[['quadro', 'Quadro'], ['simulador', 'Simulador']]}/>
    {view === 'simulador' ? <HearingPanel processId={item.id} client={board.client} theses={clientTheses} edit={edit} docLink={docLink}/> : <>
      <div className="flex justify-end"><BoardButton processId={item.id}/></div>
      {board.notice &&<ClientNotice base={base} processId={item.id} busy={busy} run={run} notice={board.notice}/>}
      {board.proposals.length > 0 && <Proposals proposals={board.proposals} shared={shared}/>}
      {empty ? <EmptyTheses busy={busy} attach={attach}/> : cols ? <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-4">
        {columnTitles.map(([key, title]) => <section key={key} aria-label={title} className="min-w-0 space-y-3">
          <SectionTitle count={cols[key].length}>{title}</SectionTitle>
          {cols[key].length ? cols[key].map(({argument, reasons}) => <ArgumentCard key={argument.id} arg={argument}
            reasons={reasons} shared={shared} unanswered={key === 'sem_resposta'}/>) : <Hint>Nenhuma tese nesta coluna.</Hint>}
        </section>)}
      </div> : <div className="grid items-start gap-4 md:grid-cols-2">
        {['Polo ativo', 'Polo passivo'].map(side => {
          const theses = board.by_side[side] || []
          return <section key={side} aria-label={side} className="min-w-0 space-y-3">
            <SectionTitle count={theses.length}>{side}</SectionTitle>
            {theses.length ? theses.map(arg => <ArgumentCard key={arg.id} arg={arg} shared={shared}/>)
              : <Hint>Nenhuma tese confirmada.</Hint>}
          </section>
        })}
      </div>}
    </>}
  </div>
}

/** Baixa o quadro de teses em DOCX (`docs/specs/escritorio-visao.md`, lacuna L13a). Falha do download aparece abaixo do botão. */
function BoardButton({processId}: {processId: string}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function save() {
    setBusy(true); setError('')
    try {
      await download('/processes/' + encodeURIComponent(processId) + '/board.docx', 'quadro-' + processId + '.docx')
    } catch (e) {
      setError((e as Error).message)
    } finally {setBusy(false)}
  }
  return <div className="space-y-1">
    <Button size="sm" disabled={busy} onClick={save}><FileText size={15} aria-hidden="true"/>Baixar quadro (DOCX)</Button>
    {error && <p role="alert" className="text-xs text-danger">{error}</p>}
  </div>
}

/** Sem peça de polo nem do juízo não há tese para extrair: o aviso leva à anexação. */
function EmptyTheses({busy, attach}: {busy: boolean; attach: (files: File[]) => void}) {
  return <Notice action={<FilePicker disabled={busy} onFiles={attach} label="Anexar peças" multiple/>}>
    Anexe a inicial ou a contestação para extrair as teses.</Notice>
}

function Proposals({proposals, shared}: {proposals: Argument[]; shared: Shared}) {
  const {base, busy, run} = shared
  return <section aria-label="Propostas da IA" className="space-y-3 rounded-2xl bg-brand-soft/40 p-4 ring-1 ring-inset ring-brand/15">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <SectionTitle count={proposals.length} hint="Só entram no grafo depois de confirmadas.">Propostas da IA</SectionTitle>
      <Button size="sm" variant="primary" disabled={busy}
        onClick={() => run(base + '/arguments/confirm', {ids: proposals.map(p => p.id)}, 'Confirmação das propostas')}>
        <Check size={14} aria-hidden="true"/>Confirmar todas</Button>
    </div>
    <ul className="grid gap-3 md:grid-cols-2">{proposals.map(arg => <ProposalCard key={arg.id} arg={arg} shared={shared}/>)}</ul>
  </section>
}

function ProposalCard({arg, shared}: {arg: Argument; shared: Shared}) {
  const [editing, setEditing] = useState(false)
  const {base, busy, run, docLink, pieces} = shared
  const path = '/arguments/' + encodeURIComponent(arg.id)
  return <li className="space-y-3 rounded-xl bg-paper p-4 ring-1 ring-line">
    {editing ? <ArgumentEditor arg={arg} path={path} busy={busy} run={run} done={() => setEditing(false)}/> : <>
      <p className="text-sm leading-relaxed text-ink">{arg.text}</p>
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone="muted">{arg.side}</Badge><Badge tone="muted">{arg.kind}</Badge>
        <PieceTag doc={arg.document} section={arg.section} pieces={pieces} docLink={docLink}/>
      </div>
    </>}
    <div className="flex flex-wrap justify-end gap-1.5 border-t border-line pt-3">
      <Button size="sm" variant="primary" disabled={busy}
        onClick={() => run(base + '/arguments/confirm', {ids: [arg.id]}, 'Confirmação da tese')}>
        <Check size={14} aria-hidden="true"/>Confirmar</Button>
      <Button size="sm" variant="ghost" disabled={busy} onClick={() => setEditing(open => !open)}>
        <Pencil size={14} aria-hidden="true"/>Editar</Button>
      <Button size="sm" variant="ghost" className="text-danger hover:bg-danger-soft" disabled={busy}
        onClick={() => run(path, {}, 'Descarte da proposta', 'DELETE')}><Trash2 size={14} aria-hidden="true"/>Descartar</Button>
    </div>
  </li>
}

type Mode = '' | 'edit' | 'rebut' | 'ruling'

function ArgumentCard({arg, reasons, shared, unanswered = false}: {arg: Argument; reasons?: string[]; shared: Shared;
  unanswered?: boolean}) {
  const [mode, setMode] = useState<Mode>('')
  const {busy, run, docLink, pieces, decisions, bySide, processId} = shared
  const path = '/arguments/' + encodeURIComponent(arg.id)
  const targets = (bySide[opposite(arg.side)] || []).filter(t => t.id !== arg.id && !arg.rebuts.includes(t.id))
  const named = (id: string) => Object.values(bySide).flat().find(a => a.id === id)?.text
  const toggle = (next: Mode) => setMode(current => current === next ? '' : next)
  const done = () => setMode('')

  async function remove() {
    if (!confirm(`Apagar a tese ${arg.id}? Ela sai do quadro e dos rebates das outras teses.`)) return
    await run(path, {}, 'Remoção da tese', 'DELETE')
  }

  return <article id={'arg-' + arg.id} className="scroll-mt-24 min-w-0 space-y-3 rounded-xl bg-paper p-4 shadow-card ring-1 ring-line">
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="font-mono text-[11px] text-mute">{arg.id}</span>
      <Badge tone="muted">{arg.side}</Badge>
      <Badge tone="muted">{arg.kind}</Badge>
      {arg.status && <Badge tone={statusTone(arg.status)}>{arg.status}</Badge>}
    </div>
    <p className="text-sm leading-relaxed text-ink">{arg.text}</p>
    <PieceTag doc={arg.document} section={arg.section} pieces={pieces} docLink={docLink}/>

    {arg.law.length > 0 && <ul className="flex flex-wrap gap-1.5">
      {arg.law.map((item, i) => <li key={i}>
        <Badge tone={lawTone(item.status)}>{item.norma}{item.artigo ? ' ' + item.artigo : ''}: {item.status}</Badge>
      </li>)}
    </ul>}

    {arg.evidence.map((proof, i) => <blockquote key={i} className="space-y-1.5 border-l-2 border-line-strong pl-3 text-xs text-ink-2">
      <p className="italic">“{proof.excerpt}”</p>
      <PieceTag doc={proof.document} section={proof.section} pieces={pieces} docLink={docLink}/>
    </blockquote>)}

    {arg.rebuts.length > 0 && <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-mute">
      {arg.rebuts.map(id => <li key={id} className="inline-flex items-center gap-1">
        <a href={'#arg-' + id} className={linkClass} title={named(id)}>rebate {id}</a>
        <IconButton label={`Desfazer rebate ${id}`} className="size-6" disabled={busy}
          onClick={() => run(path, {rebuts: arg.rebuts.filter(r => r !== id)}, 'Rebate', 'PATCH')}>
          <X size={12} aria-hidden="true"/></IconButton>
      </li>)}
    </ul>}

    {reasons && reasons.length > 0 && <ul className="space-y-1 text-xs text-ink-2">{reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}
    {arg.ruled && <p className="text-xs text-ink-2">Decisão: <strong className="font-semibold">{arg.ruled.result}</strong></p>}
    {arg.ruling_proposal && <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-warn-soft px-3 py-2 text-xs text-warn ring-1 ring-inset ring-warn-line">
      <span>Decisão proposta pelo juízo: <strong className="font-semibold">{arg.ruling_proposal.result}</strong></span>
      <Button size="sm" disabled={busy} onClick={() => run(path, {accept_ruling: true}, 'Aceite da decisão', 'PATCH')}>
        <Check size={14} aria-hidden="true"/>Aceitar</Button>
    </div>}

    {mode === 'edit' && <ArgumentEditor arg={arg} path={path} busy={busy} run={run} done={done}/>}
    {mode === 'rebut' && <RebutPicker arg={arg} targets={targets} path={path} busy={busy} run={run} done={done}/>}
    {mode === 'ruling' && <RulingPicker arg={arg} decisions={decisions} path={path} busy={busy} run={run} done={done}/>}

    <div className="flex flex-wrap items-center gap-1.5 border-t border-line pt-3">
      <Button size="sm" variant="ghost" disabled={busy} onClick={() => toggle('edit')}><Pencil size={14} aria-hidden="true"/>Editar</Button>
      <Button size="sm" variant="ghost" disabled={busy || !targets.length} onClick={() => toggle('rebut')}>Ligar rebate</Button>
      <Button size="sm" variant="ghost" disabled={busy || !decisions.length} onClick={() => toggle('ruling')}>Marcar decisão</Button>
      <NoteAction processId={processId} argument={arg.id} busy={busy} run={run}/>
      {unanswered && <Button size="sm" variant="ghost" disabled={busy}
        onClick={() => run('/processes/' + encodeURIComponent(processId) + '/tasks', {title: 'Responder: ' + arg.text.slice(0, 160),
          kind: 'tarefa', origin: 'argumento', origin_ref: arg.id, status: 'aberta'}, 'Tarefa de resposta')}>
        Criar tarefa de resposta</Button>}
      <IconButton label={`Apagar ${arg.id}`} disabled={busy} className="ml-auto text-danger hover:bg-danger-soft hover:text-danger" onClick={remove}>
        <Trash2 size={15} aria-hidden="true"/></IconButton>
    </div>
  </article>
}

function ArgumentEditor({arg, path, busy, run, done}: {arg: Argument; path: string; busy: boolean; run: Run; done: () => void}) {
  const [text, setText] = useState(arg.text)
  const [kind, setKind] = useState<Kind>(arg.kind)
  async function save(event: FormEvent) {
    event.preventDefault()
    if (await run(path, {text: text.trim(), kind}, 'Edição da tese', 'PATCH')) done()
  }
  return <form onSubmit={save} className="space-y-2.5 rounded-lg bg-sunk/60 p-3 ring-1 ring-inset ring-line">
    <Field label="Texto da tese">
      <textarea required maxLength={400} rows={3} value={text} onChange={e => setText(e.target.value)} className={textarea}/>
    </Field>
    <Field label="Tipo">
      <Select value={kind} onChange={e => setKind(e.target.value as Kind)}>
        {kinds.map(k => <option key={k} value={k}>{k}</option>)}
      </Select>
    </Field>
    <div className="flex justify-end gap-2">
      <Button size="sm" type="button" onClick={done}>Cancelar</Button>
      <Button size="sm" variant="primary" type="submit" disabled={busy || !text.trim()}>Salvar</Button>
    </div>
  </form>
}

function RebutPicker({arg, targets, path, busy, run, done}: {arg: Argument; targets: Argument[]; path: string; busy: boolean;
  run: Run; done: () => void}) {
  async function add(id: string) {
    if (id && await run(path, {rebuts: [...arg.rebuts, id]}, 'Rebate', 'PATCH')) done()
  }
  return <div className="rounded-lg bg-sunk/60 p-3 ring-1 ring-inset ring-line">
    <Field label="Tese da parte contrária que esta tese rebate">
      <Select value="" disabled={busy} onChange={e => add(e.target.value)}>
        <option value="">Escolha uma tese</option>
        {targets.map(t => <option key={t.id} value={t.id}>{t.id} · {t.text.slice(0, 90)}</option>)}
      </Select>
    </Field>
  </div>
}

function RulingPicker({arg, decisions, path, busy, run, done}: {arg: Argument; decisions: CaseDocument[]; path: string;
  busy: boolean; run: Run; done: () => void}) {
  const [doc, setDoc] = useState(decisions[0]?.id || '')
  const [result, setResult] = useState<Ruling['result']>('rejeitada')
  async function save(event: FormEvent) {
    event.preventDefault()
    if (await run(path, {ruled: {document: doc, section: null, result}}, 'Decisão da tese', 'PATCH')) done()
  }
  async function clear() {
    if (await run(path, {ruled: null}, 'Decisão da tese', 'PATCH')) done()
  }
  return <form onSubmit={save} className="grid gap-2.5 rounded-lg bg-sunk/60 p-3 ring-1 ring-inset ring-line sm:grid-cols-[1fr_auto_auto] sm:items-end">
    <Field label="Peça de decisão">
      <Select value={doc} onChange={e => setDoc(e.target.value)}>
        {decisions.map(d => <option key={d.id} value={d.id}>{d.title}</option>)}
      </Select>
    </Field>
    <Field label="Resultado">
      <Select value={result} onChange={e => setResult(e.target.value as Ruling['result'])}>
        {results.map(r => <option key={r} value={r}>{r}</option>)}
      </Select>
    </Field>
    <div className="flex gap-2">
      {arg.ruled && <Button size="sm" type="button" disabled={busy} onClick={clear}>Limpar</Button>}
      <Button size="sm" variant="primary" type="submit" disabled={busy || !doc}>Salvar</Button>
    </div>
  </form>
}
