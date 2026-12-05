import { useMemo, useState, type ReactNode } from 'react'
import { motion } from 'motion/react'
import { ArrowRight, BadgeCheck, CalendarClock, Check, ChevronDown, Copy, FileSearch, FileText, Network, Paperclip,
  RefreshCw, Scale, Search, ShieldCheck, Sparkles, Trash2, TriangleAlert, UploadCloud, type LucideIcon } from 'lucide-react'
import { api, useData, useDataState, waitForJob } from '../lib/api'
import { analysisModes, checkOrder, checkTone, graphRelations, lawState, origins, verdictTone } from '../lib/catalog'
import { cn, day, initials, percent, plural, type Row } from '../lib/utils'
import type { Analysis, DocLink, SourceDoc, Tone } from '../lib/types'
import { AnswerMarkdown, LegalAlert, sourceLink } from '../components/Legal'
import { Badge, Block, Button, buttonStyles, Hint, Notice, PageHeader, SectionTitle, Segmented, Skeleton, Stat, Tabs, fieldClass } from '../components/ui'
import { NetworkView } from './Graph'

const empty: Row = {}
const capabilities: [LucideIcon, string, string][] = [
  [BadgeCheck, 'Número CNJ', 'Dígito verificador, tribunal, segmento e origem.'],
  [TriangleAlert, 'Citações conferidas', 'Leis revogadas, artigos inexistentes e súmulas canceladas.'],
  [Network, 'Vínculo com contratos', 'Fornecedores e contratos do grafo ligados ao processo.'],
  [Sparkles, 'Análise com IA', 'Resumo, pontos críticos, polos e próximos passos.'],
]
const chipClass = (state: string) => cn('inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset',
  state === 'bad' ? 'bg-danger-soft text-danger ring-danger-line' : state === 'warn' ? 'bg-warn-soft text-warn ring-warn-line' : 'bg-sunk text-ink-2 ring-line')
const matchesQuery = (r: Row, q: string) => [r.number, r.title, r.classe, r.court, ...(r.parties || []).map((p: Row) => p.name)]
  .filter(Boolean).join(' ').toLowerCase().includes(q.trim().toLowerCase())
const cap = (text: string) => text[0].toUpperCase() + text.slice(1)

type Run = (path: string, payload: object | FormData, label: string) => Promise<Row | undefined>

export function Processes({revision, busy, run, docLink, selected, select, openContract, remove}: {revision: number; busy: boolean;
  run: Run; docLink: DocLink; selected: string; select: (id: string) => void; openContract: (id: string) => void;
  remove: (id: string) => void}) {
  const {data: rows, ready, current} = useDataState<Row[]>('/processes', [], revision)
  const [query, setQuery] = useState('')
  const id = rows.some(r => r.id === selected) ? selected : rows[0]?.id || ''
  // Só busca o detalhe com a lista da revisão atual: após uma remoção, a lista antiga ainda cita o processo apagado.
  const item = useData<Row>(current && id ? '/processes/' + encodeURIComponent(id) : '', empty, revision)
  const visible = rows.filter(r => !query.trim() || matchesQuery(r, query))

  async function upload(file: File) {
    const data = new FormData()
    data.append('file', file)
    const result = await run('/processes', data, 'Leitura e verificação do processo')
    if (result) select(result.id)
  }
  async function sample() {
    const result = await run('/processes/sample', {}, 'Anexação do processo de exemplo')
    if (result) select(result.id)
  }

  return <div className="space-y-8">
    <PageHeader eyebrow="Acervo e análise" title="Processos judiciais"
      description="Confira o número CNJ, cada citação no acervo e os vínculos com contratos. Gere análises com IA.">
      <Button variant="secondary" disabled={busy} onClick={sample}><FileSearch size={16}/> Carregar exemplo</Button>
      <FilePicker disabled={busy} onFile={upload} label={busy ? 'Processando…' : 'Anexar processo'} variant="primary"/>
    </PageHeader>

    {busy && <div aria-hidden="true" className="h-0.5 overflow-hidden rounded-full bg-brand-soft">
      <motion.div className="h-full w-1/3 rounded-full bg-brand" animate={{x: ['-100%', '320%']}}
        transition={{repeat: Infinity, duration: 1.1, ease: 'easeInOut'}}/>
    </div>}

    {!ready ? <ProcessesSkeleton/>
      : !rows.length ? <Onboarding busy={busy} onFile={upload} sample={sample}/>
      : <div className={cn('grid items-start gap-6', rows.length > 1 && 'xl:grid-cols-[300px_minmax(0,1fr)]')}>
        {rows.length > 1 && <ProcessList rows={visible} total={rows.length} id={id} query={query} setQuery={setQuery} select={select}/>}
        {item.id === id ? <ProcessDetail key={id} item={item} revision={revision} docLink={docLink} select={select} openContract={openContract} remove={remove}/>
          : <DetailSkeleton/>}
      </div>}
  </div>
}

