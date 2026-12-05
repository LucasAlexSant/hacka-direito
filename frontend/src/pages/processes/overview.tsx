import { useState, type ReactNode } from 'react'
import { ArrowRight, Check } from 'lucide-react'
import { useData } from '../../lib/api'
import { areas, phaseLabel, risks } from '../../lib/catalog'
import type { Board, CaseDocument, DocLink, Pendencia, PartySide, Readiness, Run, Task } from '../../lib/types'
import { brl, day, plural, type Row } from '../../lib/utils'
import { LegalAlert } from '../../components/Legal'
import { Badge, Button, Hint, Notice, SectionTitle } from '../../components/ui'
import { FilePicker } from './AttachDocument'
import { PieceTag, pieceLabel } from './CaseFiles'
import { NotesPanel } from './notes'

const TAB_NAMES: Record<string, string> = {painel: 'Painel', andamento: 'Andamento', teses: 'Teses', analises: 'Análises',
  prazos: 'Prazos', fundamentos: 'Fundamentos', relacoes: 'Relações'}

/** Texto do botão de uma pendência: a aba que ela abre, ou a ação própria quando o Painel resolve sozinho. */
function actionText(p: Pendencia) {
  if (p.code === 'ficha_incompleta') return 'Ver checklist'
  if (p.code === 'peca_nao_conferida') return 'Conferir peças'
  return `Abrir ${TAB_NAMES[p.tab] ?? p.tab}`
}

/** Painel da sala: o que falta, o que exige atenção agora, as teses sem resposta, os pedidos e a ficha do caso.
 * Tudo vem do servidor; a tela só organiza e leva a cada ação. */
