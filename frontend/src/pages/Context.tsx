import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowRight, FileText, GitBranch, Plus, RefreshCw, Scale, Send } from 'lucide-react'
import { graphRelations } from '../lib/catalog'
import { fetchApi } from '../lib/api'
import { cn, day } from '../lib/utils'
import type { ChatTurn, DocLink, QueryEvent, RetrievedContext } from '../lib/types'
import { MAIN } from '../lib/catalog'
import { AnswerMarkdown, sourceLink } from '../components/Legal'
import { Button, Disclosure, IconButton, Notice, Select } from '../components/ui'

export function ContextPanel({questions, guided, docLink, id}: {questions: string[]; guided: boolean; docLink: DocLink; id: string}) {
  const [query, setQuery] = useState('')
  const [turns, setTurns] = useState<ChatTurn[]>([])
  const [loading, setLoading] = useState(false)
  const [revealed, setRevealed] = useState(0)
  const input = useRef<HTMLTextAreaElement>(null)
  const thread = useRef<HTMLDivElement>(null)
  const follow = useRef(true)
  const length = turns.at(-1)?.answer?.answer.length ?? 0
  const writing = revealed < length
  const pending = loading || writing
  useEffect(() => {
    if (!writing) return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {setRevealed(length); return}
    const timer = window.setInterval(() => setRevealed(n => Math.min(length, n + Math.max(5, Math.ceil(length / 95)))), 24)
    return () => window.clearInterval(timer)
  }, [writing, length])
  useEffect(() => {
    const box = thread.current
    if (box && follow.current) box.scrollTop = box.scrollHeight
  }, [turns, revealed])

  async function ask(task: string) {
    const question = task.trim()
    if (!question || pending) return
    follow.current = true
    setQuery(''); setLoading(true); setRevealed(0)
    setTurns(items => [...items, {question}])
    try {
      const response = await fetchApi('/context/query/stream', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({task: question, contract: question === questions[0] ? MAIN : id}),
      })
      if (!response.ok) {
        const problem = await response.json().catch(() => null)
        throw new Error(typeof problem?.detail === 'string' ? problem.detail : 'Não foi possível preparar a consulta.')
      }
      if (!response.body) throw new Error('A consulta não retornou dados.')
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer = ''
      let complete = false
      while (true) {
        const {done, value} = await reader.read()
        if (done) break
        buffer += value
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''
        for (const line of lines) {
          const event: QueryEvent = JSON.parse(line)
          if (event.type === 'error') throw new Error(event.message)
          if (event.type === 'answer') complete = true
          const change = event.type === 'context' ? {context: event} : {answer: event.answer}
          setTurns(items => [...items.slice(0, -1), {...items[items.length - 1], ...change}])
        }
      }
      if (!complete) throw new Error('A consulta foi interrompida antes de retornar a resposta.')
    } catch (e) {
      setTurns(items => [...items.slice(0, -1), {...items[items.length - 1], error: (e as Error).message}])
    } finally {setLoading(false)}
  }

  return <section aria-label="Consultas contextuais" className="flex min-h-[min(560px,calc(100dvh-9rem))] flex-1 flex-col">
    <div className="flex items-center justify-between gap-3 pb-5">
      <h1 className="font-display text-3xl font-medium tracking-tight text-ink md:text-[2.25rem]">Consultas</h1>
      {turns.length > 0 && <Button size="sm" disabled={pending} onClick={() => {setTurns([]); setQuery(''); input.current?.focus()}}>
        <Plus size={15}/> Nova consulta</Button>}
    </div>

    {!turns.length ? <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-8 py-6">
      <div className="space-y-3 text-center">
        <h2 className="font-display text-4xl leading-tight font-medium tracking-tight text-ink md:text-5xl">Pergunte ao acervo jurídico</h2>
        <p className="text-[15px] text-mute">Consulte contratos, políticas e decisões e abra as fontes da resposta.</p>
      </div>
      <div className="grid gap-2.5">{questions.slice(0, guided ? 1 : 3).map(q => <button key={q} type="button" onClick={() => ask(q)}
        className="group flex items-center gap-3.5 rounded-xl bg-paper px-4 py-3.5 text-left text-sm text-ink-2 ring-1 ring-line transition duration-200 hover:-translate-y-px hover:text-ink hover:shadow-card hover:ring-brand/30">
        <FileText size={16} aria-hidden="true" className="shrink-0 text-brand"/>
        <span className="flex-1">{q}</span>
        <ArrowRight size={15} aria-hidden="true" className="shrink-0 text-faint transition group-hover:translate-x-0.5 group-hover:text-brand"/>
      </button>)}</div>
    </div> : <div ref={thread} aria-label="Histórico desta sessão" onScroll={e => {
      const box = e.currentTarget
      follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < 80
    }} className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
      <div className="mx-auto max-w-3xl space-y-10 py-4">{turns.map((turn, i) => {
        const current = i === turns.length - 1
        return <article key={i} className="space-y-5 border-b border-line pb-10 last:border-0">
          <h2 className="font-display text-[1.9rem] leading-[1.15] font-medium tracking-tight whitespace-pre-wrap text-ink [overflow-wrap:anywhere] md:text-[2.2rem]">{turn.question}</h2>
          <div className="space-y-4">
            {turn.answer ? <>
              <p className="text-xs font-medium text-mute">{turn.answer.provider} · {turn.answer.contract}</p>
              <div className="min-w-0">
                <AnswerMarkdown text={current && writing ? turn.answer.answer.slice(0, revealed) : turn.answer.answer}
                  documents={turn.answer.documents} docLink={docLink}/>
                {current && writing && <span aria-hidden="true" className="ml-0.5 inline-block h-[1.05em] w-0.5 translate-y-[3px] bg-brand animate-caret motion-reduce:animate-none"/>}
              </div>
              {(!current || !writing) && turn.answer.documents.length > 0 && <section aria-label="Fontes consultadas" className="space-y-3 border-t border-line pt-5">
                <h3 className="text-[11px] font-semibold tracking-[.16em] text-mute uppercase">Fontes citadas</h3>
                <ul className="grid gap-2 sm:grid-cols-2">{turn.answer.documents.map(doc => <li key={doc.id}
                  className="flex min-w-0 gap-3 rounded-xl bg-sunk/70 p-3 ring-1 ring-line">
                  {doc.ref ? <Scale size={15} aria-hidden="true" className="mt-0.5 shrink-0 text-mute"/> : <FileText size={15} aria-hidden="true" className="mt-0.5 shrink-0 text-mute"/>}
                  <div className="min-w-0 text-sm">{sourceLink(doc, docLink)}<small className="block text-xs text-mute">{doc.id} · {doc.status}</small></div>
                </li>)}</ul>
              </section>}
            </> : turn.error ? <Notice tone="danger" role="alert">{turn.error}</Notice> :
              <p className="flex items-center gap-3 text-sm text-mute" role="status">
                <span aria-hidden="true" className="flex gap-1">{[0, 1, 2].map(d => <span key={d} className="size-1.5 animate-pulse rounded-full bg-brand" style={{animationDelay: `${d * 150}ms`}}/>)}</span>
                {turn.context ? 'Gerando resposta com as fontes recuperadas' : 'Buscando no acervo e no grafo'}
              </p>}
          </div>
          {turn.context && (!current || !writing) && <Disclosure summary="Como as fontes foram encontradas" className="shadow-none">
            <ContextPath context={turn.context} docLink={docLink}/>
          </Disclosure>}
        </article>
      })}</div>
    </div>}

    <div className="mx-auto mt-4 w-full max-w-3xl">
      <form onSubmit={e => {e.preventDefault(); ask(query)}}
        className="flex items-end gap-2 rounded-2xl bg-paper p-2 pl-4 shadow-card ring-1 ring-line-strong transition focus-within:ring-4 focus-within:ring-brand/10">
        <textarea ref={input} value={query} rows={1} maxLength={1500} onChange={e => setQuery(e.target.value)}
          placeholder={turns.length ? 'Fazer outra pergunta' : 'Pergunte ao LexGraph'} aria-label="Pergunta"
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {e.preventDefault(); ask(query)}
          }}
          className="field-sizing-content max-h-40 min-h-10 flex-1 resize-none bg-transparent py-2.5 text-[15px] text-ink outline-none placeholder:text-faint"/>
        <button type="submit" disabled={pending || !query.trim()} aria-label="Enviar pergunta"
          className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand text-white shadow-sm transition hover:bg-brand-hover active:scale-95 disabled:opacity-40">
          <Send size={16} aria-hidden="true"/>
        </button>
      </form>
      <p className="px-1 pt-2.5 text-xs text-faint">Use perguntas sem dados confidenciais. As consultas são processadas pelo NeuraLake.</p>
    </div>
  </section>
}

