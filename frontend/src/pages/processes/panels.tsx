import { useState } from 'react'
import { motion } from 'motion/react'
import { ArrowRight, CalendarClock, Check, RefreshCw, ShieldCheck, Sparkles, TriangleAlert } from 'lucide-react'
import { analysisModes, checkOrder, checkTone, lawState, verdictTone } from '../../lib/catalog'
import { cn, day, initials, percent, plural, type Row } from '../../lib/utils'
import type { Analysis, CaseDocument, DocLink, Run, Tone } from '../../lib/types'
import { LegalAlert } from '../../components/Legal'
import { Badge, Block, Button, Hint, Notice, SectionTitle, Segmented } from '../../components/ui'
import { NetworkView } from '../Graph'
import { PieceTag } from './CaseFiles'
import { AnalysesPanel } from './analyses'
import { NotesPanel } from './notes'

const chipClass = (state: string) => cn('inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset',
  state === 'bad' ? 'bg-danger-soft text-danger ring-danger-line' : state === 'warn' ? 'bg-warn-soft text-warn ring-warn-line' : 'bg-sunk text-ink-2 ring-line')

/** Norma com artigo fora de vigência ou não localizado no acervo. */
export const hasProblem = (n: Row) => n.revogada || n.articles.some((a: Row) => a.state !== 'localizado')

