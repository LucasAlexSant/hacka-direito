import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { Check, RefreshCw, Trash2 } from 'lucide-react'
import { api, currentProfile, download, LOAD_FAILED, login, useData } from './lib/api'
import { MAIN, pages, steps } from './lib/catalog'
import { cn, day, removable, type Row } from './lib/utils'
import type { DocLink } from './lib/types'
import { Badge, Button, Disclosure, Drawer, Field, fieldClass, Hint, linkClass, Notice, Timeline } from './components/ui'
import { GuideBar, Sidebar, Topbar } from './components/Shell'
import { CommandPalette } from './components/CommandPalette'
import { Contracts, Overview } from './pages/Overview'
import { Review } from './pages/Review'
import { Processes, type RoomTab } from './pages/processes'
import { Agenda } from './pages/Agenda'
import { NoteAction } from './pages/processes/notes'
import { Knowledge } from './pages/Documents'
// Páginas pesadas ou pouco usadas saem do pacote inicial (o grafo carrega @xyflow/react, uma biblioteca grande).
const GraphPage = lazy(() => import('./pages/Graph').then(m => ({default: m.GraphPage})))
const ContextPanel = lazy(() => import('./pages/Context').then(m => ({default: m.ContextPanel})))
const Audit = lazy(() => import('./pages/Operations').then(m => ({default: m.Audit})))
const Evaluation = lazy(() => import('./pages/Operations').then(m => ({default: m.Evaluation})))
const Settings = lazy(() => import('./pages/Operations').then(m => ({default: m.Settings})))
const Decisions = lazy(() => import('./pages/Governance').then(m => ({default: m.Decisions})))
const Impact = lazy(() => import('./pages/Governance').then(m => ({default: m.Impact})))
const Policies = lazy(() => import('./pages/Governance').then(m => ({default: m.Policies})))

const empty: Row = {}
const SOURCE_ACT = 'https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm'
const EXCEPTION_REASON = 'Fornecedor estratégico para a Nexora. Autorizo até 12% exclusivamente para este contrato. A proposta de 20% não foi aceita.'

