import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { motion } from 'motion/react'
import { BadgeCheck, FileSearch, Network, Plus, Search, Sparkles, TriangleAlert, UploadCloud, type LucideIcon } from 'lucide-react'
import { api, currentProfile, useData, useDataState, waitForJob } from '../../lib/api'
import { cn, type Row } from '../../lib/utils'
import type { Analysis, CaseDocument, DocLink, Run, Task } from '../../lib/types'
import { Badge, Button, Disclosure, Hint, Notice, PageHeader, Skeleton, Tabs, fieldClass } from '../../components/ui'
import { CaseFiles } from './CaseFiles'
import { NewRoomWizard, emptyWizard, type WizardDraft } from './NewRoomWizard'
import { TasksPanel } from './tasks'
import { FilePicker } from './AttachDocument'
import { ArgumentsPanel } from './arguments'
import { AndamentoPanel } from './andamento'
import { aiReady, extractable, extractTheses, type Progress } from './extraction'
import { RoomHeader } from './RoomHeader'
import { SituationStrip } from './SituationStrip'
import { AnalysisPanel, LawPanel, RelationsPanel, hasProblem } from './panels'
import { OverviewPanel } from './overview'
import { EditProfile } from './EditProfile'
import { PieceDrawer } from './PieceDrawer'

const empty: Row = {}
const capabilities: [LucideIcon, string, string][] = [
  [BadgeCheck, 'Número CNJ', 'Dígito verificador, tribunal, segmento e origem.'],
  [TriangleAlert, 'Citações conferidas', 'Leis revogadas, artigos inexistentes e súmulas canceladas.'],
  [Network, 'Vínculo com contratos', 'Fornecedores e contratos do grafo ligados ao processo.'],
  [Sparkles, 'Análise com IA', 'Resumo, pontos críticos, polos e próximos passos.'],
]
const matchesQuery = (r: Row, q: string) => [r.number, r.title, r.classe, r.court, ...(r.parties || []).map((p: Row) => p.name)]
  .filter(Boolean).join(' ').toLowerCase().includes(q.trim().toLowerCase())