export function PartyColumn({label, parties}: {label: string; parties: Row[]}) {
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

export function OverviewPanel({item, pieces, docLink, openContract, analyze, openAnalysis, revision, run}: {item: Row;
  pieces: Map<string, CaseDocument>; docLink: DocLink; openContract: (id: string) => void; analyze: (mode: string) => void;
  openAnalysis: () => void; revision: number; run: Run}) {
  const [allAlerts, setAllAlerts] = useState(false)
  const alerts: Row[] = item.alerts || []
  const requests: Row[] = item.requests || []
  const deadlines: Row[] = item.deadlines || []
  return <div className="space-y-8">
    {!item.corpus && <Notice tone="warn" icon={<TriangleAlert size={16}/>}>
      Acervo normativo não importado: as citações foram extraídas, mas não conferidas. Rode <code className="font-mono text-[0.9em]">scripts/importar-leis</code> para verificá-las.</Notice>}
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-brand-soft/60 p-4 ring-1 ring-brand/10">
      <p className="flex items-center gap-2.5 text-sm font-semibold text-brand"><Sparkles size={17} aria-hidden="true"/>Análise com IA</p>
      <div className="flex flex-wrap items-center gap-2">
        {analysisModes.slice(0, 2).map(([value, label]) => <Button key={value} size="sm" onClick={() => analyze(value)}>{label}</Button>)}
        <Button size="sm" variant="link" onClick={openAnalysis}>Todas as análises <ArrowRight size={14} aria-hidden="true"/></Button>
      </div>
    </div>
    <div className="space-y-3">
      <SectionTitle icon={<TriangleAlert size={16}/>} count={alerts.length}>Exige atenção</SectionTitle>
      {alerts.length ? <div className="space-y-3">
        {(allAlerts ? alerts : alerts.slice(0, 3)).map((a, i) => <LegalAlert key={i} alert={a} docLink={docLink}
          document={a.documents?.[0]} openContract={openContract}
          origin={<PieceTag doc={a.documents?.[0]} section={a.section} pieces={pieces} docLink={docLink}/>}/>)}
        {alerts.length > 3 && <Button variant="link" onClick={() => setAllAlerts(!allAlerts)}>
          {allAlerts ? 'Mostrar menos' : `Mostrar mais ${plural(alerts.length - 3, 'alerta', 'alertas')}`}</Button>}
      </div> : <Notice tone="ok" icon={<Check size={16}/>}>Nenhum alerta: as citações conferidas estão vigentes.</Notice>}
    </div>
    <div className="grid gap-8 lg:grid-cols-2">
      <div className="space-y-3">
        <SectionTitle count={requests.length}>Pedidos</SectionTitle>
        {requests.length ? <ol className="space-y-2.5">{requests.map((r, i) => <li key={i}
          className="flex gap-3 rounded-xl bg-sunk/70 px-4 py-3 text-sm leading-relaxed text-ink-2 ring-1 ring-line">
          <span className="mt-px grid size-5 shrink-0 place-items-center rounded-md bg-paper font-mono text-[11px] font-semibold text-brand ring-1 ring-line">{i + 1}</span>
          <span className="min-w-0 flex-1">{r.text}</span>
          <PieceTag doc={r.document} pieces={pieces} docLink={docLink}/>
        </li>)}</ol> : <Hint>Nenhum pedido enumerado nas peças.</Hint>}
      </div>
      <div className="space-y-3">
        <SectionTitle hint={deadlines.length ? 'Confirme a contagem no sistema do tribunal.' : undefined}>Prazos mencionados</SectionTitle>
        {deadlines.length ? <ul className="space-y-2.5">{deadlines.map((d, i) => <li key={i}
          className="flex gap-3 rounded-xl border border-warn-line bg-warn-soft/60 px-4 py-3">
          <CalendarClock size={17} aria-hidden="true" className="mt-0.5 shrink-0 text-warn"/>
          <div className="min-w-0 flex-1">
            <p className="font-semibold text-ink">{d.amount} {d.unit}</p>
            <p className="text-sm leading-relaxed text-ink-2">{d.text}</p>
            <div className="mt-2"><PieceTag doc={d.document} pieces={pieces} docLink={docLink}/></div>
          </div>
        </li>)}</ul> : <Hint>Nenhum prazo mencionado.</Hint>}
      </div>
    </div>
    <NotesPanel item={item} revision={revision} run={run} pieces={pieces}/>
  </div>
}

export function LawPanel({item, pieces, docLink}: {item: Row; pieces: Map<string, CaseDocument>; docLink: DocLink}) {
  const [filter, setFilter] = useState<'todas' | 'problemas'>('todas')
  const norms: Row[] = item.norms || []
  const precedents: Row[] = item.precedents || []
  const issues = norms.filter(hasProblem).length + precedents.filter(p => p.status === 'cancelada').length
  return <div className="space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <Segmented label="Filtrar citações" value={filter} onChange={v => setFilter(v as 'todas' | 'problemas')}
        options={[['todas', 'Todas', norms.length + precedents.length], ['problemas', 'Com problema', issues]]}/>
      <p className="text-xs text-mute">Conferidas no acervo normativo</p>
    </div>
    <ul className="space-y-3">
      {norms.filter(n => filter === 'todas' || hasProblem(n)).map(n => {
        const place = n.places?.[0]
        return <li key={n.id} className="grid gap-4 rounded-xl border border-line p-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)_auto] md:items-start">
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
            <PieceTag doc={place?.document} section={place?.section} pieces={pieces} docLink={docLink}/>
          </div>
          {n.successor && <p className="text-sm text-ink-2 md:col-span-3">Substituída por {docLink(n.successor.id, n.successor.short + ' · ' + n.successor.article, n.successor.article)}</p>}
        </li>
      })}
      {precedents.filter(p => filter === 'todas' || p.status === 'cancelada').map(p => <li key={p.id}
        className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-line p-4">
        <div className="min-w-0">
          <div>{docLink(p.id, p.label)}</div>
          <p className="mt-1 text-sm text-mute">{p.text}</p>
          <div className="mt-2"><PieceTag doc={p.places?.[0]?.document} section={p.places?.[0]?.section} pieces={pieces} docLink={docLink}/></div>
        </div>
        <Badge tone={p.status === 'cancelada' ? 'red' : 'muted'}>{p.status}</Badge>
      </li>)}
    </ul>
    {item.unresolved?.length > 0 && <Notice tone="warn">Citações sem correspondência no acervo: {item.unresolved.map((u: Row) => u.text).join(', ')}.</Notice>}
    {!norms.length && !precedents.length && <Hint>Nenhuma lei ou precedente conferido nas peças.</Hint>}
  </div>
}

export function TimelinePanel({item, pieces, docLink}: {item: Row; pieces: Map<string, CaseDocument>; docLink: DocLink}) {
  const events: Row[] = item.timeline || []
  if (!events.length) return <Hint>Nenhuma data identificada nas peças.</Hint>
  return <ol className="relative ml-2 space-y-6 border-l border-line pl-7">
    {events.map((t, i) => <motion.li key={i} initial={{opacity: 0, x: -4}} animate={{opacity: 1, x: 0}}
      transition={{delay: Math.min(i, 12) * 0.04}} className="relative">
      <span aria-hidden="true" className="absolute -left-[34px] top-1.5 size-2.5 rounded-full bg-brand ring-4 ring-paper"/>
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-xs font-semibold tracking-wide text-mute tabular-nums">{day(t.date)}</p>
        {t.document ? <PieceTag doc={t.document} pieces={pieces} docLink={docLink}/>
          : <Badge tone="muted">{t.source === 'datajud' ? 'DataJud' : t.source}</Badge>}
      </div>
      <p className="mt-1 text-[15px] leading-relaxed text-ink">{t.text}</p>
    </motion.li>)}
  </ol>
}

export function RelationsPanel({item, revision, docLink, openContract, select}: {item: Row; revision: number; docLink: DocLink;
  openContract: (id: string) => void; select: (id: string) => void}) {
  const contracts: Row[] = item.contract_links || []
  return <div className="space-y-8">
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
}

export function AnalysisPanel({item, revision, docLink, view, setView, request, check, runCheck}: {item: Row;
  revision: number; docLink: DocLink; view: 'ai' | 'consistency'; setView: (view: 'ai' | 'consistency') => void;
  request: {mode: string; at: number} | null; check: Analysis; runCheck: () => void}) {
  return <div className="space-y-6">
    <Segmented label="Tipo de análise" value={view} onChange={v => setView(v as 'ai' | 'consistency')}
      options={[['ai', 'Com IA'], ['consistency', 'Consistência', check.result?.argumentos?.length]]}/>
    {view === 'ai' ? <AnalysesPanel item={item} revision={revision} docLink={docLink} request={request}/>
      : <ConsistencyPanel check={check} run={runCheck} docLink={docLink} outdated={Boolean(item.consistency_outdated)}/>}
  </div>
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

function ConsistencyPanel({check, run, docLink, outdated}: {check: Analysis; run: () => void; docLink: DocLink; outdated: boolean}) {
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
        <p className="text-sm leading-relaxed text-mute">Cada tese da peça principal vira premissas. A NeuraLake extrai as teses; o Jev compara cada premissa às fontes
          do estado, quando ativado; o código confere cálculos, datas, CNPJ e citações. Confirme cada premissa na fonte antes de usar.</p>
      </div>
      <Button variant="primary" onClick={run} disabled={check.loading}>
        {check.loading ? <><RefreshCw size={15} className="animate-spin"/> Analisando…</>
          : result ? <><RefreshCw size={15}/> Analisar de novo</> : <><Sparkles size={15}/> Analisar consistência</>}
      </Button>
    </div>

    {outdated && <Notice tone="warn" icon={<TriangleAlert size={16}/>}>Peças mudaram desde a última análise.</Notice>}
    {check.error && <Notice tone="danger" role="alert">{check.error}</Notice>}
    {!result && !check.loading && !check.error && <Notice>Ainda não analisado. A análise envia a peça principal à NeuraLake para extrair os argumentos e grava o resultado neste processo.</Notice>}
    {check.loading && <Notice tone="brand" role="status" icon={<RefreshCw size={15} className="animate-spin"/>}>Extraindo argumentos e conferindo a peça principal…</Notice>}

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