function FilePicker({disabled, onFile, label, variant = 'secondary'}: {disabled: boolean; onFile: (file: File) => void;
  label: string; variant?: 'primary' | 'secondary'}) {
  return <label className={cn(buttonStyles(variant), disabled && 'pointer-events-none opacity-50')}>
    <Paperclip size={16} aria-hidden="true"/>{label}
    <input type="file" accept=".pdf,.txt,.md,.json" disabled={disabled} className="sr-only"
      onChange={e => {const file = e.target.files?.[0]; if (file) onFile(file); e.target.value = ''}}/>
  </label>
}

function Onboarding({busy, onFile, sample}: {busy: boolean; onFile: (file: File) => void; sample: () => void}) {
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
        <p className="text-sm leading-relaxed text-mute">Arraste o arquivo para cá ou escolha no computador. Aceita PDF com texto, TXT, Markdown ou o JSON da API pública do DataJud.</p>
      </div>
      <div className="flex flex-wrap justify-center gap-2">
        <FilePicker disabled={busy} onFile={onFile} label={busy ? 'Processando…' : 'Anexar processo'} variant="primary"/>
        <Button variant="secondary" disabled={busy} onClick={sample}><FileSearch size={16}/> Carregar exemplo</Button>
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

function ProcessList({rows, total, id, query, setQuery, select}: {rows: Row[]; total: number; id: string; query: string;
  setQuery: (q: string) => void; select: (id: string) => void}) {
  const groups: [string, Row[]][] = [['Com número CNJ', rows.filter(r => r.number)], ['Sem número CNJ', rows.filter(r => !r.number)]]
  return <aside className="space-y-3 xl:sticky xl:top-24">
    <div className="flex items-center justify-between px-1">
      <h2 className="text-sm font-semibold text-ink">Processos anexados</h2>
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
            <span className="mt-2 line-clamp-2 block text-sm text-ink-2">{(r.parties || []).map((p: Row) => p.name).join(' × ')}</span>
          </button>
        </li>
      })}
    </ul>
    </div>)}
    {!rows.length && <Hint className="px-1">Nenhum processo encontrado.</Hint>}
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

function PartyColumn({label, parties}: {label: string; parties: Row[]}) {
  return <div className="min-w-0 rounded-xl bg-sunk/60 p-4 ring-1 ring-line">
    <p className="text-[11px] font-semibold tracking-[.16em] text-mute uppercase">{label}</p>
    {parties.length ? <ul className="mt-3 space-y-3">{parties.map(p => <li key={p.name} className="flex min-w-0 items-center gap-3">
      <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-full bg-brand-soft text-xs font-semibold text-brand">{initials(p.name)}</span>
      <div className="min-w-0">
        <p className="truncate font-semibold text-ink">{p.name}</p>
        <p className="truncate text-xs text-mute">{[p.role, p.cnpj && 'CNPJ ' + p.cnpj,
          p.entity && (p.entity_type === 'Supplier' ? 'fornecedor no grafo' : 'organização no grafo')].filter(Boolean).join(' · ')}</p>
      </div>
    </li>)}</ul> : <p className="mt-3 text-sm text-mute">Não identificado</p>}
  </div>
}

