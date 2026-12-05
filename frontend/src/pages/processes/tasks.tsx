import { useState } from 'react'
import { Check, Plus, Trash2 } from 'lucide-react'
import { cn, day, type Row } from '../../lib/utils'
import type { CaseDocument, DocLink, Run, Task } from '../../lib/types'
import { Badge, Button, Disclosure, Field, Hint, IconButton, Select, SectionTitle, fieldClass } from '../../components/ui'
import { PieceTag } from './CaseFiles'

const enc = encodeURIComponent
const originLabels: Record<Task['origin']['type'], string> = {
  movimento: 'Movimento do DataJud', 'decisão': 'Prazo da decisão', argumento: 'Tese sem resposta', manual: 'Cadastrada à mão',
}

/** Prazos e tarefas da sala. O servidor marca `overdue` e `soon` (até cinco dias úteis, com o calendário do tribunal);
 * a interface só mostra. Propostas do DataJud pedem o prazo antes de virar tarefa. */
/** Valores iniciais do formulário de tarefa. */
type Draft = {title: string; amount: string; unit: string}
const blankDraft: Draft = {title: '', amount: '', unit: 'dias úteis'}

export function TasksPanel({item, tasks, run, busy, pieces, docLink}: {item: Row; tasks: Task[]; run: Run; busy: boolean;
  pieces: Map<string, CaseDocument>; docLink: DocLink}) {
  const base = '/processes/' + enc(item.id) + '/tasks'
  // Chave nova a cada abertura: o TaskForm recria os campos com o rascunho.
  const [form, setForm] = useState<{key: number; draft: Draft} | null>(null)
  const openForm = (draft: Draft) => setForm(f => ({key: (f?.key ?? 0) + 1, draft}))
  const deadlines: Row[] = item.deadlines || []
  const proposals = tasks.filter(t => t.status === 'proposta')
  const open = tasks.filter(t => t.status === 'aberta')
  const closed = tasks.filter(t => t.status === 'concluída' || t.status === 'cancelada')

  return <div className="space-y-7">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="max-w-prose space-y-1.5">
        <SectionTitle count={open.length}>Prazos e tarefas abertas</SectionTitle>
        <Hint>Com início e quantidade, o vencimento segue a contagem do CPC: dias úteis excluem o dia de início, respeitam o
          recesso de 20/12 a 20/1 e os feriados do tribunal. Em destaque: vencidas e as que vencem em até cinco dias úteis.</Hint>
      </div>
      <Button size="sm" variant="secondary" disabled={busy} aria-expanded={form !== null}
        onClick={() => form ? setForm(null) : openForm(blankDraft)}>
        <Plus size={15} aria-hidden="true"/> Nova tarefa</Button>
    </div>

    {form && <TaskForm key={form.key} initial={form.draft} members={item.members || []} base={base} busy={busy} run={run}
      done={() => setForm(null)}/>}

    {proposals.length > 0 && <section aria-label="Propostas" className="space-y-3">
      <SectionTitle count={proposals.length}>Propostas</SectionTitle>
      <Hint>Vieram do DataJud e das decisões. Confirme para virar tarefa aberta, com o vencimento calculado.</Hint>
      <ul className="space-y-2.5">{proposals.map(task => <ProposalRow key={task.id} task={task} busy={busy} run={run}/>)}</ul>
    </section>}

    <section aria-label="Tarefas abertas" className="space-y-3">
      {open.length ? <ul className="space-y-2.5">{open.map(task => <TaskRow key={task.id} task={task} busy={busy} run={run}/>)}</ul>
        : <Hint>Nenhuma tarefa aberta.</Hint>}
    </section>

    <section className="space-y-3">
      <SectionTitle count={deadlines.length}>Mencionados nas peças (não calculados)</SectionTitle>
      <Hint>Prazos citados no texto das peças. O sistema não conta o vencimento: confira a contagem antes de criar a tarefa.</Hint>
      {deadlines.length ? <ul className="space-y-2.5">{deadlines.map((d, i) => <li key={i}
        className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-line bg-paper p-4">
        <div className="min-w-0 flex-1 space-y-1.5">
          <p className="text-sm font-semibold text-ink">{d.amount} {d.unit}</p>
          <p className="text-sm leading-relaxed text-ink-2">{d.text}</p>
          <PieceTag doc={d.document} pieces={pieces} docLink={docLink}/>
        </div>
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => openForm(draftOf(d))}>Criar tarefa</Button>
      </li>)}</ul> : <Hint>Nenhum prazo citado nas peças.</Hint>}
    </section>

    {closed.length > 0 && <Disclosure summary={<span className="text-sm font-semibold text-ink">Concluídas e canceladas · {closed.length}</span>}>
      <ul className="divide-y divide-line px-4 pb-2">{closed.map(task => <li key={task.id}
        className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm text-mute">
        <span>{task.title}</span><span>{task.status}{task.due ? ' · ' + day(task.due) : ''}</span>
      </li>)}</ul>
    </Disclosure>}
  </div>
}