function ContextPath({context, docLink}: {context: RetrievedContext; docLink: DocLink}) {
  const [selected, setSelected] = useState(context.documents.find(d => d.steps.length > 1)?.id || context.documents[0]?.id)
  const [replay, setReplay] = useState(0)
  const source = context.documents.find(d => d.id === selected)
  if (!source) return null
  return <section aria-label="Caminho da evidência" className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h3 className="flex items-center gap-2 text-sm font-semibold text-ink"><GitBranch size={16} aria-hidden="true" className="text-brand"/>Caminho da evidência</h3>
      <div className="flex items-center gap-1.5">
        <Select aria-label="Fonte do caminho" value={selected} onChange={e => setSelected(e.target.value)} className="max-w-xs">
          {context.documents.map(doc => <option key={doc.id} value={doc.id}>{doc.title}</option>)}
        </Select>
        {source.steps.length > 0 && <IconButton label="Rever animação" onClick={() => setReplay(n => n + 1)}><RefreshCw size={15}/></IconButton>}
      </div>
    </div>

    {source.steps.length ? <ol key={selected + ':' + replay} aria-label="Nós e conexões do grafo"
      className="flex flex-col gap-1 md:flex-row md:items-stretch md:gap-0 md:overflow-x-auto md:pb-2">
      <li className="md:flex md:min-w-44">
        <div className="flex w-full flex-col gap-1 rounded-xl bg-brand-soft px-4 py-3 ring-1 ring-brand/15">
          <small className="text-xs text-brand/75">Contrato</small><strong className="text-sm text-ink">{context.label}</strong>
        </div>
      </li>
      {source.steps.map((step, i) => <li key={step.id} className="flex flex-col md:flex-1 md:flex-row md:items-stretch">
        <div className="ml-5 flex items-center gap-3 border-l-2 border-brand/30 py-1.5 pl-5 max-md:motion-safe:animate-edge-draw-down md:ml-0 md:flex-1 md:flex-col md:justify-center md:gap-1.5 md:border-0 md:py-0 md:pl-0 md:motion-safe:animate-edge-draw"
          style={{animationDelay: `${i * 480 + 100}ms`}}>
          <small title={step.type} className="text-xs leading-snug text-mute md:text-center">{graphRelations[step.type] || step.type.replaceAll('_', ' ').toLowerCase()}</small>
          <ArrowRight size={14} aria-hidden="true" className="hidden shrink-0 text-brand/70 md:block"/>
        </div>
        <div className={cn('flex min-w-0 flex-col justify-center gap-1 rounded-xl px-4 py-3 ring-1 motion-safe:animate-node-in md:min-w-40',
          step.id === source.id ? 'bg-brand-soft ring-brand/25' : 'bg-sunk ring-line')}
          style={{animationDelay: `${(i + 1) * 480}ms`}}>
          {step.id === source.id ? <>
            <small className="text-xs text-mute">{source.ref ? 'Dispositivo' : 'Documento'} · {source.id}</small>
            <span className="text-sm font-medium text-ink">{sourceLink(source, docLink)}</span>
          </> : <strong className="text-sm font-medium text-ink">{step.label}</strong>}
        </div>
      </li>)}
    </ol> : <p className="text-sm text-mute">{sourceLink(source, docLink)} · {source.status}. Recuperada sem um caminho de grafo exibível.</p>}

    <div className="space-y-1.5 border-l-2 border-line pl-4">
      <p className="text-sm font-semibold text-ink">Por que esta fonte entrou?</p>
      <p className="text-sm leading-relaxed text-ink-2">{source.selection_reasons.join(' · ')}</p>
      <small className="text-xs text-mute">{source.id} · {source.status} · posição {context.documents.indexOf(source) + 1} de {context.documents.length}</small>
    </div>

    <details className="group rounded-xl bg-sunk/60 ring-1 ring-line">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-xl px-4 py-3 text-sm font-semibold text-ink transition-colors hover:bg-sunk [&::-webkit-details-marker]:hidden group-open:rounded-b-none">
        Contexto enviado à IA · {context.documents.length} fontes
        <ArrowDown size={15} aria-hidden="true" className="text-mute transition-transform group-open:rotate-180"/>
      </summary>
      <div className="space-y-3 px-4 pt-1 pb-4">
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-5 gap-y-1.5 text-sm">
          <dt className="text-mute">Pergunta</dt><dd className="text-ink-2">{context.payload.question}</dd>
          <dt className="text-mute">Data de referência</dt><dd className="text-ink-2">{day(context.payload.reference_date)}</dd>
        </dl>
        {context.documents.map(doc => <details key={doc.id} className="group rounded-lg bg-paper px-3 py-2 ring-1 ring-line">
          <summary className="cursor-pointer list-none text-sm font-medium text-brand [&::-webkit-details-marker]:hidden">{doc.id} · {doc.title}</summary>
          <p className="mt-2 text-xs leading-relaxed text-mute">{doc.selection_reasons.join(' · ')}</p>
          <small className="text-xs text-mute">Estado enviado: {context.payload.sources[doc.id].status}</small>
          <pre className="mt-2 max-h-56 overflow-auto rounded-lg bg-canvas p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap text-ink-2 [overflow-wrap:anywhere]">{context.payload.sources[doc.id].text}</pre>
        </details>)}
      </div>
    </details>
  </section>
}