/** Salas de processo: uma sala reúne as peças de um número CNJ. Lista à esquerda, detalhe e autos à direita. */
export function Processes({revision, busy, run, docLink, selected, select, openContract, remove, roles, refresh, today}: {revision: number;
  busy: boolean; run: Run; docLink: DocLink; selected: string; select: (id: string) => void; openContract: (id: string) => void;
  remove: (id: string) => void; roles: Record<string, string[]>; refresh: () => void; today: string}) {
  const {data: rows, ready, current} = useDataState<Row[]>('/processes', [], revision)
  const [query, setQuery] = useState('')
  const [creating, setCreating] = useState(false)
  // Rascunho do assistente: só em memória, nesta página. Nunca vai para localStorage (há CPF e estratégia do cliente).
  const [draft, setDraft] = useState<WizardDraft>(() => emptyWizard(currentProfile()))
  const [progress, setProgress] = useState<Record<string, Progress>>({})
  const [extractedAt, setExtractedAt] = useState(0)
  /** Sala criada pela última peça avulsa (`matched: false`). Mostra o aviso "Completar ficha" até a pessoa trocar de sala. */
  const [piecedRoom, setPiecedRoom] = useState('')
  const id = rows.some(r => r.id === selected) ? selected : rows[0]?.id || ''
  // Só busca o detalhe com a lista da revisão atual: após uma remoção, a lista antiga ainda cita o processo apagado.
  const item = useData<Row>(current && id ? '/processes/' + encodeURIComponent(id) : '', empty, revision)
  const visible = rows.filter(r => !query.trim() || matchesQuery(r, query))

  async function upload(file: File) {
    const data = new FormData()
    data.append('file', file)
    const result = await run('/processes', data, 'Leitura e verificação do processo')
    if (result) {
      select(result.id)
      setPiecedRoom(result.matched === false ? result.id : '')
      const added = result.added ?? (result.case_documents?.length === 1 ? result.case_documents[0].id : undefined)
      await afterAttach(result.id, {...result, added})
    }
  }
  async function sample() {
    const result = await run('/processes/sample?completo=true', {}, 'Anexação do processo de exemplo')
    if (result) choose(result.id)
  }
  /** Troca de sala pela lista, pelas relações ou pelo exemplo. Tira o aviso de sala criada por peça. */
  function choose(roomId: string) {
    setPiecedRoom('')
    select(roomId)
  }
  /** Fecha o assistente e seleciona a sala. Sala criada zera o rascunho para a próxima. */
  function openRoom(roomId: string, created: boolean) {
    setCreating(false)
    if (created) setDraft(emptyWizard(currentProfile()))
    select(roomId)
  }

  /** Extração de teses de uma peça de polo ou do juízo. O andamento aparece em `CaseFiles`; ao concluir, a aba
   * Argumentos é recarregada. */
  async function extract(processId: string, doc: string) {
    const show = (text: string, error = false) => setProgress(p => ({...p, [doc]: {text, error}}))
    show('na fila')
    try {
      await extractTheses(processId, doc, stage => show(stage))
      setProgress(p => {
        const next = {...p}
        delete next[doc]
        return next
      })
      setExtractedAt(n => n + 1)
    } catch (e) {
      show((e as Error).message, true)
    }
  }
  /** Resumo de uma peça por IA, como tarefa. Ao concluir, a sala é recarregada para mostrar o resumo em Autos. */
  async function summarize(processId: string, doc: string) {
    const key = 'resumo:' + doc
    const show = (text: string, error = false) => setProgress(p => ({...p, [key]: {text, error}}))
    show('na fila')
    try {
      const job = await api('/processes/' + encodeURIComponent(processId) + '/documents/' + encodeURIComponent(doc) + '/digest', {})
      await waitForJob(job.id, stage => show(stage))
      setProgress(p => {
        const next = {...p}
        delete next[key]
        return next
      })
      refresh()
    } catch (e) {
      show((e as Error).message, true)
    }
  }
  /** Depois de anexar peça de polo ou do juízo, extrai as teses sozinho se houver IA aprovada e configurada. */
  async function afterAttach(processId: string, detail: Row) {
    const added = (detail.case_documents || []).find((d: CaseDocument) => d.id === detail.added)
    if (!added || !extractable(added.side)) return
    if (await aiReady().catch(() => false)) await extract(processId, added.id)
  }

  return <div className="space-y-8">
    <PageHeader eyebrow="Acervo e análise" title="Processos judiciais"
      description="Uma sala reúne as peças de um processo: partes, leis e precedentes citados, cronologia e alertas. Cada peça entra com tipo, polo e data de protocolo.">
      <Button variant="primary" disabled={busy} onClick={() => setCreating(true)}><Plus size={16}/> Nova sala</Button>
      <FilePicker disabled={busy} onFiles={files => void upload(files[0])} label={busy ? 'Processando…' : 'Anexar peça avulsa'} variant="secondary"/>
    </PageHeader>

    {busy && <div aria-hidden="true" className="h-0.5 overflow-hidden rounded-full bg-brand-soft">
      <motion.div className="h-full w-1/3 rounded-full bg-brand" animate={{x: ['-100%', '320%']}}
        transition={{repeat: Infinity, duration: 1.1, ease: 'easeInOut'}}/>
    </div>}

    {!ready ? <ProcessesSkeleton/>
      : !rows.length ? <Onboarding busy={busy} onCreate={() => setCreating(true)} onFile={upload} sample={sample}/>
      : <div className="grid items-start gap-6 xl:grid-cols-[300px_minmax(0,1fr)]">
        <ProcessList rows={visible} total={rows.length} id={id} query={query} setQuery={setQuery} select={choose}
          busy={busy} sample={sample}/>
        {item.id === id ? <ProcessDetail key={id} item={item} revision={revision} busy={busy} roles={roles} run={run}
          docLink={docLink} select={choose} openContract={openContract} remove={remove} extract={extract}
          summarize={summarize} afterAttach={afterAttach} progress={progress} extractedAt={extractedAt} refresh={refresh}
          fromPiece={piecedRoom === id} dismissFromPiece={() => setPiecedRoom('')}/>
          : <DetailSkeleton/>}
      </div>}
    {creating && <NewRoomWizard draft={draft} setDraft={setDraft} today={today} roles={roles} revision={revision} refresh={refresh}
      afterAttach={afterAttach} creator={currentProfile()} onClose={() => setCreating(false)} onOpen={openRoom}/>}
  </div>
}