export function OverviewPanel({item, tasks, pieces, docLink, revision, busy, run, roles, go, analyze, prepareHearing, edit, attach,
  openPiece, openContract}: {item: Row; tasks: Task[]; pieces: Map<string, CaseDocument>; docLink: DocLink; revision: number; busy: boolean;
  run: Run; roles: Record<string, string[]>; go: (tab: string) => void; analyze: (mode: string) => void;
  prepareHearing: () => void; edit: (section?: string) => void; attach: (files: File[]) => void; openPiece: (doc: string) => void;
  openContract: (id: string) => void}) {
  const base = '/processes/' + encodeURIComponent(item.id)
  const readiness: Readiness = item.readiness || {done: 0, total: 0, items: []}
  const situation = item.situation
  const pendencias: Pendencia[] = item.pendencias || []
  const clientSide = (item.client?.side || '') as PartySide | ''
  const board = useData<Board | null>(clientSide ? base + '/board' : '', null, revision)
  const docs: CaseDocument[] = item.case_documents || []
  const hideKey = 'lexgraph:checklist-oculto:' + item.id
  const [hidden, setHidden] = useState(() => window.localStorage.getItem(hideKey) === '1')
  const [more, setMore] = useState(false)

  const pending = readiness.items.filter(i => !i.done)
  const section: Record<string, string> = {number: 'processo', client: 'partes', adverse: 'partes', phase: 'caso', objective: 'caso', owner: 'equipe'}
  const firstUnreviewed = docs.find(d => !d.reviewed)
  const hide = () => {
    window.localStorage.setItem(hideKey, '1')
    setHidden(true)
  }
  /** O checklist "Complete a sala" fica neste Painel: a pendência de ficha só leva até ele, sem repetir os itens. */
  const revealChecklist = () => {
    setHidden(false)
    window.localStorage.removeItem(hideKey)
    window.setTimeout(() => document.getElementById('checklist-title')?.scrollIntoView({block: 'center', behavior: 'smooth'}), 0)
  }
  const resolve = (p: Pendencia) => {
    if (p.code === 'ficha_incompleta') return revealChecklist()
    if (p.code === 'peca_nao_conferida' && firstUnreviewed) return openPiece(firstUnreviewed.id)
    go(p.tab)
  }

  const openTasks = tasks.filter(t => t.status === 'aberta')
  const overdue = openTasks.filter(t => t.overdue)
  const soon = openTasks.filter(t => t.soon && !t.overdue)
  const alerts: Row[] = item.alerts || []
  const attention: ReactNode[] = [
    ...overdue.map(t => <TaskLine key={'v' + t.id} task={t} tone="danger" onOpen={() => go('prazos')}/>),
    ...alerts.map((a, i) => ({a, i})).filter(({a}) => a.level === 'alta').map(({a, i}) => <AlertLine key={'h' + i} alert={a} docLink={docLink}
      pieces={pieces} openContract={openContract}/>),
    ...soon.map(t => <TaskLine key={'s' + t.id} task={t} tone="warn" onOpen={() => go('prazos')}/>),
    ...(situation?.proposals.tasks ? [<ProposalLine key="pt" text={plural(situation.proposals.tasks, 'tarefa proposta', 'tarefas propostas')}
      onOpen={() => go('prazos')}/>] : []),
    ...(situation?.proposals.arguments ? [<ProposalLine key="pa" text={plural(situation.proposals.arguments, 'tese proposta pela IA', 'teses propostas pela IA')}
      onOpen={() => go('teses')}/>] : []),
    ...alerts.map((a, i) => ({a, i})).filter(({a}) => a.level === 'média').map(({a, i}) => <AlertLine key={'m' + i} alert={a} docLink={docLink}
      pieces={pieces} openContract={openContract}/>),
  ]
  const shown = more ? attention : attention.slice(0, 4)

  const withoutAnswer = board?.columns?.sem_resposta || []
  const requests: Row[] = item.requests || []
  const sideOf = (doc: string) => pieces.get(doc)?.side ?? null
  const ours = requests.filter(r => clientSide && sideOf(r.document) === clientSide)
  const theirs = requests.filter(r => clientSide && (sideOf(r.document) === 'Polo ativo' || sideOf(r.document) === 'Polo passivo')
    && sideOf(r.document) !== clientSide)
  const others = clientSide ? requests.filter(r => !ours.includes(r) && !theirs.includes(r)) : requests

  const profile: Row = item.profile || {}
  const value: Row | null = item.value
  const valueOrigin = !value ? null : value.source === 'informado' ? 'informado'
    : pieceLabel(pieces.get(value.source) ?? {piece: 'peça', filed: null})
  const owner = profile.owner ? (roles[profile.owner]?.[0] ?? profile.owner) : null
  const contracts: Row[] = item.contract_links || []
  const riskText = risks.find(([v]) => v === profile.risk)?.[1]
  const areaText = areas.find(([v]) => v === profile.area)?.[1]

  return <div className="grid items-start gap-8 @3xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
    <div className="min-w-0 space-y-8">
      <section aria-labelledby="pendencias-title" className="space-y-3 rounded-2xl bg-sunk/50 p-5 ring-1 ring-line">
        <SectionTitle count={pendencias.length}><span id="pendencias-title">Pendências</span></SectionTitle>
        {pendencias.length ? <ul className="divide-y divide-line">{pendencias.map(p => <li key={p.code}
          className="flex flex-wrap items-center justify-between gap-3 py-2.5 text-sm">
          <span className="text-ink-2">{p.label}</span>
          <div className="flex items-center gap-3">
            <span className="text-xs font-medium text-mute tabular-nums">{p.count}</span>
            <Button size="sm" variant="secondary" onClick={() => resolve(p)}>{actionText(p)}</Button>
          </div>
        </li>)}</ul>
          : <Notice tone="ok" icon={<Check size={16} aria-hidden="true"/>}>Sem pendências</Notice>}
      </section>

      {pending.length > 0 && !hidden && <section aria-labelledby="checklist-title" className="space-y-4 rounded-2xl bg-brand-soft/30 p-5 ring-1 ring-brand/15">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 id="checklist-title" className="text-[15px] font-semibold text-ink">Complete a sala</h3>
          <span className="text-xs text-mute tabular-nums">{readiness.done} de {readiness.total}</span>
        </div>
        <div role="progressbar" aria-label="Itens da sala concluídos" aria-valuemin={0} aria-valuemax={readiness.total}
          aria-valuenow={readiness.done} className="h-1.5 overflow-hidden rounded-full bg-line">
          <span className="block h-full rounded-full bg-brand transition-[width] duration-200" style={{width: `${readiness.total ? (readiness.done / readiness.total) * 100 : 0}%`}}/>
        </div>
        <ul className="divide-y divide-line">{pending.map(entry => <li key={entry.key} className="flex flex-wrap items-center justify-between gap-3 py-2.5 text-sm">
          <span className="text-ink-2">{entry.label}</span>
          <div className="flex flex-wrap items-center gap-2">
            {section[entry.key] && <Button size="sm" variant="secondary" onClick={() => edit(section[entry.key])}>Editar ficha</Button>}
            {entry.key === 'pieces' && <FilePicker disabled={busy} onFiles={attach} label="Anexar peça" multiple/>}
            {entry.key === 'reviewed' && firstUnreviewed && <Button size="sm" variant="secondary" onClick={() => openPiece(firstUnreviewed.id)}>Conferir peças</Button>}
            {entry.key === 'deadline' && <>
              <Button size="sm" variant="secondary" onClick={() => go('prazos')}>Cadastrar prazo</Button>
              <Button size="sm" variant="ghost" disabled={busy}
                onClick={() => run(base, {profile: {no_deadline: true}}, 'Prazo da sala', 'PATCH')}>Não há prazo</Button>
            </>}
          </div>
        </li>)}</ul>
        <div className="flex justify-end"><Button size="sm" variant="link" onClick={hide}>Ocultar</Button></div>
      </section>}

      <section aria-labelledby="attention-title" className="space-y-3">
        <SectionTitle count={attention.length}>
          <span id="attention-title">Exige atenção</span>
        </SectionTitle>
        {attention.length ? <>
          <ul className="space-y-2.5">{shown}</ul>
          {attention.length > 4 && <Button size="sm" variant="link" onClick={() => setMore(m => !m)}>
            {more ? 'Mostrar menos' : `Mostrar mais ${plural(attention.length - 4, 'item', 'itens')}`}</Button>}
        </> : <Notice tone="ok" icon={<Check size={16} aria-hidden="true"/>}>Nada exige atenção agora.</Notice>}
      </section>

      {clientSide && <section className="space-y-3" aria-labelledby="without-answer-title">
        <SectionTitle count={withoutAnswer.length}><span id="without-answer-title">Teses sem resposta</span></SectionTitle>
        {withoutAnswer.length ? <ul className="space-y-2.5">{withoutAnswer.slice(0, 3).map(({argument}) => <li key={argument.id}
          className="space-y-3 rounded-xl bg-sunk/70 p-4 ring-1 ring-line">
          <p className="text-sm leading-relaxed text-ink-2">{argument.text}</p>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <PieceTag doc={argument.document} section={argument.section} pieces={pieces} docLink={docLink}/>
            <Button size="sm" variant="secondary" onClick={() => analyze('responder')}>Preparar resposta</Button>
          </div>
        </li>)}</ul> : <Hint>Nenhuma tese sem resposta.</Hint>}
      </section>}

      <section className="space-y-4" aria-labelledby="requests-title">
        <SectionTitle count={requests.length}><span id="requests-title">Pedidos</span></SectionTitle>
        {!requests.length ? <Hint>Nenhum pedido enumerado nas peças.</Hint>
          : clientSide ? <div className="grid gap-6">
            <RequestGroup title="Pedidos do cliente" items={ours} pieces={pieces} docLink={docLink}/>
            <RequestGroup title="Pedidos da parte contrária" items={theirs} pieces={pieces} docLink={docLink}/>
            {others.length > 0 && <RequestGroup title="Outros" items={others} pieces={pieces} docLink={docLink}/>}
          </div> : <div className="space-y-3">
            <Hint>Defina o cliente para separar os pedidos por parte.</Hint>
            <RequestGroup title="Pedidos" items={requests} pieces={pieces} docLink={docLink} plain/>
          </div>}
      </section>
    </div>

    <aside className="min-w-0 space-y-8">
      <section aria-labelledby="case-title" className="space-y-4 rounded-2xl bg-sunk/50 p-5 ring-1 ring-line">
        <h3 id="case-title" className="text-[15px] font-semibold text-ink">Ficha do caso</h3>
        <dl className="grid gap-3 text-sm">
          <FactRow label="Área">{areaText || <Missing/>}</FactRow>
          <FactRow label="Fase">{profile.phase ? phaseLabel(profile.phase) : <Missing/>}</FactRow>
          <FactRow label="Valor da causa">{value ? <span>{value.text} <span className="text-xs text-mute">· {valueOrigin}</span></span> : <Missing/>}</FactRow>
          <FactRow label="Risco">{riskText ? <span>{riskText}{profile.provision != null && <span className="block text-xs text-mute">
            Provisão {brl(profile.provision)} · não vai à IA</span>}</span> : <Missing/>}</FactRow>
          <FactRow label="Responsável">{owner || <Missing/>}</FactRow>
          <FactRow label="Contratos">{contracts.length ? <span className="flex flex-wrap gap-1.5">{contracts.map(c => <Button key={c.id} size="sm" variant="link"
            onClick={() => openContract(c.id)}>{c.id}</Button>)}</span> : <Missing text="nenhum ligado"/>}</FactRow>
          <FactRow label="Objetivo">{profile.objective ? <span className="space-y-1.5">
            <span className="block leading-relaxed text-ink-2">{profile.objective}</span>
            <Badge tone={profile.objective_ai === false ? 'muted' : 'brand'}>{profile.objective_ai === false ? 'não enviado à IA' : 'usado pela IA'}</Badge>
          </span> : <Missing/>}</FactRow>
        </dl>
        <Button size="sm" variant="secondary" onClick={() => edit('processo')}>Editar ficha</Button>
      </section>

      <section aria-labelledby="ai-title" className="space-y-3">
        <h3 id="ai-title" className="text-[15px] font-semibold text-ink">Análises com IA</h3>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => analyze('resumo')}>Resumo</Button>
          <Button size="sm" onClick={() => analyze('criticos')}>Pontos críticos</Button>
          <Button size="sm" onClick={() => analyze('providencias')}>Próximos passos</Button>
          <Button size="sm" variant="secondary" onClick={prepareHearing}>Preparar audiência</Button>
        </div>
        <Button size="sm" variant="link" onClick={() => go('analises')}>Todas as análises <ArrowRight size={14} aria-hidden="true"/></Button>
      </section>

      <NotesPanel item={item} revision={revision} run={run} pieces={pieces}/>
    </aside>
  </div>
}