export function App() {
  const initial = location.hash.slice(1)
  const [page, setPage] = useState<string>(pages.some(p => p[0] === initial) ? initial : 'overview')
  const [actor, setActor] = useState(currentProfile)
  const [loadError, setLoadError] = useState('')
  const [menuOpen, setMenuOpen] = useState(false)
  const [palette, setPalette] = useState(false)
  const [contract, setContract] = useState(MAIN)
  const [processId, setProcessId] = useState('')
  /** Aba com que a sala abre. Só `openProcess` a escolhe; o menu e a troca de sala voltam ao Painel. */
  const [processTab, setProcessTab] = useState<RoomTab>('painel')
  const [revision, setRevision] = useState(0)
  const [step, setStep] = useState(-1)
  const [document, setDocument] = useState('')
  const [documentSection, setDocumentSection] = useState('')
  const evidenceTarget = useRef<HTMLDivElement>(null)
  const [ingestion, setIngestion] = useState<Row>()
  const [showException, setShowException] = useState(false)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const demo = useData<Row>('/demo/state', empty, revision)
  const featured = useData<Row>(page === 'overview' ? '/contracts/' + MAIN : '', empty, revision)
  const sources = useData<Row[]>('/sources', [], revision)
  const details = useData<Row>(document ? '/documents/' + encodeURIComponent(document) : '', empty, revision)

  useEffect(() => {
    if (documentSection && details.id === document) {
      evidenceTarget.current?.scrollIntoView({block: 'center'})
      evidenceTarget.current?.focus({preventScroll: true})
    }
  }, [document, documentSection, details])

  useEffect(() => {
    const change = () => {
      const id = location.hash.slice(1)
      setPage(pages.some(p => p[0] === id) ? id : 'overview')
    }
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  useEffect(() => {
    const shortcut = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPalette(open => !open)
      }
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [])
  useEffect(() => { window.scrollTo(0, 0) }, [page])
  useEffect(() => {
    const failed = (event: Event) => setLoadError((event as CustomEvent<{message: string}>).detail.message)
    window.addEventListener(LOAD_FAILED, failed)
    return () => window.removeEventListener(LOAD_FAILED, failed)
  }, [])
  useEffect(() => { setLoadError('') }, [revision])

  function nav(id: string, tab: RoomTab = 'painel') {
    setMenuOpen(false)
    if (id !== page) {
      setMessage('')
      setError('')
    }
    location.hash = id
    setPage(id)
    if (id === 'processes') setProcessTab(tab)
  }
  function guide(n: number) {
    setStep(n)
    if (steps[n]) {
      setContract(MAIN)
      nav(steps[n][0])
    }
  }
  function openReview(id: string) {setContract(id); nav('review')}
  function openProcess(id: string, tab: RoomTab = 'painel') {setProcessId(id); nav('processes', tab)}
  /** Troca de sala pela lista ou pelas relações: a aba volta ao Painel. */
  function selectRoom(id: string) {setProcessId(id); setProcessTab('painel')}
  async function removeDocument(id: string, processBacked: boolean) {
    const warning = processBacked
      ? 'Esta peça pertence a um processo judicial. Remover a peça também remove o processo e suas relações no grafo. Continuar?'
      : 'Remover este documento do acervo? As relações que ele criou no grafo também serão apagadas. Esta ação não pode ser desfeita.'
    if (!confirm(warning)) return
    const result = await run('/documents/' + encodeURIComponent(id), {}, 'Remoção do documento', 'DELETE')
    if (result) setDocument('')
  }
  async function removeProcess(id: string) {
    if (!confirm('Remover a sala, as peças anexadas e as relações no grafo? Esta ação não pode ser desfeita.')) return
    await run('/processes/' + encodeURIComponent(id), {}, 'Remoção da sala', 'DELETE')
  }
  async function run(path: string, payload: object | FormData, label: string, method?: 'DELETE' | 'PATCH' | 'PUT') {
    setBusy(label); setError(''); setMessage('')
    try {
      const result = await api(path, payload, method)
      setRevision(n => n + 1)
      setMessage('Operação concluída.')
      return result
    } catch (e) {
      setError((e as Error).message)
      return undefined
    } finally {setBusy('')}
  }
  /** Recarrega os dados da tela sem a mensagem global de sucesso (usado pelo assistente de salas). */
  const refresh = () => setRevision(n => n + 1)
  /** Troca o perfil simulado: o servidor passa a reconhecer o novo ator pelo token, e os dados são recarregados. */
  async function switchActor(name: string) {
    setActor(name)
    try {
      await login(name)
      setRevision(n => n + 1)
    } catch (e) {
      setError((e as Error).message)
    }
  }
  async function saveFile(path: string, filename: string, label: string) {
    setBusy(label); setError(''); setMessage('')
    try {
      await download(path, filename)
    } catch (e) {
      setError((e as Error).message)
    } finally {setBusy('')}
  }
  function openDocument(id: string, section = '') {
    setDocumentSection(section)
    setDocument(id)
  }
  const docLink: DocLink = (id, label, section) => <button type="button"
    className={linkClass} onClick={() => openDocument(id, section)}>{label || id}</button>
  const roles = demo.roles || {}
  const action = (path: string, label: string) => run(path, {}, label)
  const navCurrent = page === 'review' ? 'contracts' : page
  const guided = step >= 0

  async function resetDemo() {
    if (!confirm('Restaurar o cenário inicial e apagar as alterações da demonstração?')) return
    // A restauração exige o perfil com permissão demo:reset (Ricardo Almeida); a sessão volta a Mariana depois.
    await switchActor('ricardo')
    const result = await run('/demo/reset', {confirm: true}, 'Restauração do cenário')
    await switchActor('mariana')
    if (result) {setContract(MAIN); setStep(-1); nav('overview')}
  }

  return <div className="min-h-dvh lg:pl-64">
    <Sidebar page={page} navCurrent={navCurrent} open={menuOpen} setOpen={setMenuOpen} nav={nav}
      roles={roles} actor={actor} setActor={switchActor}/>
    <div className="flex min-h-dvh min-w-0 flex-col">
      <Topbar onSearch={() => setPalette(true)} guided={guided} toggleGuide={() => guide(guided ? -1 : 0)}/>
      <main className={cn('mx-auto flex w-full min-w-0 max-w-[1320px] flex-1 flex-col gap-6 px-4 py-8 md:px-8 md:py-10', guided && 'pb-56 lg:pb-44')}>
        {error && <Notice tone="danger" role="alert" onClose={() => setError('')}>{error}</Notice>}
        <Suspense fallback={<p role="status" className="text-sm text-mute">Carregando a página…</p>}>
        {loadError && <Notice tone="danger" role="alert" action={<Button size="sm" onClick={() => setRevision(n => n + 1)}>Tentar novamente</Button>}>
          Não foi possível carregar os dados: {loadError}</Notice>}
        {busy && <Notice tone="brand" role="status" icon={<RefreshCw size={15} className="animate-spin"/>}>{busy} em andamento…</Notice>}
        {message && !busy && <Notice tone="ok" role="status" icon={<Check size={16}/>} onClose={() => setMessage('')}>{message}</Notice>}

        <motion.div key={page} initial={{opacity: 0, y: 8}} animate={{opacity: 1, y: 0}}
          transition={{duration: 0.24, ease: [0.2, 0.7, 0.2, 1]}} className="flex min-w-0 flex-1 flex-col">
          {page === 'overview' && <Overview contract={featured} revision={revision} open={() => openReview(MAIN)}
            openProcess={openProcess} nav={nav}/>}
          {page === 'contracts' && <Contracts revision={revision} open={openReview}/>}
          {page === 'review' && <Review key={contract} id={contract} revision={revision} actor={actor} busy={!!busy} action={action}
            run={run} saveFile={saveFile} docLink={docLink} showException={() => setShowException(true)}
            approve={field => run('/approvals', {contract, field}, 'Registro da aprovação')}
            roles={roles} setActor={switchActor} nav={nav} openProcess={openProcess}/>}
          {page === 'processes' && <Processes revision={revision} busy={!!busy} run={run} docLink={docLink} remove={removeProcess}
            selected={processId} select={selectRoom} startTab={processTab} openContract={openReview} roles={roles} refresh={refresh} today={demo.date || ''}/>}
          {page === 'agenda' && <Agenda revision={revision} roles={roles} open={openProcess}/>}
          {page === 'knowledge' && <Knowledge revision={revision} sources={sources} docLink={docLink} openProcess={openProcess} busy={!!busy} remove={removeDocument}
            upload={async f => {
              const data = new FormData()
              data.append('file', f)
              const result = await run('/documents/upload', data, 'Processamento e ingestão')
              if (result) {
                setIngestion({id: result.id, ...result.ingestion})
                openDocument(result.id)
              }
            }}/>}
          {page === 'graph' && <GraphPage revision={revision} id={contract} docLink={docLink}/>}
          {page === 'policies' && <Policies revision={revision} docLink={docLink}/>}
          {page === 'decisions' && <Decisions revision={revision} docLink={docLink} roles={roles} open={openReview}/>}
          {page === 'impact' && <Impact revision={revision} busy={!!busy} actor={actor} setActor={switchActor} action={action} docLink={docLink} open={openReview}/>}
          {page === 'context' && <ContextPanel questions={[demo.discovery_question, ...(demo.questions || [])].filter(Boolean)}
            key={revision} guided={step === 1} docLink={docLink} id={contract} nav={nav}/>}
          {page === 'audit' && <Audit revision={revision} busy={!!busy} saveFile={saveFile}/>}
          {page === 'evaluation' && <Evaluation revision={revision} busy={!!busy} run={run}/>}
          {page === 'settings' && <Settings demo={demo} busy={!!busy} reset={resetDemo}/>}
        </motion.div>
        </Suspense>
      </main>
    </div>

    {guided && <GuideBar step={step} guide={guide}/>}

    <AnimatePresence>
    <CommandPalette open={palette} close={() => setPalette(false)} go={nav} openDocument={openDocument}
      startGuide={() => guide(0)}/>
    {document && <Drawer key="document" title={details.title || 'Documento original'} close={() => setDocument('')}>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center gap-2"><span className="font-mono text-sm text-mute">{document}</span><Badge>{details.status}</Badge></div>
        {details.id && <p className="text-sm text-mute">{[sources.find(s => s.id === details.source)?.name, details.author, day(details.date)].filter(Boolean).join(' · ')}</p>}
        {ingestion?.id === document && <Notice tone="ok" title="Ingestão concluída" icon={<Check size={16}/>}>
          {ingestion.format} · {ingestion.bytes} bytes · {ingestion.sections} seções indexadas · {ingestion.linked_entities} vínculos extraídos. Evento de auditoria registrado.</Notice>}
        {details.ementa && <p className="leading-relaxed text-ink-2">{details.ementa}</p>}
        {(details.official || document === 'DOC-011') && <a className={linkClass} target="_blank" rel="noreferrer"
          href={details.official || SOURCE_ACT}>Consultar texto oficial</a>}
        {documentSection && details.sections?.[documentSection] && <div ref={evidenceTarget} tabIndex={-1}
          className="scroll-mt-6 space-y-2 rounded-xl border border-brand/25 bg-brand-soft p-4 ring-4 ring-brand/10 outline-none">
          <p className="text-[11px] font-semibold tracking-[.16em] text-brand uppercase">Trecho citado · {documentSection}</p>
          <p className="text-sm leading-relaxed text-ink">{details.sections[documentSection]}</p>
        </div>}
        <div className="space-y-2">
          <h3 className="text-[11px] font-semibold tracking-[.16em] text-mute uppercase">Conteúdo original</h3>
          <pre className="max-h-[420px] overflow-auto rounded-xl border border-line bg-sunk p-4 font-mono text-[13px] leading-relaxed whitespace-pre-wrap text-ink-2 [overflow-wrap:anywhere]">
            {details.content || 'Carregando documento…'}</pre>
        </div>
        {details.id && <Disclosure key={document} summary="Seções e histórico do documento" className="shadow-none">
          <div className="space-y-4">
            {details.start && <p className="text-sm text-ink-2">Vigência · {day(details.start)}{details.end ? ' até ' + day(details.end) : ' em diante'}</p>}
            {details.version && <p className="text-sm text-ink-2">Versão {details.version}</p>}
            {details.metadata?.classification === 'acervo'
              ? <p className="text-sm text-ink-2">{Object.keys(details.sections || {}).length} seções por artigo · {details.metadata.path}</p>
              : Object.entries(details.sections || {}).map(([k, v]) => <div key={k} className="rounded-xl bg-sunk p-4 ring-1 ring-line">
                <p className="text-sm font-semibold text-ink">{k}</p>
                <p className="mt-1.5 text-sm leading-relaxed text-ink-2">{String(v)}</p>
              </div>)}
            {(details.relationships || []).map((e: Row) => <div key={e.id} className="font-mono text-xs break-words text-mute">{e.source} · {e.type} · {e.target}</div>)}
            {!!details.history?.length && <Timeline rows={details.history}/>}
            {details.hash && <p className="font-mono text-[11px] break-all text-faint">SHA-256 {details.hash}</p>}
          </div>
        </Disclosure>}
        {details.id && details.metadata?.process && <div className="flex flex-wrap items-center gap-2 border-t border-line pt-5">
          <NoteAction processId={details.metadata.process} document={document} section={documentSection || null}
            busy={!!busy} run={run} label={documentSection ? `Nota sobre “${documentSection}”` : 'Nota sobre a peça'}/>
        </div>}
        {details.id && removable(details) && <div className="border-t border-line pt-5">
          <Button variant="ghost" className="text-danger hover:bg-danger-soft" onClick={() => removeDocument(document, Boolean(details.metadata?.process))}>
            <Trash2 size={15} aria-hidden="true"/>Remover do acervo</Button>
        </div>}
      </div>
    </Drawer>}

    {showException && <Drawer key="exception" title="Registrar exceção contratual" close={() => setShowException(false)}>
      <form className="space-y-5" onSubmit={async (e: FormEvent<HTMLFormElement>) => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        const result = await run('/exceptions', {contract, limit: Number(data.get('limit')), justification: data.get('reason'),
          end: data.get('end') || null, reusable: data.get('reuse') === 'on'}, 'Registro da exceção')
        if (result) setShowException(false)
      }}>
        <div className="space-y-1 rounded-xl bg-sunk p-4 text-sm ring-1 ring-line">
          <p className="font-mono text-xs text-mute">{contract} · RULE-001</p>
          <p className="font-medium text-ink">Multa contratual</p>
          <p className="text-mute">Aprovador · {roles[actor]?.[0]} · {day(demo.date)}</p>
        </div>
        <Field label="Limite autorizado (%)">
          <input name="limit" type="number" min=".01" max="100" step=".01" required defaultValue="12" className={fieldClass}/>
        </Field>
        <Field label="Justificativa">
          <textarea name="reason" rows={4} required minLength={10} maxLength={1500} defaultValue={EXCEPTION_REASON}
            className={cn(fieldClass, 'h-auto py-2.5 leading-relaxed')}/>
        </Field>
        <Field label="Fim da validade">
          <input name="end" type="date" min={demo.date} className={fieldClass}/>
        </Field>
        <label className="flex items-center gap-2.5 text-sm text-ink-2">
          <input name="reuse" type="checkbox" className="size-4 accent-brand"/>Autorizar reutilização para o fornecedor
        </label>
        <Notice>O escopo padrão é exclusivo deste contrato. A cláusula em vigor será avaliada novamente após o registro.</Notice>
        {error && <Notice tone="danger" role="alert">{error}</Notice>}
        <div className="flex flex-wrap items-center gap-3 pt-1">
          <Button type="submit" variant="primary" disabled={!!busy || actor !== 'ricardo'}>Registrar exceção</Button>
          {actor !== 'ricardo' && <Hint>Selecione o perfil de Ricardo Almeida para registrar a exceção.</Hint>}
        </div>
      </form>
    </Drawer>}
    </AnimatePresence>
  </div>
}