function Onboarding({busy, onCreate, onFile, sample}: {busy: boolean; onCreate: () => void; onFile: (file: File) => void; sample: () => void}) {
  const [dragging, setDragging] = useState(false)
  return <div className="space-y-6">
    <div onDragOver={e => {e.preventDefault(); if (!busy) setDragging(true)}} onDragLeave={() => setDragging(false)}
      onDrop={e => {e.preventDefault(); setDragging(false); const file = e.dataTransfer.files[0]; if (file && !busy) onFile(file)}}
      className={cn('flex flex-col items-center gap-5 rounded-3xl border border-dashed px-6 py-14 text-center transition-colors duration-200 md:py-16',
        dragging ? 'border-brand bg-brand-soft/60' : 'border-line-strong bg-paper')}>
      <motion.span animate={{y: dragging ? -4 : 0}} transition={{type: 'spring', stiffness: 400, damping: 22}}
        className="grid size-14 place-items-center rounded-2xl bg-brand-soft text-brand">
        <UploadCloud size={26} aria-hidden="true"/>
      </motion.span>
      <div className="max-w-md space-y-2">
        <h2 className="font-display text-2xl font-medium tracking-tight text-ink">{dragging ? 'Solte o arquivo para anexar' : 'Anexe a peça do processo'}</h2>
        <p className="text-sm leading-relaxed text-mute">Arraste o arquivo para cá ou escolha no computador. Aceita PDF com texto, TXT, Markdown ou o JSON da API pública do DataJud. A peça entra na sala do mesmo número CNJ, ou cria uma sala.</p>
      </div>
      <div className="flex flex-wrap justify-center gap-2">
        <Button variant="primary" disabled={busy} onClick={onCreate}><Plus size={16}/> Criar sala</Button>
        <FilePicker disabled={busy} onFiles={files => onFile(files[0])} label={busy ? 'Processando…' : 'Anexar uma peça'} variant="secondary"/>
        <Button variant="secondary" disabled={busy} onClick={sample}><FileSearch size={16}/> Ver exemplo</Button>
      </div>
    </div>
    <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {capabilities.map(([Icon, title, text]) => <li key={title} className="flex gap-3.5 rounded-2xl bg-paper p-4 ring-1 ring-line">
        <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand"><Icon size={17} aria-hidden="true"/></span>
        <div className="min-w-0"><p className="text-sm font-semibold text-ink">{title}</p><p className="mt-1 text-sm leading-relaxed text-mute">{text}</p></div>
      </li>)}
    </ul>
  </div>
}