function TaskRow({task, busy, run}: {task: Task; busy: boolean; run: Run}) {
  const path = '/tasks/' + enc(task.id)
  return <li className={cn('space-y-2.5 rounded-xl p-4 ring-1 ring-inset',
    task.overdue ? 'bg-danger-soft/50 ring-danger/25' : task.soon ? 'bg-warn-soft/50 ring-warn-line' : 'bg-paper ring-line')}>
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div className="min-w-0">
        <p className="text-sm font-semibold text-ink">{task.title}</p>
        <p className="mt-0.5 text-xs text-mute">
          {task.kind === 'prazo' ? 'Prazo' : 'Tarefa'} · {originLabels[task.origin.type]} · {task.owner || 'sem responsável'}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        {task.overdue && <Badge tone="red">vencida</Badge>}
        {!task.overdue && task.soon && <Badge tone="amber">vence em até 5 dias úteis</Badge>}
        <Badge tone="muted">{task.due ? 'vence em ' + day(task.due) : 'sem vencimento'}</Badge>
      </div>
    </div>
    {task.computed && <p className="text-xs leading-relaxed text-ink-2">{task.computed.regra}</p>}
    <div className="flex flex-wrap items-center gap-1.5 border-t border-line pt-2.5">
      <Button size="sm" variant="secondary" disabled={busy} onClick={() => run(path, {status: 'concluída'}, 'Conclusão da tarefa', 'PATCH')}>
        <Check size={14} aria-hidden="true"/> Concluir</Button>
      <Button size="sm" variant="ghost" disabled={busy} onClick={() => run(path, {status: 'cancelada'}, 'Cancelamento da tarefa', 'PATCH')}>
        Cancelar</Button>
      <IconButton label={`Remover ${task.title}`} disabled={busy} className="ml-auto text-danger hover:bg-danger-soft hover:text-danger"
        onClick={() => confirm(`Remover “${task.title}”?`) && run(path, {}, 'Remoção da tarefa', 'DELETE')}>
        <Trash2 size={15} aria-hidden="true"/></IconButton>
    </div>
  </li>
}

function ProposalRow({task, busy, run}: {task: Task; busy: boolean; run: Run}) {
  const path = '/tasks/' + enc(task.id)
  const [amount, setAmount] = useState(task.amount ? String(task.amount) : '')
  const [unit, setUnit] = useState<string>(task.unit || 'dias úteis')
  // Movimento do DataJud não traz o prazo: a pessoa informa a quantidade e a unidade antes de confirmar.
  const needsTerm = task.amount === null
  const confirmed = () => run(path, needsTerm ? {status: 'aberta', amount: Number(amount), unit} : {status: 'aberta'},
    'Confirmação do prazo', 'PATCH')

  return <li className="space-y-2.5 rounded-xl bg-brand-soft/40 p-4 ring-1 ring-inset ring-brand/20">
    <div className="min-w-0">
      <p className="text-sm font-semibold text-ink">{task.title}</p>
      <p className="mt-0.5 text-xs text-mute">{originLabels[task.origin.type]} · início {task.start ? day(task.start) : 'sem data'}</p>
    </div>
    {needsTerm ? <div className="grid items-end gap-2.5 sm:grid-cols-[120px_minmax(0,1fr)_auto]">
      <Field label="Prazo">
        <input type="number" min={1} max={3650} value={amount} onChange={e => setAmount(e.target.value)} className={fieldClass}/>
      </Field>
      <Field label="Unidade">
        <Select value={unit} onChange={e => setUnit(e.target.value)}>
          <option value="dias úteis">dias úteis</option>
          <option value="dias corridos">dias corridos</option>
        </Select>
      </Field>
      <Button size="sm" variant="primary" disabled={busy || !Number(amount)} onClick={confirmed}>
        <Check size={14} aria-hidden="true"/> Confirmar</Button>
    </div> : <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="primary" disabled={busy} onClick={confirmed}><Check size={14} aria-hidden="true"/> Confirmar</Button>
      {task.computed && <span className="text-xs text-ink-2">Vence em {day(task.computed.vencimento)}</span>}
    </div>}
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="ghost" disabled={busy} onClick={() => run(path, {status: 'cancelada'}, 'Descarte da proposta', 'PATCH')}>
        Descartar</Button>
    </div>
  </li>
}