function ProcessDetail({item, revision, docLink, select, openContract, remove}: {item: Row; revision: number; docLink: DocLink;
  select: (id: string) => void; openContract: (id: string) => void; remove: (id: string) => void}) {
  const [tab, setTab] = useState('overview')
  const [analysisView, setAnalysisView] = useState<'ai' | 'consistency'>('ai')
  const [allAlerts, setAllAlerts] = useState(false)
  const [lawFilter, setLawFilter] = useState<'todas' | 'problemas'>('todas')
  const [mode, setMode] = useState('')
  const [analyses, setAnalyses] = useState<Record<string, Analysis>>({})
  const [check, setCheck] = useState<Analysis>(item.consistency ? {result: item.consistency} : {})
  const doc = item.document
  const cnj = item.cnj
  const parties: Row[] = item.parties || []
  const alerts: Row[] = item.alerts || []
  const critical = alerts.filter(a => a.level === 'alta').length
  const norms: Row[] = item.norms || []
  const precedents: Row[] = item.precedents || []
  const deadlines: Row[] = item.deadlines || []
  const requests: string[] = item.requests || []
  const contracts: Row[] = item.contract_links || []
  const problem = (n: Row) => n.revogada || n.articles.some((a: Row) => a.state !== 'localizado')
  const issues = norms.filter(problem).length + precedents.filter(p => p.status === 'cancelada').length
  const events = useMemo(() => {
    const merged = new Map<string, {text: string; dates: string[]}>()
    for (const t of item.timeline || []) {
      const entry = merged.get(t.text)
      if (entry) entry.dates.push(t.date); else merged.set(t.text, {text: t.text, dates: [t.date]})
    }
    return [...merged.values()]
  }, [item.timeline])
  const side = (active: boolean) => parties.filter(p => (p.side === 'Polo ativo') === active)

  async function analyze(value: string) {
    setTab('analysis'); setAnalysisView('ai'); setMode(value)
    if (analyses[value]?.result || analyses[value]?.loading) return
    await generate(value)
  }
  async function generate(value: string) {
    setMode(value)
    setAnalyses(a => ({...a, [value]: {loading: true}}))
    try {
      const result = await api('/processes/' + encodeURIComponent(item.id) + '/analyze', {mode: value})
      setAnalyses(a => ({...a, [value]: {result}}))
    } catch (e) { setAnalyses(a => ({...a, [value]: {error: (e as Error).message}})) }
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

  const kpis: {label: string; value: number; note: string; tone: 'red' | 'amber' | 'green' | 'muted'; tab: string}[] = [
    {label: 'Alertas', value: alerts.length, tone: critical ? 'red' : alerts.length ? 'amber' : 'green', tab: 'overview',
      note: critical ? `${critical} ${critical === 1 ? 'crítico' : 'críticos'}` : alerts.length ? 'sem crítico' : 'nenhum'},
    {label: 'Leis e precedentes', value: norms.length + precedents.length, tone: issues ? 'amber' : 'green', tab: 'law',
      note: issues ? `${issues} com problema` : 'todas conferidas'},
    {label: 'Prazos', value: deadlines.length, tone: 'muted', tab: 'overview', note: 'mencionados na peça'},
    {label: 'Contratos', value: contracts.length, tone: 'muted', tab: 'relations', note: contracts.length ? 'ligados no grafo' : 'nenhum ligado'},
  ]
  const tabs: [string, string, number?][] = [['overview', 'Resumo'], ['analysis', 'Análise'],
    ['law', 'Leis e precedentes', norms.length + precedents.length],
    ['timeline', 'Cronologia', events.length], ['relations', 'Relações', contracts.length]]

  let panel: ReactNode
  if (tab === 'overview') panel = <div className="space-y-8">
    {!item.corpus && <Notice tone="warn" icon={<TriangleAlert size={16}/>}>
      Acervo normativo não importado: as citações foram extraídas, mas não conferidas. Rode <code className="font-mono text-[0.9em]">scripts/importar-leis</code> para verificá-las.</Notice>}
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-brand-soft/60 p-4 ring-1 ring-brand/10">
      <p className="flex items-center gap-2.5 text-sm font-semibold text-brand"><Sparkles size={17} aria-hidden="true"/>Análise com IA</p>
      <div className="flex flex-wrap items-center gap-2">
        {analysisModes.slice(0, 2).map(([value, label]) => <Button key={value} size="sm" onClick={() => analyze(value)}>{label}</Button>)}
        <Button size="sm" variant="link" onClick={() => { setTab('analysis'); setAnalysisView('ai') }}>Todas as análises <ArrowRight size={14} aria-hidden="true"/></Button>
      </div>
    </div>
    <div className="space-y-3">
      <SectionTitle icon={<TriangleAlert size={16}/>} count={alerts.length}>Exige atenção</SectionTitle>
      {alerts.length ? <div className="space-y-3">
        {(allAlerts ? alerts : alerts.slice(0, 3)).map((a, i) => <LegalAlert key={i} alert={a} docLink={docLink} document={doc} openContract={openContract}/>)}
        {alerts.length > 3 && <Button variant="link" onClick={() => setAllAlerts(!allAlerts)}>
          {allAlerts ? 'Mostrar menos' : `Mostrar mais ${plural(alerts.length - 3, 'alerta', 'alertas')}`}</Button>}
      </div> : <Notice tone="ok" icon={<Check size={16}/>}>Nenhum alerta: as citações conferidas estão vigentes.</Notice>}
    </div>
    <div className="grid gap-8 lg:grid-cols-2">
      <div className="space-y-3">
        <SectionTitle count={requests.length}>Pedidos</SectionTitle>
        {requests.length ? <ol className="space-y-2.5">{requests.map((r, i) => <li key={i}
          className="flex gap-3 rounded-xl bg-sunk/70 px-4 py-3 text-sm leading-relaxed text-ink-2 ring-1 ring-line">
          <span className="mt-px grid size-5 shrink-0 place-items-center rounded-md bg-paper font-mono text-[11px] font-semibold text-brand ring-1 ring-line">{i + 1}</span>{r}
        </li>)}</ol> : <Hint>Nenhum pedido enumerado na peça.</Hint>}
      </div>
      <div className="space-y-3">
        <SectionTitle hint={deadlines.length ? 'Confirme a contagem no sistema do tribunal.' : undefined}>Prazos mencionados</SectionTitle>
        {deadlines.length ? <ul className="space-y-2.5">{deadlines.map((d, i) => <li key={i}
          className="flex gap-3 rounded-xl border border-warn-line bg-warn-soft/60 px-4 py-3">
          <CalendarClock size={17} aria-hidden="true" className="mt-0.5 shrink-0 text-warn"/>
          <div className="min-w-0"><p className="font-semibold text-ink">{d.amount} {d.unit}</p><p className="text-sm leading-relaxed text-ink-2">{d.text}</p></div>
        </li>)}</ul> : <Hint>Nenhum prazo mencionado.</Hint>}
      </div>
    </div>
  </div>
  else if (tab === 'analysis') panel = <div className="space-y-6">
    <Segmented label="Tipo de análise" value={analysisView} onChange={v => setAnalysisView(v as 'ai' | 'consistency')}
      options={[['ai', 'Com IA'], ['consistency', 'Consistência', check.result?.argumentos?.length]]}/>
    {analysisView === 'ai' ? <ProcessAnalysis parties={parties} mode={mode} analyses={analyses} analyze={analyze} regenerate={generate}
      label={item.number || item.title} docLink={docLink}/> : <ConsistencyPanel check={check} run={runCheck} docLink={docLink}/>}
  </div>
  else if (tab === 'law') panel = <div className="space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <Segmented label="Filtrar citações" value={lawFilter} onChange={v => setLawFilter(v as 'todas' | 'problemas')}
        options={[['todas', 'Todas', norms.length + precedents.length], ['problemas', 'Com problema', issues]]}/>
      <p className="text-xs text-mute">Conferidas no acervo normativo</p>
    </div>
    <ul className="space-y-3">
      {norms.filter(n => lawFilter === 'todas' || problem(n)).map(n => <li key={n.id}
        className="grid gap-4 rounded-xl border border-line p-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)_auto] md:items-start">
        <div className="min-w-0">
          <div>{docLink(n.id, n.short)}</div>
          <p className="mt-1 text-sm text-mute">{n.label}</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {n.articles.map((a: Row) => <span key={a.label} title={a.text || a.state} className={chipClass(lawState(a.state))}>
            {a.state === 'não localizado' ? a.label : docLink(n.id, a.label, a.label)}
            {a.state !== 'localizado' && <small className="text-[11px] opacity-80">{a.state}</small>}
          </span>)}
          {!n.articles.length && <span className="text-sm text-mute">sem artigo indicado</span>}
        </div>
        <div className="flex flex-col items-start gap-2 md:items-end">
          <Badge tone={n.revogada ? 'red' : 'green'}>{n.revogada ? 'revogada' : 'sem revogação'}</Badge>
          {docLink(doc, 'Na peça: ' + n.sections[0], n.sections[0])}
        </div>
        {n.successor && <p className="text-sm text-ink-2 md:col-span-3">Substituída por {docLink(n.successor.id, n.successor.short + ' · ' + n.successor.article, n.successor.article)}</p>}
      </li>)}
      {precedents.filter(p => lawFilter === 'todas' || p.status === 'cancelada').map(p => <li key={p.id}
        className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-line p-4">
        <div className="min-w-0"><div>{docLink(p.id, p.label)}</div><p className="mt-1 text-sm text-mute">{p.text}</p></div>
        <Badge tone={p.status === 'cancelada' ? 'red' : 'muted'}>{p.status}</Badge>
      </li>)}
    </ul>
    {item.unresolved?.length > 0 && <Notice tone="warn">Citações sem correspondência no acervo: {item.unresolved.map((u: Row) => u.text).join(', ')}.</Notice>}
    {!norms.length && !precedents.length && <Hint>Nenhuma lei ou precedente conferido nesta peça.</Hint>}
  </div>
  else if (tab === 'timeline') panel = events.length
    ? <ol className="relative ml-2 space-y-6 border-l border-line pl-7">
      {events.map((t, i) => <motion.li key={i} initial={{opacity: 0, x: -4}} animate={{opacity: 1, x: 0}}
        transition={{delay: Math.min(i, 12) * 0.04}} className="relative">
        <span aria-hidden="true" className="absolute -left-[34px] top-1.5 size-2.5 rounded-full bg-brand ring-4 ring-paper"/>
        <p className="text-xs font-semibold tracking-wide text-mute tabular-nums">{t.dates.map(day).join(' · ')}</p>
        <p className="mt-1 text-[15px] leading-relaxed text-ink">{t.text}</p>
      </motion.li>)}
    </ol>
    : <Hint>Nenhuma data identificada na peça.</Hint>
  else if (tab === 'relations') panel = <div className="space-y-8">
    {contracts.length ? <ul className="space-y-3">{contracts.map(c => <li key={c.id}
      className="flex flex-col gap-3 rounded-xl border border-line p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0"><p className="font-mono text-sm font-medium text-ink">{c.id}</p><p className="mt-1 text-sm text-mute">{c.reason}</p></div>
      <div className="flex flex-wrap items-center gap-2">
        {item.contract_status?.[c.id] && <Badge tone={item.contract_status[c.id].status === 'em revisão' ? 'amber' : 'muted'}>{item.contract_status[c.id].status}</Badge>}
        <Button size="sm" onClick={() => openContract(c.id)}>Abrir revisão</Button>
      </div>
    </li>)}</ul> : <Hint>Nenhum contrato ligado a este processo.</Hint>}
    {item.similar?.length > 0 && <div className="space-y-3">
      <SectionTitle>Processos semelhantes</SectionTitle>
      <ul className="grid gap-3 md:grid-cols-2">{item.similar.map((p: Row) => <li key={p.id} className="rounded-xl bg-sunk/70 p-4 ring-1 ring-line">
        <Button variant="link" onClick={() => select(p.id)} className="max-w-full text-left break-words whitespace-normal">{p.number || p.title}</Button>
        <p className="mt-1.5 text-sm text-mute">Em comum: {[...p.shared, ...p.parties].join(' · ')}</p>
      </li>)}</ul>
    </div>}
    <div className="space-y-3">
      <SectionTitle>Grafo do processo</SectionTitle>
      <NetworkView id={item.id} revision={revision} docLink={docLink} compact/>
    </div>
  </div>

  return <article aria-labelledby="process-title" className="min-w-0 space-y-5">
    <section className="overflow-hidden rounded-2xl bg-paper shadow-card ring-1 ring-line">
      <div className="space-y-6 p-6 md:p-7">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              {cnj ? <Badge tone={cnj.valid ? 'green' : 'red'}>{cnj.valid ? 'CNJ válido' : 'Dígito verificador inválido'}</Badge>
                : <Badge tone="amber">Sem número CNJ</Badge>}
              {critical > 0 && <Badge tone="red">{critical} {critical === 1 ? 'alerta crítico' : 'alertas críticos'}</Badge>}
              {item.synthetic && <Badge tone="muted">Exemplo sintético</Badge>}
            </div>
            <h2 id="process-title" className="font-mono text-2xl font-medium tracking-tight break-words text-ink md:text-[1.7rem]">{item.number || item.title}</h2>
            <p className="text-sm text-mute">{[item.piece && cap(item.piece), item.classe, cnj && cnj.court + ' · ' + cnj.origin_label,
              item.value?.text].filter(Boolean).join(' · ')}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {docLink(doc, 'Abrir peça')}
            <Button size="sm" variant="ghost" className="text-danger hover:bg-danger-soft" onClick={() => remove(item.id)}>
              <Trash2 size={15} aria-hidden="true"/>Remover processo</Button>
          </div>
        </div>
        <div className="grid items-stretch gap-3 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
          <PartyColumn label="Polo ativo" parties={side(true)}/>
          <span aria-hidden="true" className="hidden place-self-center font-display text-2xl text-faint md:block">×</span>
          <PartyColumn label="Polo passivo" parties={side(false)}/>
        </div>
      </div>
      <div className="grid grid-cols-2 border-t border-line md:grid-cols-4">
        {kpis.map((k, i) => <div key={k.label} className={cn('border-line', i % 2 === 1 && 'border-l', i > 0 && 'md:border-l', i >= 2 && 'border-t md:border-t-0')}>
          <Stat label={k.label} value={k.value} note={k.note} tone={k.tone} onClick={() => setTab(k.tab)}/>
        </div>)}
      </div>
    </section>

    <section className="overflow-hidden rounded-2xl bg-paper shadow-card ring-1 ring-line">
      <Tabs tabs={tabs} value={tab} onChange={setTab} label="Seções do processo"/>
      <div role="tabpanel" id={'panel-' + tab} aria-labelledby={'tab-' + tab} className="min-w-0 p-6 md:p-7">
        <motion.div key={tab} initial={{opacity: 0, y: 6}} animate={{opacity: 1, y: 0}} transition={{duration: 0.2, ease: [0.2, 0.7, 0.2, 1]}}>
          {panel}
        </motion.div>
      </div>
    </section>
  </article>
}

function ProcessAnalysis({parties, mode, analyses, analyze, regenerate, label, docLink}: {parties: Row[]; mode: string;
  analyses: Record<string, Analysis>; analyze: (mode: string) => void; regenerate: (mode: string) => void; label: string; docLink: DocLink}) {
  const [copied, setCopied] = useState(false)
  const [path, setPath] = useState('')
  const current = analyses[mode]
  const result = current?.result
  const names = (active: boolean) => parties.filter(p => (p.side === 'Polo ativo') === active).map(p => p.name).join(', ')
  const detail = (value: string, text: string) => value === 'acusacao' && names(true) ? `${names(true)} (polo ativo). ${text}`
    : value === 'defesa' && names(false) ? `${names(false)} (polo passivo). ${text}` : text
  async function copy() {
    await navigator.clipboard.writeText(result!.answer)
    setCopied(true)
    setTimeout(() => setCopied(false), 1600)
  }
  const legal: Row[] = result?.legal || []
  const cited = new Set((result?.documents || []).map((d: Row) => d.id))
  const modeTitle = analysisModes.find(m => m[0] === mode)?.[1]

  return <div className="grid items-start gap-6 lg:grid-cols-[250px_minmax(0,1fr)]">
    <nav aria-label="Tipo de análise" className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1 lg:mx-0 lg:flex-col lg:overflow-visible lg:p-0">
      {analysisModes.map(([value, title, text, Icon]) => {
        const state = analyses[value]
        const selected = mode === value
        return <button key={value} type="button" aria-pressed={selected} onClick={() => analyze(value)}
          className={cn('flex shrink-0 items-start gap-3 rounded-xl px-3 py-2.5 text-left transition-colors lg:w-full',
            selected ? 'bg-brand-soft text-brand' : 'text-ink-2 hover:bg-sunk')}>
          <Icon size={17} aria-hidden="true" className="mt-0.5 shrink-0"/>
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-medium whitespace-nowrap lg:whitespace-normal">{title}</span>
            <span className={cn('mt-0.5 hidden text-xs leading-snug lg:block', selected ? 'text-brand/75' : 'text-mute')}>{detail(value, text)}</span>
          </span>
          {state?.loading ? <RefreshCw size={14} aria-label="Gerando" className="mt-1 shrink-0 animate-spin text-mute"/>
            : state?.result ? <Check size={14} aria-label="Gerada" className="mt-1 shrink-0 text-ok"/> : null}
        </button>
      })}
    </nav>

    <div className="min-w-0">
      {!mode && <div className="flex flex-col items-start gap-3 rounded-2xl bg-sunk/70 p-6 ring-1 ring-line md:p-7">
        <span className="grid size-10 place-items-center rounded-xl bg-paper text-brand ring-1 ring-line"><Sparkles size={18} aria-hidden="true"/></span>
        <p className="font-display text-xl font-medium text-ink">Escolha uma análise</p>
        <p className="max-w-prose text-sm leading-relaxed text-mute">A IA lê a peça e só as leis do grafo ligadas a este processo: as citadas e conferidas, as substitutas de normas revogadas e as bases das regras dos contratos ligados.</p>
      </div>}

      {current?.loading && <div role="status" className="space-y-4 rounded-2xl bg-paper p-6 ring-1 ring-line">
        <p className="flex items-center gap-2 text-sm text-mute"><RefreshCw size={14} className="animate-spin" aria-hidden="true"/>Gerando “{modeTitle}” com a peça e as leis do grafo…</p>
        <Skeleton className="h-3.5 w-11/12"/><Skeleton className="h-3.5 w-10/12"/><Skeleton className="h-3.5 w-7/12"/>
      </div>}

      {current?.error && <Notice tone="danger" role="alert" action={<Button size="sm" onClick={() => regenerate(mode)}>Tentar de novo</Button>}>
        {current.error}</Notice>}

      {result && <article aria-label={result.title} className="overflow-hidden rounded-2xl bg-paper shadow-card ring-1 ring-line">
        <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-6 py-5">
          <div className="min-w-0">
            <h3 className="font-display text-2xl font-medium tracking-tight text-ink">{result.title}</h3>
            <p className="mt-1 text-xs text-mute">{result.provider} · {plural(legal.length, 'lei consultada', 'leis consultadas')} no grafo</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={copy}>{copied ? <><Check size={15}/> Copiado</> : <><Copy size={15}/> Copiar texto</>}</Button>
            <Button size="sm" onClick={() => regenerate(mode)}><RefreshCw size={15}/> Gerar de novo</Button>
          </div>
        </header>
        <div className="space-y-7 p-6">
          {result.unverified?.length > 0 && <Notice tone="warn" icon={<TriangleAlert size={16}/>} title="Menções sem fonte conferida no grafo">
            A resposta cita {result.unverified.join('; ')}, que não estão entre as leis enviadas à IA nem entre as citações da peça. Não use sem conferir.
          </Notice>}
          <AnswerMarkdown text={result.answer} documents={result.documents} docLink={docLink}/>
          <Block title="Fontes citadas">
            <ul className="grid gap-2 sm:grid-cols-2">{result.documents.map((d: Row) => <li key={d.id}
              className="flex gap-3 rounded-xl bg-sunk/70 p-3 ring-1 ring-line">
              {d.ref ? <Scale size={15} aria-hidden="true" className="mt-0.5 shrink-0 text-mute"/> : <FileText size={15} aria-hidden="true" className="mt-0.5 shrink-0 text-mute"/>}
              <div className="min-w-0 text-sm">
                <div>{sourceLink(d as SourceDoc, docLink)}</div>
                <small className="block text-xs text-mute">{d.id}{d.origin ? ' · ' + origins[d.origin].label : ' · peça anexada'}</small>
              </div>
            </li>)}</ul>
          </Block>
          {legal.length > 0 && <details className="group rounded-xl ring-1 ring-line">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-xl px-4 py-3 text-sm font-semibold text-ink transition-colors hover:bg-sunk [&::-webkit-details-marker]:hidden group-open:rounded-b-none group-open:border-b group-open:border-line">
              Como as leis foram encontradas no grafo · {legal.length}
              <ChevronDown size={16} aria-hidden="true" className="text-mute transition-transform group-open:rotate-180"/>
            </summary>
            <ul className="divide-y divide-line px-4">{legal.map(d => <li key={d.id} className="py-2">
              <button type="button" aria-expanded={path === d.id} onClick={() => setPath(path === d.id ? '' : d.id)}
                className="flex w-full items-center justify-between gap-3 py-1.5 text-left">
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-ink">{d.title}</span>
                  <span className="block truncate text-xs text-mute">{d.id}{cited.has(d.id) ? ' · citada na resposta' : ''}</span>
                </span>
                <Badge tone={origins[d.origin]?.tone}>{origins[d.origin]?.label || d.origin}</Badge>
              </button>
              {path === d.id && <div className="space-y-3 pt-2 pb-3"><LawPath doc={d} label={label}/>{sourceLink(d as SourceDoc, docLink, 'Abrir no acervo')}</div>}
            </li>)}</ul>
          </details>}
        </div>
      </article>}
    </div>
  </div>
}

const pathRelation = (step: Row) => step.reverse && step.type === 'NORM_REVOKES_NORM' ? 'Revogada por'
  : graphRelations[step.type] || step.type.replaceAll('_', ' ').toLowerCase()

function LawPath({doc, label}: {doc: Row; label: string}) {
  return <ol aria-label={'Caminho no grafo até ' + doc.title} className="flex flex-wrap items-center gap-x-2 gap-y-3">
    <li className="rounded-md bg-brand px-2.5 py-1 text-xs font-semibold text-white">{label}</li>
    {(doc.steps || []).map((s: Row, i: number) => <li key={i} className="flex items-center gap-2">
      <ArrowRight size={13} aria-hidden="true" className="text-faint"/>
      <span className="flex flex-col gap-0.5">
        <small className="text-[11px] text-mute">{pathRelation(s)}</small>
        <span className="rounded-md bg-paper px-2 py-0.5 text-sm font-medium text-ink ring-1 ring-line">{s.label}</span>
      </span>
    </li>)}
  </ol>
}

const layerTone = (status: string): Tone => status === 'concluída' ? 'green'
  : status === 'desativada' || status === 'não executada' ? 'muted' : 'amber'

function LayerStatus({n, title, engine, status, detail}: {n: number; title: string; engine: string; status: string; detail: string}) {
  return <div className="flex flex-col gap-2 rounded-xl bg-sunk/70 p-4 ring-1 ring-line">
    <div className="flex items-start justify-between gap-2">
      <p className="text-sm font-semibold text-ink">{n}. {title}</p>
      <Badge tone={layerTone(status)}>{status}</Badge>
    </div>
    <p className="text-xs font-medium text-mute">{engine}</p>
    <p className="text-sm leading-relaxed text-ink-2">{detail}</p>
  </div>
}

const premiseColor: Record<string, string> = {compatível: 'bg-ok', contraditório: 'bg-danger', 'sem evidência': 'bg-warn'}
const checkAccent: Record<string, string> = {falha: 'border-l-danger', atencao: 'border-l-warn', ok: 'border-l-ok', 'não verificável': 'border-l-faint'}

function ConsistencyPanel({check, run, docLink}: {check: Analysis; run: () => void; docLink: DocLink}) {
  const result = check.result
  const args: Row[] = result?.argumentos || []
  const checks: Row[] = result?.camada_3?.verificações || []
  const premises: Row[] = args.flatMap(a => a.premissas)
  const verified = result?.camada_2?.status === 'concluída'
  const tally = (value: string) => premises.filter(p => p.resultado === value).length
  return <div className="space-y-7">
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="max-w-2xl space-y-2">
        <h3 className="flex items-center gap-2 text-base font-semibold text-ink"><ShieldCheck size={17} aria-hidden="true" className="text-brand"/>Consistência dos argumentos</h3>
        <p className="text-sm leading-relaxed text-mute">Cada tese da peça vira premissas. A NeuraLake extrai as teses; o Jev compara cada premissa às fontes
          do estado, quando ativado; o código confere cálculos, datas, CNPJ e citações. Confirme cada premissa na fonte antes de usar.</p>
      </div>
      <Button variant="primary" onClick={run} disabled={check.loading}>
        {check.loading ? <><RefreshCw size={15} className="animate-spin"/> Analisando…</>
          : result ? <><RefreshCw size={15}/> Analisar de novo</> : <><Sparkles size={15}/> Analisar consistência</>}
      </Button>
    </div>

    {check.error && <Notice tone="danger" role="alert">{check.error}</Notice>}
    {!result && !check.loading && !check.error && <Notice>Ainda não analisado. A análise envia a peça à NeuraLake para extrair os argumentos e grava o resultado neste processo.</Notice>}
    {check.loading && <Notice tone="brand" role="status" icon={<RefreshCw size={15} className="animate-spin"/>}>Extraindo argumentos e conferindo a peça…</Notice>}

    {result && <>
      <div className="grid gap-3 md:grid-cols-3">
        <LayerStatus n={1} title="Argumentos e premissas" engine={result.camada_1.fornecedor} status={result.camada_1.status}
          detail={result.camada_1.motivo || plural(args.length, 'argumento extraído', 'argumentos extraídos') + ' da peça.'}/>
        <LayerStatus n={2} title="Premissas × fontes" engine={result.camada_2.fornecedor} status={result.camada_2.status}
          detail={result.camada_2.motivo || `${result.camada_2.perguntas ?? 0} perguntas respondidas.`}/>
        <LayerStatus n={3} title="Conferências internas" engine="código, sem IA" status="concluída"
          detail={plural(checks.length, 'verificação', 'verificações') + '.'}/>
      </div>

      {verified ? <div className="space-y-3">
        <div className="flex h-2 overflow-hidden rounded-full bg-sunk ring-1 ring-line" role="img"
          aria-label={`Premissas: ${tally('compatível')} compatíveis, ${tally('contraditório')} contraditórias, ${tally('sem evidência')} sem evidência`}>
          {Object.entries(premiseColor).map(([value, color]) => <motion.span key={value} className={color}
            initial={{width: 0}} animate={{width: `${(tally(value) / (premises.length || 1)) * 100}%`}} transition={{duration: 0.6, ease: [0.2, 0.7, 0.2, 1]}}/>)}
        </div>
        <ul className="flex flex-wrap gap-x-5 gap-y-1.5 text-sm text-ink-2">
          <li><span aria-hidden="true" className="mr-1.5 inline-block size-2 rounded-full bg-ok"/>{tally('compatível')} compatíveis</li>
          <li><span aria-hidden="true" className="mr-1.5 inline-block size-2 rounded-full bg-danger"/>{tally('contraditório')} contraditórias</li>
          <li><span aria-hidden="true" className="mr-1.5 inline-block size-2 rounded-full bg-warn"/>{tally('sem evidência')} sem evidência</li>
          <li className="text-mute">{premises.filter(p => p.revisar).length} para revisar</li>
        </ul>
      </div> : <Notice>As premissas não foram comparadas às fontes (camada 2 {result.camada_2.status}). A tabela mostra só a extração.</Notice>}

      <ArgumentTable title="Acusação (polo ativo)" items={args.filter(a => a.lado === 'acusação')} docLink={docLink} verified={verified}/>
      <ArgumentTable title="Defesa (polo passivo)" items={args.filter(a => a.lado === 'defesa')} docLink={docLink} verified={verified}/>

      <Block title="Conferências internas · feitas pelo código, sem IA">
        <ul className="space-y-2.5">{[...checks].sort((a, b) => (checkOrder[a.status] ?? 9) - (checkOrder[b.status] ?? 9)).map((c, i) => {
          const [tone, label]: [Tone, string] = checkTone[c.status] ?? ['muted', c.status]
          return <li key={i} className={cn('flex gap-3 rounded-xl border-l-[3px] bg-paper px-4 py-3 ring-1 ring-line', checkAccent[c.status])}>
            <Badge tone={tone}>{label}</Badge>
            <div className="min-w-0 text-sm">
              <p className="font-semibold text-ink">{c.titulo} <span className="font-normal text-mute">{c.categoria}</span></p>
              {c.detalhe && <p className="mt-1 leading-relaxed text-ink-2">{c.detalhe}</p>}
            </div>
          </li>
        })}</ul>
      </Block>
    </>}
  </div>
}

function ArgumentTable({title, items, docLink, verified}: {title: string; items: Row[]; docLink: DocLink; verified: boolean}) {
  return <div className="space-y-3">
    <SectionTitle count={items.length}>{title}</SectionTitle>
    {!items.length ? <Hint>Nenhum argumento identificado neste polo.</Hint> : <div className="overflow-x-auto rounded-xl ring-1 ring-line">
      <table className="w-full min-w-[980px] border-collapse text-left text-sm">
        <thead><tr>{['Argumento', 'Premissa', 'Fonte', 'Resultado', 'Probabilidade', 'Confiança', 'Lei'].map(h => <th key={h}
          className="border-b border-line bg-sunk px-4 py-2.5 text-[11px] font-semibold tracking-wider whitespace-nowrap text-mute uppercase">{h}</th>)}</tr></thead>
        <tbody>{items.flatMap(arg => arg.premissas.map((p: Row, j: number) => <tr key={arg.id + '-' + j} className="align-top transition-colors hover:bg-sunk/60">
          {j === 0 && <td rowSpan={arg.premissas.length} className="w-56 border-b border-line px-4 py-3.5 align-top">
            <p className="font-semibold text-ink"><span className="font-mono text-xs text-mute">{arg.id}</span> {arg.argumento}</p>
            <p className="mt-1 text-xs text-mute">{arg.secao}</p>
          </td>}
          <td className="min-w-56 border-b border-line px-4 py-3.5 leading-relaxed text-ink-2">{p.texto}</td>
          <td className="border-b border-line px-4 py-3.5 text-sm">{!p.fonte ? <span className="text-mute">sem fonte</span>
            : p.fonte.id === 'LINHA-DO-TEMPO' ? <span className="text-mute">{p.fonte.titulo}</span> : docLink(p.fonte.id, p.fonte.titulo)}</td>
          <td className="border-b border-line px-4 py-3.5">
            <Badge tone={verdictTone[p.resultado] ?? 'muted'}>{p.resultado}</Badge>
            {verified && p.revisar && <p className="mt-1.5 text-xs font-medium text-warn">revisar</p>}
          </td>
          <td className="border-b border-line px-4 py-3.5 text-ink-2 tabular-nums">{percent(p.probabilidade)}</td>
          <td className="border-b border-line px-4 py-3.5 text-ink-2 tabular-nums">{percent(p.confianca)}</td>
          {j === 0 && <td rowSpan={arg.premissas.length} className="w-56 border-b border-line px-4 py-3.5 align-top">
            {arg.leis?.length ? <div className="flex flex-col items-start gap-1.5">{arg.leis.map((l: Row, k: number) => <span key={k} className={chipClass(lawState(l.status))}>
              {[l.norma, l.artigo].filter(Boolean).join(', ')}<small className="text-[11px] opacity-80">{l.status}</small>
            </span>)}</div> : <span className="text-xs text-mute">nenhuma lei citada</span>}
          </td>}
        </tr>))}</tbody>
      </table>
    </div>}
  </div>
}