function ProcessList({rows, total, id, query, setQuery, select, busy, sample}: {rows: Row[]; total: number;
  id: string; query: string; setQuery: (q: string) => void; select: (id: string) => void; busy: boolean; sample: () => void}) {
  const groups: [string, Row[]][] = [['Com número CNJ', rows.filter(r => r.number)], ['Sem número CNJ', rows.filter(r => !r.number)]]
  return <aside className="space-y-3 xl:sticky xl:top-24">
    <div className="flex items-center justify-between px-1">
      <h2 className="text-sm font-semibold text-ink">Salas</h2>
      <span className="text-xs text-mute tabular-nums">{total}</span>
    </div>
    {total > 3 && <label className="relative block">
      <Search size={15} aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint"/>
      <span className="sr-only">Buscar processo</span>
      <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Número, classe ou parte" className={cn(fieldClass, 'pl-9')}/>
    </label>}
    {groups.map(([label, group]) => group.length > 0 && <div key={label} className="space-y-1.5">
      <p className="px-1 text-[11px] font-semibold tracking-[.16em] text-mute uppercase">{label}</p>
      <ul className="space-y-1.5">
      {group.map(r => {
        const active = r.id === id
        const high = r.alerts?.alta > 0
        const mid = !high && r.alerts?.['média'] > 0
        return <li key={r.id}>
          <button type="button" aria-pressed={active} onClick={() => select(r.id)}
            className={cn('group relative w-full rounded-xl px-4 py-3.5 text-left transition-all duration-200',
              active ? 'bg-paper shadow-card ring-1 ring-line' : 'hover:bg-paper/70')}>
            {active && <motion.span layoutId="process-active" aria-hidden="true" className="absolute inset-y-3 left-0 w-[3px] rounded-full bg-brand"
              transition={{type: 'spring', stiffness: 500, damping: 40}}/>}
            <span className="flex items-start justify-between gap-2">
              <span className={cn('min-w-0 font-mono text-[13px] leading-snug break-words', active ? 'text-ink' : 'text-ink-2')}>{r.number || r.title}</span>
              {high && <Badge tone="red">{r.alerts.alta}</Badge>}
              {mid && <Badge tone="amber">{r.alerts['média']}</Badge>}
            </span>
            <span className="mt-1 block truncate text-xs text-mute">{[r.classe, r.court].filter(Boolean).join(' · ')}</span>
            <span className="mt-1 block text-xs text-mute">{r.documents} {r.documents === 1 ? 'peça' : 'peças'}</span>
            <span className="mt-2 line-clamp-2 block text-sm text-ink-2">{(r.parties || []).map((p: Row) => p.name).join(' × ')}</span>
          </button>
        </li>
      })}
    </ul>
    </div>)}
    {!rows.length && <Hint className="px-1">Nenhuma sala encontrada.</Hint>}
    <div className="px-1 pt-1">
      <Button size="sm" variant="link" disabled={busy} onClick={sample}>Carregar exemplo</Button>
    </div>
  </aside>
}

function ProcessesSkeleton() {
  return <div className="grid gap-6 xl:grid-cols-[300px_minmax(0,1fr)]">
    <div className="space-y-2"><Skeleton className="h-20 rounded-xl"/><Skeleton className="h-20 rounded-xl"/><Skeleton className="h-20 rounded-xl"/></div>
    <DetailSkeleton/>
  </div>
}

function DetailSkeleton() {
  return <div role="status" aria-label="Carregando processo" className="space-y-4">
    <Skeleton className="h-64 rounded-2xl"/>
    <Skeleton className="h-96 rounded-2xl"/>
  </div>
}

/** Verdadeiro a partir de `xl` (1280 px): a coluna Autos fica ao lado das abas. Abaixo disso, vira um bloco recolhível. */
function useWide() {
  const query = '(min-width: 1280px)'
  const [wide, setWide] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const media = window.matchMedia(query)
    const sync = () => setWide(media.matches)
    media.addEventListener('change', sync)
    return () => media.removeEventListener('change', sync)
  }, [])
  return wide
}