function FactRow({label, children}: {label: string; children: ReactNode}) {
  return <div className="grid grid-cols-[104px_minmax(0,1fr)] gap-3">
    <dt className="text-xs font-medium text-mute">{label}</dt>
    <dd className="min-w-0 text-ink">{children}</dd>
  </div>
}

function Missing({text = 'Não informado'}: {text?: string}) {
  return <span className="text-mute">{text}</span>
}

function TaskLine({task, tone, onOpen}: {task: Task; tone: 'danger' | 'warn'; onOpen: () => void}) {
  const danger = tone === 'danger'
  const when = danger ? `vencido em ${day(task.due ?? '')}` : `vence em ${day(task.due ?? '')}`
  return <li className={danger ? 'flex flex-wrap items-center justify-between gap-3 rounded-xl bg-danger-soft/50 p-3.5 ring-1 ring-danger/20'
    : 'flex flex-wrap items-center justify-between gap-3 rounded-xl bg-warn-soft/50 p-3.5 ring-1 ring-warn-line'}>
    <div className="min-w-0">
      <p className="text-sm font-semibold text-ink">{task.title}</p>
      <p className={danger ? 'text-xs font-medium text-danger' : 'text-xs font-medium text-warn'}>
        {danger ? 'Prazo vencido' : 'Até 5 dias úteis'} · {when}{task.owner ? ` · ${task.owner}` : ''}</p>
    </div>
    <Button size="sm" variant="secondary" onClick={onOpen}>Ver prazos</Button>
  </li>
}

