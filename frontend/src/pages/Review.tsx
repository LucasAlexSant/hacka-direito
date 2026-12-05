import { useEffect, useRef, useState } from 'react'
import { ArrowDownToLine, ArrowRight, Check, ChevronDown, FileText, FileUp, GitBranch, Plus, Play, RefreshCw, ShieldCheck,
  Sparkles, TriangleAlert } from 'lucide-react'
import { api, useData } from '../lib/api'
import { cn, day, money, plural, type Row } from '../lib/utils'
import type { DocLink, SourceDoc } from '../lib/types'
import { MAIN } from '../lib/catalog'
import { AnswerMarkdown, LegalAlert, sourceLink } from '../components/Legal'
import { Badge, Block, Button, Card, Disclosure, Notice, PageHeader, Select, Table, Timeline } from '../components/ui'
import { LazyNetworkView as NetworkView } from '../components/LazyNetwork'
import { ExtractionPanel } from '../components/Extraction'

type Tone = 'red' | 'amber' | 'green'

export function Review({id, revision, actor, busy, action, run, saveFile, docLink, showException, approve, roles, setActor, nav,
  openProcess}: {
  id: string; revision: number; actor: string; busy: boolean; action: (p: string, l: string) => Promise<Row | undefined>;
  run: (p: string, payload: object | FormData, l: string) => Promise<Row | undefined>;
  saveFile: (path: string, filename: string, label: string) => Promise<void>;
  docLink: DocLink; showException: () => void; approve: (field: string) => Promise<Row | undefined>;
  roles: Row; setActor: (actor: string) => void; nav: (page: string) => void; openProcess: (id: string) => void;
}) {
  const c = useData<Row>('/contracts/' + id, {}, revision)
  const legal = useData<Row>('/contracts/' + id + '/legal', {}, revision)
  const legalAlerts: Row[] = legal.alerts || []
  const versions = useData<Row[]>('/contracts/' + id + '/versions', [], revision)
  const findings = useData<Row[]>('/contracts/' + id + '/findings', [], revision)
  const timeline = useData<Row[]>('/audit?contract=' + id, [], revision)
  const [selected, setSelected] = useState('')
  const [version, setVersion] = useState('')
  const [contextOpen, setContextOpen] = useState(false)
  const [graphOpen, setGraphOpen] = useState(false)
  const [context, setContext] = useState<Row>({})
  const [showExplanation, setShowExplanation] = useState(false)
  const findingDetail = useRef<HTMLElement>(null)
  useEffect(() => {
    if (!contextOpen) return
    let live = true
    api('/context/retrieve', {contract: id, task: id}).then(r => {if (live) setContext(r)}).catch(() => {})
    return () => {live = false}
  }, [id, revision, contextOpen])

  const groups = [
    {label: 'Violações', tone: 'red' as Tone, items: findings.filter(f => f.status === 'NÃO CONFORME')},
    {label: 'Pendências', tone: 'amber' as Tone, items: findings.filter(f => ['PENDENTE', 'INFORMAÇÃO INSUFICIENTE'].includes(f.status))},
    {label: 'Verificações concluídas', tone: 'green' as Tone, items: findings.filter(f => ['CONFORME', 'EXCEÇÃO APROVADA', 'NÃO APLICÁVEL'].includes(f.status))},
  ]
  const f = findings.find(item => item.rule === selected) || groups.find(g => g.items.length)?.items[0]
  const viewedVersion = versions.find(v => v.id === version) || c.version
  const inReview = c.status === 'em revisão'
  const canRevise = id === MAIN && inReview && c.version?.number === 1
  const approvers: Record<string, string> = {finance: 'andre', privacy: 'beatriz', security: 'camila'}
  const approvalActor = f?.status === 'PENDENTE' && inReview ? approvers[f.field] : undefined
  const exceptionActor = f?.field === 'penalty' && inReview ? 'ricardo' : undefined
  const requiredActor = approvalActor || exceptionActor
  const evidences: Row[] = f?.evidences || []
  const basis: Row[] = (f && legal.basis?.[f.rule]) || []
  const ruleAlerts = legalAlerts.filter(a => f && a.rule === f.rule)
  const appliedPolicies: string[] = c.reviews?.find((review: Row) => review.id === f?.run)?.policy || []
  const diff: [string, string, string][] = [['penalty', 'Multa', '%'], ['annex', 'Anexo de proteção de dados', ''], ['incident', 'Prazo para comunicar incidentes', ' h']]
  const renderValue = (value: unknown, unit: string) => value === undefined ? '—' : typeof value === 'boolean' ? value ? 'Incluído' : 'Ausente' : String(value) + unit
  const renderEvidence = (e: Row) => <div key={e.id} className="rounded-xl border-l-2 border-brand/40 bg-sunk/70 px-4 py-3">
    {docLink(e.document, e.document === c.version?.document ? 'Cláusula ' + e.section + ' do contrato'
      : appliedPolicies.includes(e.document) ? 'Política aplicável · seção ' + e.section : e.document + ' · ' + e.section, e.section)}
    <p className="mt-1.5 text-sm leading-relaxed text-ink-2">{e.excerpt}</p>
  </div>

  function selectFinding(rule: string) {
    setSelected(rule)
    setShowExplanation(false)
    if (window.matchMedia('(max-width: 1279px)').matches) {
      requestAnimationFrame(() => findingDetail.current?.scrollIntoView({behavior: 'smooth', block: 'start'}))
    }
  }
  async function analyze(revised = false) {
    // A versão revisada de demonstração é a da DataCloud; a revisão por documento sai do painel de extração.
    const endpoint = revised ? 'versions/demo' : 'review'
    const result = await action('/contracts/' + id + '/' + endpoint, revised ? 'Recebimento da versão revisada' : 'Análise do contrato')
    if (!result) return
    const items: Row[] = result.findings || []
    setSelected((items.find(item => item.status === 'NÃO CONFORME') || items.find(item => item.status === 'PENDENTE'))?.rule || '')
    setShowExplanation(false)
    if (revised) setVersion('')
  }

  const dot: Record<Tone, string> = {red: 'bg-danger', amber: 'bg-warn', green: 'bg-ok'}

  return <div className="space-y-6">
    <PageHeader eyebrow="Revisão jurídica" title={c.title || 'Revisão jurídica'}
      description={c.version ? id + ' · Versão ' + c.version.number : id}>
      {c.status && <Badge tone={c.ready ? 'green' : undefined}>{c.ready ? 'Apto para formalização' : c.status}</Badge>}
    </PageHeader>

    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 p-3 pl-4">
        <div className="flex flex-wrap items-center gap-2">
          <Button variant={findings.length ? 'secondary' : 'primary'} disabled={busy || !c.version} onClick={() => analyze()}>
            <Play size={16}/>{findings.length ? 'Reanalisar contrato' : 'Analisar contrato'}
          </Button>
          {canRevise && (actor === 'mariana'
            ? <Button variant={findings.length ? 'primary' : 'secondary'} disabled={busy} onClick={() => analyze(true)}>
              <ArrowDownToLine size={16}/> Receber versão revisada</Button>
            : <Button variant="link" disabled={busy} onClick={() => setActor('mariana')}>Usar perfil de Mariana Costa para receber a revisão</Button>)}
        </div>
        {viewedVersion && <div className="flex flex-wrap items-center gap-2">
          {versions.length > 1 && <Select aria-label="Versão do documento" value={viewedVersion.id} onChange={e => setVersion(e.target.value)} className="w-40">
            {versions.map(v => <option key={v.id} value={v.id}>Versão {v.number}</option>)}
          </Select>}
          {docLink(viewedVersion.document, 'Abrir contrato original')}
          {findings.length > 0 && <Button size="sm" disabled={busy} onClick={() => saveFile('/contracts/' + id + '/opinion.docx',
            'parecer-' + id + '.docx', 'Geração do parecer')}><FileText size={15}/>Parecer (DOCX)</Button>}
          {f?.suggestion && <Button size="sm" disabled={busy} onClick={() => saveFile('/contracts/' + id + '/redline.docx?rule=' +
            encodeURIComponent(f.rule), 'redline-' + id + '.docx', 'Geração do redline')}><FileText size={15}/>Redline (DOCX)</Button>}
        </div>}
      </div>
    </Card>

    {inReview && (actor === 'mariana'
      ? <Card title="Nova versão a partir do documento revisado" icon={<FileUp size={16}/>}>
        <div className="p-5"><ExtractionPanel id={id} busy={busy} run={run}/></div>
      </Card>
      : <div><Button variant="link" disabled={busy} onClick={() => setActor('mariana')}>Usar perfil de Mariana Costa para enviar uma nova versão</Button></div>)}

    {c.ready && inReview && <Notice tone="ok" role="status" icon={<Check size={17}/>}>
      A revisão está concluída. O contrato pode ser encaminhado à formalização.</Notice>}

    {legalAlerts.some(a => !a.rule) && <Card title="Alertas jurídicos" icon={<TriangleAlert size={16}/>}>
      <div className="space-y-3 p-5">{legalAlerts.filter(a => !a.rule).map((a, i) =>
        <LegalAlert key={i} alert={a} docLink={docLink} openProcess={openProcess}/>)}</div>
    </Card>}

    {findings.length > 0 && f && <div className="grid items-start gap-5 xl:grid-cols-[320px_minmax(0,1fr)]">
      <Card title="Resultado da revisão" icon={<ShieldCheck size={16}/>} extra={<span className="text-xs text-mute tabular-nums">{plural(findings.length, 'verificação', 'verificações')}</span>}>
        <div className="py-1">
          {groups.filter(group => group.items.length).map(group => <details key={group.label} className="group border-t border-line first:border-t-0"
            open={group.tone !== 'green' || group.items.some(item => item.rule === f.rule) || undefined}>
            <summary className="flex cursor-pointer list-none items-center gap-2.5 px-5 py-3 transition-colors hover:bg-sunk/60 [&::-webkit-details-marker]:hidden">
              <span aria-hidden="true" className={cn('size-2 shrink-0 rounded-full', dot[group.tone])}/>
              <strong className="flex-1 text-sm font-semibold text-ink">{group.label}</strong>
              <span className="text-xs tabular-nums text-mute">{group.items.length}</span>
              <ChevronDown size={15} aria-hidden="true" className="text-mute transition-transform group-open:rotate-180"/>
            </summary>
            <div className="pb-2">
              {group.items.map(item => <button type="button" key={item.rule} aria-pressed={f.rule === item.rule}
                onClick={() => selectFinding(item.rule)}
                className={cn('flex w-full items-center justify-between gap-3 py-2.5 pr-4 pl-9 text-left text-sm transition-colors',
                  f.rule === item.rule ? 'bg-brand-soft/70 font-medium text-brand' : 'text-ink-2 hover:bg-sunk hover:text-ink')}>
                <span>{item.name}</span><ArrowRight size={14} aria-hidden="true" className="shrink-0 opacity-60"/>
              </button>)}
            </div>
          </details>)}
        </div>
      </Card>

      <section ref={findingDetail} tabIndex={-1} aria-labelledby="finding-title"
        className="scroll-mt-28 min-w-0 space-y-6 rounded-2xl bg-paper p-6 shadow-card ring-1 ring-line outline-none md:p-7">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[11px] font-semibold tracking-[.16em] text-mute uppercase">Verificação</p>
            <h2 id="finding-title" className="mt-1.5 font-display text-[1.9rem] leading-tight font-medium tracking-tight text-ink">{f.name}</h2>
          </div>
          <Badge>{f.status}</Badge>
        </div>
        <p className="text-[15px] leading-relaxed text-ink-2">{f.explanation}</p>

        {requiredActor && <div className="flex flex-wrap items-center gap-3 rounded-xl bg-sunk p-4 ring-1 ring-line">
          {actor !== requiredActor
            ? <Button disabled={busy} onClick={() => setActor(requiredActor)}>Usar perfil de {roles[requiredActor]?.[0] || f.responsible}</Button>
            : approvalActor
              ? <Button variant="primary" disabled={busy} onClick={() => approve(f.field)}><Check size={15}/> Registrar aprovação</Button>
              : <Button variant="primary" disabled={busy} onClick={showException}><Plus size={15}/> Registrar exceção</Button>}
          {exceptionActor && <small className="text-mute">{f.responsible}</small>}
        </div>}

        {f.recommendation && !approvalActor && f.status !== 'CONFORME' && f.status !== 'NÃO APLICÁVEL' && <Notice tone="brand" title="Recomendação">
          {f.recommendation}</Notice>}

        {!!evidences.length && <Block title="Evidências">
          {evidences.slice(0, 4).map(renderEvidence)}
          {evidences.length > 4 && <Disclosure key={f.rule} summary={`Mais evidências (${evidences.length - 4})`} className="shadow-none">
            <div className="space-y-3">{evidences.slice(4).map(renderEvidence)}</div>
          </Disclosure>}
        </Block>}

        {(basis.length > 0 || ruleAlerts.length > 0) && <Block title="Fundamento legal">
          {Object.values(basis.reduce((groupsByNorm: Record<string, Row[]>, b) => {(groupsByNorm[b.norm + b.summary] ??= []).push(b); return groupsByNorm}, {}))
            .map(items => <div className="space-y-2.5 rounded-xl bg-sunk/70 p-4 ring-1 ring-line" key={items[0].norm + items[0].summary}>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <p className="font-semibold text-ink">{items[0].short}</p>
                <Badge tone="muted">{items[0].status}</Badge>
              </div>
              <p className="text-sm text-mute">{items[0].summary} {items[0].label}.</p>
              <div className="space-y-1.5 pt-1">{items.map(b => <details key={b.article} className="group rounded-lg bg-paper px-3 py-2 ring-1 ring-line">
                <summary className="flex list-none items-center justify-between gap-2 text-sm font-medium text-brand [&::-webkit-details-marker]:hidden">
                  {b.article}<ChevronDown size={14} aria-hidden="true" className="transition-transform group-open:rotate-180"/>
                </summary>
                {b.text && <p className="mt-2 text-sm leading-relaxed text-ink-2">{b.text}</p>}
                <div className="mt-2">{docLink(b.norm, 'Abrir no acervo', b.article)}</div>
              </details>)}</div>
            </div>)}
          {ruleAlerts.map((a, i) => <LegalAlert key={i} alert={a} docLink={docLink} openProcess={openProcess}/>)}
        </Block>}

        <Block title="Explicação">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-mute">Resumo gerado a partir das evidências desta verificação.</p>
            <Button size="sm" variant="secondary" aria-expanded={showExplanation} onClick={() => setShowExplanation(!showExplanation)}>
              <Sparkles size={15} aria-hidden="true"/>{showExplanation ? 'Recolher' : 'Pedir explicação à IA'}
            </Button>
          </div>
          {showExplanation && <FindingExplanation key={f.id} id={f.id} docLink={docLink}/>}
        </Block>
      </section>
    </div>}

    {versions.length > 1 && <Card title="Mudanças entre versões" icon={<GitBranch size={16}/>}>
      <Table headers={['Campo', ...versions.map(v => 'Versão ' + v.number)]}
        rows={diff.filter(([field]) => new Set(versions.map(v => v.fields[field])).size > 1)
          .map(([field, label, unit]) => [label, ...versions.map(v => renderValue(v.fields[field], unit))])}/>
    </Card>}

    <Disclosure summary="Contexto do contrato" onToggle={setContextOpen} key={id}>
      <div className="space-y-6">
        {c.version && <p className="text-sm text-ink-2">{money(c.version.fields.value)} · {c.version.fields.months} meses</p>}
        {!!context.documents?.length && <Block title="Documentos relacionados">
          {context.documents.map((d: Row) => <div key={d.id} className="rounded-xl bg-sunk/70 px-4 py-3 ring-1 ring-line">
            {docLink(d.id, d.title)}<p className="mt-1 text-sm text-ink-2">{d.reason}</p></div>)}
        </Block>}
        <div className="flex flex-wrap gap-4">
          <Button variant="link" onClick={() => nav('graph')}>Abrir grafo completo</Button>
          <Button variant="link" onClick={() => nav('policies')}>Ver políticas e regras</Button>
        </div>
        <Disclosure summary="Ver relações do contrato" className="shadow-none" onToggle={setGraphOpen}>
          {graphOpen && <NetworkView id={id} revision={revision} docLink={docLink} compact/>}
        </Disclosure>
      </div>
    </Disclosure>

    {c.reviews?.length > 0 && <Disclosure summary="Histórico da revisão">
      <div className="space-y-6">
        <ReviewHistory rows={c.reviews} revision={revision} docLink={docLink}/>
        <Timeline rows={timeline.slice(0, 8)}/>
      </div>
    </Disclosure>}
  </div>
}