function ProcessDetail({item, revision, busy, roles, run, docLink, select, openContract, remove, extract, summarize,
  afterAttach, progress, extractedAt, refresh, fromPiece, dismissFromPiece}: {item: Row; revision: number; busy: boolean; roles: Record<string, string[]>; run: Run;
  docLink: DocLink; select: (id: string) => void; openContract: (id: string) => void; remove: (id: string) => void;
  extract: (processId: string, doc: string) => void; summarize: (processId: string, doc: string) => void;
  afterAttach: (processId: string, detail: Row) => void; progress: Record<string, Progress>; extractedAt: number; refresh: () => void;
  /** Sala acabou de ser criada por peça avulsa, sem ficha. */
  fromPiece: boolean; dismissFromPiece: () => void}) {
  /** Aba aberta. Fica aqui, então dura enquanto a sala está na tela; `key={id}` em `Processes` recria este componente
   * ao trocar de sala, e a aba volta ao Painel. */
  const [tab, setTab] = useState('painel')
  const wide = useWide()
  const [analysisView, setAnalysisView] = useState<'ai' | 'consistency'>('ai')
  const [request, setRequest] = useState<{mode: string; at: number} | null>(null)
  const [check, setCheck] = useState<Analysis>(item.consistency ? {result: item.consistency} : {})
  const tasks: Task[] = useData<Task[]>('/processes/' + encodeURIComponent(item.id) + '/tasks', [], revision)
  const [fresh, setFresh] = useState('')
  const [editing, setEditing] = useState<{section?: string} | null>(null)
  const [openDoc, setOpenDoc] = useState<string | null>(null)
  const [attaching, setAttaching] = useState(false)
  const [failures, setFailures] = useState<string[]>([])
  const pieces = useMemo(() => new Map<string, CaseDocument>((item.case_documents || []).map((d: CaseDocument) => [d.id, d] as const)),
    [item.case_documents])
  const norms: Row[] = item.norms || []
  const precedents: Row[] = item.precedents || []
  const issues = norms.filter(hasProblem).length + precedents.filter(p => p.status === 'cancelada').length

  /** Botões do Painel: abrem a aba Análises e geram o modo escolhido com todas as peças. */
  function analyze(value: string) {
    setTab('analises'); setAnalysisView('ai'); setRequest({mode: value, at: Date.now()})
  }
  async function runCheck() {
    setCheck(c => ({...c, loading: true, error: undefined}))
    try {
      // A análise roda como tarefa em segundo plano: a API responde com o job e o resultado sai quando ele conclui.
      const job = await api('/processes/' + encodeURIComponent(item.id) + '/consistency', {})
      const done = await waitForJob(job.id)
      setCheck({result: done.result})
    } catch (e) { setCheck({error: (e as Error).message}) }
  }

  const docs: CaseDocument[] = item.case_documents || []
  const openedDoc = docs.find(d => d.id === openDoc)
  const nextUnreviewed = openedDoc ? (docs.find(d => !d.reviewed && d.id !== openedDoc.id) ?? null) : null
  /** Abre a gaveta "Editar ficha"; `section` leva a rolagem até o bloco pedido. */
  const edit = (section?: string) => setEditing({section})
  /** Abre uma aba pelo id: painel, andamento, teses, analises, prazos, fundamentos ou relacoes. */
  const go = (id: string) => setTab(id)
  /** Anexa vários arquivos, um por vez: a falha de um arquivo não para os outros. Depois extrai as teses das peças de polo. */
  async function attach(files: File[]) {
    setAttaching(true)
    setFailures([])
    const added: Row[] = []
    const problems: string[] = []
    for (const file of files) {
      const data = new FormData()
      data.append('file', file)
      try {
        added.push(await api('/processes/' + encodeURIComponent(item.id) + '/documents', data))
      } catch (e) {
        problems.push(`${file.name}: ${(e as Error).message}`)
      }
    }
    setAttaching(false)
    setFailures(problems)
    if (added.length) {
      setFresh(added[added.length - 1].added)
      refresh()
    }
    for (const detail of added) await afterAttach(item.id, detail)
  }
  async function drop(doc: CaseDocument) {
    if (!confirm(`Remover a peça "${doc.title}" dos autos? As relações no grafo são recalculadas.`)) return
    const result = await run('/processes/' + encodeURIComponent(item.id) + '/documents/' + encodeURIComponent(doc.id), {},
      'Remoção da peça', 'DELETE')
    if (result) setOpenDoc(null)
  }

  const openTasks = tasks.filter(task => task.status === 'aberta')
  const theses = item.situation?.theses
  const thesesTotal = theses ? theses.favor + theses.contra + theses.sem_resposta + theses.em_disputa : 0
  const unreviewed = docs.filter(d => !d.reviewed).length
  // Contadores das abas (spec 5.4): teses sem resposta ou o total; fundamentos com problema ou o total.
  const tabs: [string, string, number?][] = [['painel', 'Painel'], ['andamento', 'Andamento', docs.length],
    ['teses', 'Teses', theses ? theses.sem_resposta || thesesTotal : undefined], ['analises', 'Análises'],
    ['prazos', 'Prazos', openTasks.length], ['fundamentos', 'Fundamentos', issues || norms.length + precedents.length],
    ['relacoes', 'Relações']]
  /** Coluna Autos: fica ao lado das abas em `xl` e, abaixo disso, vira um bloco recolhível acima das abas. */
  const autos = <>
    {failures.length > 0 && <Notice tone="danger" role="alert" onClose={() => setFailures([])}>
      {failures.length === 1 ? 'Uma peça não foi anexada:' : `${failures.length} peças não foram anexadas:`}
      <ul className="mt-1 list-disc pl-5">{failures.map((text, i) => <li key={i}>{text}</li>)}</ul>
    </Notice>}
    <CaseFiles documents={docs} busy={busy || attaching} fresh={fresh} attach={attach} openPiece={id => setOpenDoc(id)}/>
  </>

  let panel: ReactNode
  if (tab === 'painel') panel = <OverviewPanel item={item} tasks={tasks} pieces={pieces} docLink={docLink} revision={revision}
    busy={busy} run={run} roles={roles} go={go} analyze={analyze} edit={edit} attach={attach} openPiece={id => setOpenDoc(id)}
    openContract={openContract}/>
  else if (tab === 'andamento') panel = <AndamentoPanel item={item} tasks={tasks} pieces={pieces} docLink={docLink}
    openPiece={id => setOpenDoc(id)}/>
  else if (tab === 'teses') panel = <ArgumentsPanel key={extractedAt} item={item} pieces={pieces} docLink={docLink}
    revision={revision} busy={busy} run={run}/>
  else if (tab === 'analises') panel = <AnalysisPanel item={item} revision={revision} docLink={docLink} view={analysisView}
    setView={setAnalysisView} request={request} check={check} runCheck={runCheck}/>
  else if (tab === 'prazos') panel = <TasksPanel item={item} tasks={tasks} run={run} busy={busy} pieces={pieces} docLink={docLink}/>
  else if (tab === 'fundamentos') panel = <LawPanel item={item} pieces={pieces} docLink={docLink}/>
  else panel = <RelationsPanel item={item} revision={revision} docLink={docLink} openContract={openContract} select={select}/>

  return <article aria-labelledby="process-title" className="min-w-0 space-y-5">
    {fromPiece && <Notice tone="brand" role="status" onClose={dismissFromPiece}
      action={<Button size="sm" onClick={() => edit()}>Completar ficha</Button>}>
      Sala criada a partir da peça. Complete a ficha para ver prazos, teses e análises no lugar certo.
    </Notice>}
    <section className="overflow-hidden rounded-2xl bg-paper shadow-card ring-1 ring-line">
      <div className="space-y-6 p-6 md:p-7">
        <RoomHeader item={item} revision={revision} busy={busy} run={run} remove={() => remove(item.id)} docLink={docLink}
          pieces={pieces} edit={edit}/>
      </div>
      <SituationStrip item={item} run={run} busy={busy} go={go} edit={edit}/>
    </section>

    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div className="min-w-0 space-y-4">
        {!wide && <Disclosure summary={<span>Autos · {docs.length} {docs.length === 1 ? 'peça' : 'peças'}</span>}
          open={unreviewed > 0}>{autos}</Disclosure>}
        <section className="min-w-0 overflow-hidden rounded-2xl bg-paper shadow-card ring-1 ring-line">
          <Tabs tabs={tabs} value={tab} onChange={setTab} label="Seções do processo"/>
          <div role="tabpanel" id={'panel-' + tab} aria-labelledby={'tab-' + tab} className="min-w-0 p-6 md:p-7">
            <motion.div key={tab} initial={{opacity: 0, y: 6}} animate={{opacity: 1, y: 0}} transition={{duration: 0.2, ease: [0.2, 0.7, 0.2, 1]}}>
              {panel}
            </motion.div>
          </div>
        </section>
      </div>
      {wide && <aside className="min-w-0 space-y-3 xl:sticky xl:top-24">{autos}</aside>}
    </div>
    {editing && <EditProfile item={item} roles={roles} revision={revision} today={item.today || ''} section={editing.section}
      refresh={refresh} close={() => setEditing(null)}/>}
    {openedDoc && <PieceDrawer doc={openedDoc} next={nextUnreviewed} processId={item.id} today={item.today || ''} busy={busy} run={run}
      docLink={docLink} progress={progress} extract={extract} summarize={summarize} drop={drop} openPiece={id => setOpenDoc(id)}
      close={() => setOpenDoc(null)}/>}
  </article>
}
