import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, ChevronDown, Copy, FileText, RefreshCw, Scale, Sparkles, TriangleAlert } from 'lucide-react'
import { api, useDataState, waitForJob } from '../../lib/api'
import { analysisModes, analysisScopes, graphRelations, origins } from '../../lib/catalog'
import { cn, day, plural, type Row } from '../../lib/utils'
import type { CaseDocument, DocLink, SourceDoc } from '../../lib/types'
import { AnswerMarkdown, sourceLink } from '../../components/Legal'
import { Badge, Block, Button, Hint, Notice, Segmented, Skeleton } from '../../components/ui'
import { pieceLabel } from './CaseFiles'

const enc = encodeURIComponent
/** Modos de favor só existem quando a sala diz qual polo é o cliente. */
const needsClient = (value: string) => value === 'favor_cliente' || value === 'favor_adversario'
const modeTitle = (value: string) => analysisModes.find(([id]) => id === value)?.[1] || value
const scopeTitle = (value: string) => analysisScopes.find(([id]) => id === value)?.[1] || value

/** Selo de análise desatualizada: quantas peças entraram no escopo depois da análise. */
const staleNote = (entry: Row) => {
  const added = (entry.new_documents || []).length
  return added ? `Desatualizada: ${plural(added, 'peça nova', 'peças novas')}`
    : 'Desatualizada: uma peça usada mudou ou saiu do escopo'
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

/** Análises da sala: escopo, modo, histórico e selo de desatualização. Cada análise roda como tarefa; a lista vem de
 * `GET /processes/{id}/analyses`, com `outdated` e `new_documents` calculados no servidor. `request` pede uma análise
 * vinda de fora da aba (botões da Resumo). `openSimulator` abre Teses no Simulador (modo Audiência). */
export function AnalysesPanel({item, revision, docLink, request, openSimulator}: {item: Row; revision: number; docLink: DocLink;
  request: {mode: string; at: number} | null; openSimulator: () => void}) {
  const id = item.id
  const pieces: CaseDocument[] = item.case_documents || []
  const client: string | null = item.client?.side || null
  const [refresh, setRefresh] = useState(0)
  const list: Row[] = useDataState<Row[]>('/processes/' + enc(id) + '/analyses', [], revision + refresh).data
  const [mode, setMode] = useState('')
  const [shown, setShown] = useState('')
  const [scope, setScope] = useState('todas')
  const [picked, setPicked] = useState<string[]>([])
  const [running, setRunning] = useState<{mode: string; stage: string} | null>(null)
  const [failed, setFailed] = useState<{mode: string; message: string} | null>(null)
  const [copied, setCopied] = useState(false)
  const [path, setPath] = useState('')
  const handled = useRef(0)

  async function launch(value: string, scopeValue: string, documents: string[]) {
    setMode(value); setShown(''); setFailed(null); setRunning({mode: value, stage: 'na fila'})
    try {
      // A análise é uma tarefa: a API responde com o job e a lista é recarregada quando ele conclui.
      const job = await api('/processes/' + enc(id) + '/analyses', {mode: value, scope: scopeValue,
        documents: scopeValue === 'selecao' ? documents : undefined})
      await waitForJob(job.id, stage => setRunning({mode: value, stage}))
      setRefresh(n => n + 1)
    } catch (e) {
      setFailed({mode: value, message: (e as Error).message})
    } finally {
      setRunning(null)
    }
  }

  useEffect(() => {
    if (!request || request.at === handled.current) return
    handled.current = request.at
    void launch(request.mode, 'todas', [])
  }, [request])

  const latest = (value: string) => list.find(a => a.mode === value)
  const entry: Row | undefined = list.find(a => a.id === shown) || (mode ? latest(mode) : undefined)
  const result: Row | undefined = entry?.result
  const legal: Row[] = result?.legal || []
  const cited = new Set((result?.documents || []).map((d: Row) => d.id))
  const canGenerate = !running && !(scope === 'selecao' && !picked.length) && !(needsClient(mode) && !client)

  function choose(value: string) {
    if (running) return
    setMode(value); setShown(''); setFailed(null)
    // Modo já gerado mostra a última análise; para outro escopo, use "Gerar com este escopo".
    if (!latest(value)) void launch(value, scope, picked)
  }
  function regenerate(old: Row) {
    setScope(old.scope); setPicked(old.scope === 'selecao' ? old.documents : [])
    void launch(old.mode, old.scope, old.documents)
  }
  async function copy() {
    if (!result) return
    await navigator.clipboard.writeText(result.answer)
    setCopied(true)
    setTimeout(() => setCopied(false), 1600)
  }

  return <div className="space-y-6">
    <div className="space-y-3">
      <Segmented label="Escopo da análise" value={scope} onChange={setScope}
        options={analysisScopes.map(([value, title]): [string, string] => [value, title])}/>
      <Hint>{analysisScopes.find(([value]) => value === scope)?.[2]} O escopo vale para a próxima análise gerada.</Hint>
      {scope === 'selecao' && <fieldset className="space-y-2">
        <legend className="text-sm font-medium text-ink">Peças escolhidas</legend>
        {!pieces.length ? <Hint>A sala não tem peças.</Hint>
          : <ul className="grid gap-2 sm:grid-cols-2">{pieces.map(doc => <li key={doc.id}>
            <label className="flex cursor-pointer items-start gap-2.5 rounded-xl bg-sunk/60 p-3 text-sm ring-1 ring-inset ring-line">
              <input type="checkbox" className="mt-0.5 accent-brand" checked={picked.includes(doc.id)}
                onChange={e => setPicked(p => e.target.checked ? [...p, doc.id] : p.filter(x => x !== doc.id))}/>
              <span className="min-w-0">
                <span className="block font-medium text-ink">{pieceLabel(doc)}</span>
                <small className="block truncate text-xs text-mute">{doc.title}</small>
              </span>
            </label>
          </li>)}</ul>}
      </fieldset>}
    </div>

    <div className="grid items-start gap-6 lg:grid-cols-[250px_minmax(0,1fr)]">
      <nav aria-label="Tipo de análise" className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1 lg:mx-0 lg:flex-col lg:overflow-visible lg:p-0">
        {analysisModes.map(([value, title, text, Icon]) => {
          const selected = mode === value
          const locked = needsClient(value) && !client
          const last = latest(value)
          return <button key={value} type="button" aria-pressed={selected} disabled={locked || Boolean(running)}
            title={locked ? 'Defina o lado do cliente na sala para usar este modo.' : undefined} onClick={() => choose(value)}
            className={cn('flex shrink-0 items-start gap-3 rounded-xl px-3 py-2.5 text-left transition-colors lg:w-full disabled:cursor-not-allowed disabled:opacity-50',
              selected ? 'bg-brand-soft text-brand' : 'text-ink-2 hover:bg-sunk')}>
            <Icon size={17} aria-hidden="true" className="mt-0.5 shrink-0"/>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium whitespace-nowrap lg:whitespace-normal">{title}</span>
              <span className={cn('mt-0.5 hidden text-xs leading-snug lg:block', selected ? 'text-brand/75' : 'text-mute')}>
                {locked ? 'Defina o lado do cliente na sala.' : text}</span>
            </span>
            {running?.mode === value ? <RefreshCw size={14} aria-label="Gerando" className="mt-1 shrink-0 animate-spin text-mute"/>
              : last?.outdated ? <TriangleAlert size={14} aria-label="Desatualizada" className="mt-1 shrink-0 text-warn"/>
              : last ? <Check size={14} aria-label="Gerada" className="mt-1 shrink-0 text-ok"/> : null}
          </button>
        })}
      </nav>

      <div className="min-w-0 space-y-6">
        {!mode && !list.length && <div className="flex flex-col items-start gap-3 rounded-2xl bg-sunk/70 p-6 ring-1 ring-line md:p-7">
          <span className="grid size-10 place-items-center rounded-xl bg-paper text-brand ring-1 ring-line"><Sparkles size={18} aria-hidden="true"/></span>
          <p className="font-display text-xl font-medium text-ink">Escolha uma análise</p>
          <p className="max-w-prose text-sm leading-relaxed text-mute">A IA lê trechos das peças do escopo escolhido e as leis do grafo ligadas a
            este processo. Cada análise fica no histórico, com as peças que ela usou.</p>
        </div>}

        {mode && <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" size="sm" disabled={!canGenerate} onClick={() => launch(mode, scope, picked)}>
            <Sparkles size={15} aria-hidden="true"/> Gerar “{modeTitle(mode)}” com este escopo</Button>
          {needsClient(mode) && !client && <span className="text-xs text-mute">Defina o lado do cliente na sala.</span>}
        </div>}

        {mode === 'audiencia' && <div className="flex flex-wrap items-center gap-3">
          <Hint>Para testar as teses com o juiz e os advogados das duas partes, use o Simulador.</Hint>
          <Button size="sm" onClick={openSimulator}>Abrir Simulador</Button>
        </div>}

        {running && <div role="status" className="space-y-4 rounded-2xl bg-paper p-6 ring-1 ring-line">
          <p className="flex items-center gap-2 text-sm text-mute"><RefreshCw size={14} className="animate-spin" aria-hidden="true"/>
            Gerando “{modeTitle(running.mode)}”: {running.stage}…</p>
          <Skeleton className="h-3.5 w-11/12"/><Skeleton className="h-3.5 w-10/12"/><Skeleton className="h-3.5 w-7/12"/>
        </div>}

        {failed && !running && <Notice tone="danger" role="alert" action={<Button size="sm" onClick={() => launch(failed.mode, scope, picked)}>Tentar de novo</Button>}>
          {failed.message}</Notice>}

        {entry && result && !running && <article aria-label={result.title} className="overflow-hidden rounded-2xl bg-paper shadow-card ring-1 ring-line">
          <header className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-6 py-5">
            <div className="min-w-0">
              <h3 className="font-display text-2xl font-medium tracking-tight text-ink">{result.title}</h3>
              <p className="mt-1 text-xs text-mute">{result.provider} · {scopeTitle(entry.scope)} · {day(entry.date)} · {plural(legal.length, 'lei consultada', 'leis consultadas')} no grafo</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" onClick={copy}>{copied ? <><Check size={15}/> Copiado</> : <><Copy size={15}/> Copiar texto</>}</Button>
              <Button size="sm" disabled={Boolean(running)} onClick={() => regenerate(entry)}><RefreshCw size={15}/> Gerar de novo</Button>
            </div>
          </header>
          <div className="space-y-7 p-6">
            {entry.outdated && <Notice tone="warn" icon={<TriangleAlert size={16}/>}>
              {staleNote(entry)}. Esta análise usa o texto anterior das peças; gere de novo para refletir a mudança.</Notice>}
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
                {path === d.id && <div className="space-y-3 pt-2 pb-3"><LawPath doc={d} label={item.number || item.title}/>{sourceLink(d as SourceDoc, docLink, 'Abrir no acervo')}</div>}
              </li>)}</ul>
            </details>}
          </div>
        </article>}

        {mode && !entry && !running && !failed && <Hint>Esta análise ainda não foi gerada. Use “Gerar com este escopo”.</Hint>}

        {list.length > 0 && <Block title={`Histórico desta sala · ${list.length}`}>
          <ul className="divide-y divide-line rounded-xl ring-1 ring-line">
            {list.map(a => <li key={a.id}>
              <button type="button" aria-pressed={entry?.id === a.id} onClick={() => {setMode(a.mode); setShown(a.id)}}
                className={cn('flex w-full flex-wrap items-center justify-between gap-2 px-4 py-3 text-left transition-colors hover:bg-sunk',
                  entry?.id === a.id && 'bg-brand-soft/50')}>
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-ink">{modeTitle(a.mode)}</span>
                  <span className="block text-xs text-mute">{scopeTitle(a.scope)} · {day(a.date)}</span>
                </span>
                {a.outdated ? <Badge tone="amber">{staleNote(a)}</Badge> : <Badge tone="green">Atual</Badge>}
              </button>
            </li>)}
          </ul>
        </Block>}
      </div>
    </div>
  </div>
}