function FindingExplanation({id, docLink}: {id: string; docLink: DocLink}) {
  const [result, setResult] = useState<Row>()
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  useEffect(() => {
    let active = true
    api('/findings/' + encodeURIComponent(id) + '/explain', {})
      .then(value => {if (active) setResult(value)})
      .catch(err => {if (active) setError((err as Error).message)})
    return () => {active = false}
  }, [id, attempt])
  if (error) return <Notice tone="danger" role="alert" action={<Button size="sm" onClick={() => {setError(''); retry(n => n + 1)}}>Tentar novamente</Button>}>
    {error}</Notice>
  if (!result) return <p className="flex items-center gap-2 text-sm text-mute" role="status">
    <RefreshCw size={14} className="animate-spin" aria-hidden="true"/>Gerando explicação com as evidências da revisão…</p>
  return <div className="space-y-4 rounded-xl bg-sunk/60 p-5 ring-1 ring-line">
    <p className="text-xs font-medium text-mute">Explicação gerada · {result.provider}</p>
    <AnswerMarkdown text={result.answer} documents={result.documents} docLink={docLink}/>
    <div className="flex flex-wrap gap-2">{(result.documents as SourceDoc[]).map(doc => <span key={doc.id}
      className="rounded-md bg-paper px-2.5 py-1 text-sm ring-1 ring-line">{sourceLink(doc, docLink, doc.ref ? doc.title : doc.id)}</span>)}</div>
  </div>
}

function ReviewHistory({rows, revision, docLink}: {rows: Row[]; revision: number; docLink: DocLink}) {
  const [id, setId] = useState('')
  const item = useData<Row>(id ? '/reviews/' + id : '', {}, revision)
  return <div className="space-y-4">
    <Select aria-label="Análise anterior" value={id} onChange={e => setId(e.target.value)} className="w-full sm:w-96">
      <option value="">Consultar análise anterior</option>
      {rows.slice().reverse().map(r => <option key={r.id} value={r.id}>{day(r.date)} · {r.version} · {r.id}</option>)}
    </Select>
    {item.findings?.map((f: Row) => <div key={f.id} className="space-y-2 rounded-xl bg-sunk/70 p-4 ring-1 ring-line">
      <div className="flex flex-wrap items-center justify-between gap-2"><strong className="text-sm">{f.name}</strong><Badge>{f.status}</Badge></div>
      <div className="flex flex-wrap gap-3">{[...new Set<string>(f.evidences.map((e: Row) => e.document))].map(docId => <span key={docId}>{docLink(docId)}</span>)}</div>
    </div>)}
  </div>
}