/** Rascunho para um prazo citado na peça. Quantidade e unidade só entram quando o formulário as tem (dias úteis
 * ou corridos). "Dias" sem qualificação vira dias úteis, o padrão de prazos processuais (CPC, art. 219). */
function draftOf(d: Row): Draft {
  const unit = String(d.unit).replace(/\s+/g, ' ')
  const title = `Prazo de ${d.amount} ${unit}`.slice(0, 200)
  if (/corrido/.test(unit)) return {title, amount: String(d.amount), unit: 'dias corridos'}
  if (/útil/.test(unit) || /^dias?$/.test(unit)) return {title, amount: String(d.amount), unit: 'dias úteis'}
  return {...blankDraft, title}
}

function TaskForm({members, base, busy, run, done, initial}: {members: string[]; base: string; busy: boolean; run: Run;
  done: () => void; initial: Draft}) {
  const [title, setTitle] = useState(initial.title)
  const [kind, setKind] = useState('prazo')
  const [start, setStart] = useState('')
  const [amount, setAmount] = useState(initial.amount)
  const [unit, setUnit] = useState(initial.unit)
  const [owner, setOwner] = useState('')

  async function save() {
    if (!title.trim()) return
    const created = await run(base, {title: title.trim(), kind, start: start || null, amount: amount ? Number(amount) : null,
      unit: amount ? unit : null, owner: owner || null}, 'Criação da tarefa')
    if (created) done()
  }

  return <form aria-label="Nova tarefa" className="grid gap-3 rounded-2xl bg-sunk/70 p-5 ring-1 ring-line sm:grid-cols-2"
    onSubmit={e => {e.preventDefault(); void save()}}>
    <Field label="Título" className="sm:col-span-2">
      <input value={title} maxLength={200} onChange={e => setTitle(e.target.value)} className={fieldClass} required/>
    </Field>
    <Field label="Tipo">
      <Select value={kind} onChange={e => setKind(e.target.value)}>
        <option value="prazo">Prazo</option>
        <option value="tarefa">Tarefa</option>
      </Select>
    </Field>
    <Field label="Início da contagem">
      <input type="date" value={start} onChange={e => setStart(e.target.value)} className={fieldClass}/>
    </Field>
    <Field label="Quantidade">
      <input type="number" min={1} max={3650} value={amount} onChange={e => setAmount(e.target.value)} className={fieldClass}/>
    </Field>
    <Field label="Unidade">
      <Select value={unit} onChange={e => setUnit(e.target.value)}>
        <option value="dias úteis">dias úteis</option>
        <option value="dias corridos">dias corridos</option>
      </Select>
    </Field>
    <Field label="Responsável" className="sm:col-span-2">
      <Select value={owner} onChange={e => setOwner(e.target.value)}>
        <option value="">Sem responsável</option>
        {members.map(name => <option key={name} value={name}>{name}</option>)}
      </Select>
    </Field>
    <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
      <Button type="submit" variant="primary" disabled={busy || !title.trim()}>Criar</Button>
      <Hint className="text-xs">Com início e quantidade, o vencimento e a explicação da contagem são calculados ao salvar.</Hint>
    </div>
  </form>
}