function ProposalLine({text, onOpen}: {text: string; onOpen: () => void}) {
  return <li className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-brand-soft/40 p-3.5 ring-1 ring-inset ring-brand/20">
    <p className="text-sm font-medium text-ink">{text} para confirmar</p>
    <Button size="sm" variant="secondary" onClick={onOpen}>Revisar</Button>
  </li>
}

function AlertLine({alert, docLink, pieces, openContract}: {alert: Row; docLink: DocLink; pieces: Map<string, CaseDocument>;
  openContract: (id: string) => void}) {
  return <li><LegalAlert alert={alert} docLink={docLink} document={alert.documents?.[0]} openContract={openContract}
    origin={<PieceTag doc={alert.documents?.[0]} section={alert.section} pieces={pieces} docLink={docLink}/>}/></li>
}

function RequestGroup({title, items, pieces, docLink, plain = false}: {title: string; items: Row[]; pieces: Map<string, CaseDocument>;
  docLink: DocLink; plain?: boolean}) {
  if (!items.length) return null
  return <div className="space-y-2.5">
    {!plain && <p className="text-xs font-semibold tracking-[.12em] text-mute uppercase">{title} · {items.length}</p>}
    <ol className="space-y-2.5">{items.map((r, i) => <li key={i}
      className="flex gap-3 rounded-xl bg-sunk/70 px-4 py-3 text-sm leading-relaxed text-ink-2 ring-1 ring-line">
      <span className="mt-px grid size-5 shrink-0 place-items-center rounded-md bg-paper font-mono text-[11px] font-semibold text-brand ring-1 ring-line">{i + 1}</span>
      <span className="min-w-0 flex-1">{r.text}</span>
      <PieceTag doc={r.document} pieces={pieces} docLink={docLink}/>
    </li>)}</ol>
  </div>
}
