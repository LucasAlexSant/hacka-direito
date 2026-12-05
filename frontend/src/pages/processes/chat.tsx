import { useMemo, useState } from 'react'
import { FileText, RefreshCw, Send } from 'lucide-react'
import { fetchApi, useDataState } from '../../lib/api'
import type { Row } from '../../lib/utils'
import type { CaseDocument, DocLink, SourceDoc } from '../../lib/types'
import { AnswerMarkdown } from '../../components/Legal'
import { Button, Hint, Notice, Skeleton, fieldClass } from '../../components/ui'
import { pieceLabel } from './CaseFiles'

/** Pergunta em andamento: fontes chegam antes da resposta, e um erro fica disponível para tentar de novo. */
type Pending = {question: string; sources?: Row[]; answer?: Row; error?: string}

/** Fontes citadas por uma pergunta: peças da sala com o título do selo, leis (LEX) com o identificador. */
function SourceList({ids, pieces, docLink}: {ids: string[]; pieces: Map<string, CaseDocument>; docLink: DocLink}) {
  if (!ids.length) return null
  return <ul className="flex flex-wrap gap-2" aria-label="Fontes da resposta">
    {ids.map(id => <li key={id} className="inline-flex items-center gap-1.5 rounded-md bg-sunk px-2 py-1 text-xs text-ink-2 ring-1 ring-inset ring-line">
      <FileText size={12} aria-hidden="true" className="text-mute"/>
      {pieces.has(id) ? docLink(id, pieceLabel(pieces.get(id)!)) : <span>{id}</span>}
    </li>)}
  </ul>
}

/** Chat da sala: responde só com as peças e as leis da sala, grava cada pergunta no histórico e mostra as fontes
 * clicáveis. A resposta chega em NDJSON (`context`, depois `answer` ou `error`), como na consulta do acervo. */
export function ChatPanel({item, revision, docLink}: {item: Row; revision: number; docLink: DocLink}) {
  const base = '/processes/' + encodeURIComponent(item.id)
  const [refresh, setRefresh] = useState(0)
  const history: Row[] = useDataState<Row[]>(base + '/chats', [], revision + refresh).data
  const [question, setQuestion] = useState('')
  const [pending, setPending] = useState<Pending | null>(null)
  const pieces = useMemo(() => new Map<string, CaseDocument>((item.case_documents || []).map((d: CaseDocument) => [d.id, d] as const)),
    [item.case_documents])
  const turns = [...history].reverse()

  async function ask(text: string) {
    const value = text.trim()
    if (!value || pending) return
    setQuestion('')
    setPending({question: value})
    try {
      const response = await fetchApi(base + '/ask', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({question: value}),
      })
      if (!response.ok) {
        const problem = await response.json().catch(() => null)
        throw new Error(typeof problem?.detail === 'string' ? problem.detail : 'Não foi possível responder agora.')
      }
      if (!response.body) throw new Error('A pergunta não retornou dados.')
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer = ''
      let complete = false
      while (true) {
        const {done, value: chunk} = await reader.read()
        if (done) break
        buffer += chunk
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''
        for (const line of lines) {
          if (!line.trim()) continue
          const event = JSON.parse(line)
          if (event.type === 'error') throw new Error(event.message)
          if (event.type === 'context') setPending(p => p && {...p, sources: event.documents})
          if (event.type === 'answer') {
            complete = true
            setPending(p => p && {...p, answer: event.answer})
          }
        }
      }
      if (!complete) throw new Error('A pergunta foi interrompida antes da resposta.')
      setPending(null)
    } catch (e) {
      setPending(p => p && {...p, error: (e as Error).message})
    } finally {
      setRefresh(n => n + 1)
    }
  }

  return <div className="space-y-6">
    <div className="space-y-1">
      <h3 className="text-[15px] font-semibold text-ink">Pergunte à sala</h3>
      <Hint>Respostas saem só das peças e das leis desta sala, com fonte. Cada pergunta fica no histórico.</Hint>
    </div>

    {!turns.length && !pending && <Hint>Nenhuma pergunta ainda. Por exemplo: “Quais juros são pedidos?”</Hint>}

    <ol className="space-y-5" aria-label="Histórico da conversa">
      {turns.map(turn => <li key={turn.id} className="space-y-3">
        <p className="ml-auto max-w-prose rounded-2xl rounded-br-md bg-brand-soft px-4 py-2.5 text-sm text-brand">{turn.question}</p>
        <div className="max-w-prose space-y-3 rounded-2xl bg-sunk/60 p-4 ring-1 ring-line">
          <AnswerMarkdown text={turn.answer} documents={(turn.sources || []).map((id: string): SourceDoc => ({id, title: pieces.get(id)?.title || id}))}
            docLink={docLink}/>
          <SourceList ids={turn.sources || []} pieces={pieces} docLink={docLink}/>
          <p className="text-xs text-mute">{turn.actor} · {turn.date}</p>
        </div>
      </li>)}
      {pending && <li className="space-y-3">
        <p className="ml-auto max-w-prose rounded-2xl rounded-br-md bg-brand-soft px-4 py-2.5 text-sm text-brand">{pending.question}</p>
        {pending.error ? <Notice tone="danger" role="alert" action={<Button size="sm" onClick={() => ask(pending.question)}>Tentar de novo</Button>}>
          {pending.error}</Notice>
          : pending.answer ? <div className="max-w-prose rounded-2xl bg-sunk/60 p-4 ring-1 ring-line">
            <AnswerMarkdown text={pending.answer.answer} documents={pending.answer.documents} docLink={docLink}/>
          </div>
          : <div role="status" className="max-w-prose space-y-3 rounded-2xl bg-paper p-4 ring-1 ring-line">
            <p className="flex items-center gap-2 text-sm text-mute">
              <RefreshCw size={14} className="animate-spin" aria-hidden="true"/>
              {pending.sources ? `Lendo ${pending.sources.length} fonte(s) da sala…` : 'Procurando nas peças da sala…'}</p>
            <Skeleton className="h-3.5 w-11/12"/><Skeleton className="h-3.5 w-8/12"/>
          </div>}
        {pending.sources && !pending.error && <SourceList ids={pending.sources.map(d => d.id)} pieces={pieces} docLink={docLink}/>}
      </li>}
    </ol>

    <form className="flex items-end gap-2" onSubmit={e => {e.preventDefault(); void ask(question)}}>
      <label className="min-w-0 flex-1">
        <span className="sr-only">Pergunta sobre a sala</span>
        <input value={question} maxLength={1500} onChange={e => setQuestion(e.target.value)} disabled={Boolean(pending)}
          placeholder="Pergunte sobre as peças desta sala" className={fieldClass}/>
      </label>
      <Button type="submit" variant="primary" disabled={Boolean(pending) || !question.trim()}><Send size={15} aria-hidden="true"/> Perguntar</Button>
    </form>
  </div>
}
