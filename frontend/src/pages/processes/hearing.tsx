import { useEffect, useState, type ReactNode } from 'react'
import { FileText, Trash2 } from 'lucide-react'
import { ApiError, api, download, waitForJob } from '../../lib/api'
import { cn, day } from '../../lib/utils'
import type { Argument, DocLink, HearingDossier, HearingLoose, HearingSimulation, HearingStep, HearingThesis, HearingTraining, Side, Tone } from '../../lib/types'
import { Badge, Button, Hint, Notice, SectionTitle, Skeleton } from '../../components/ui'

/** Teses do cliente por simulação (`docs/specs/simulador-audiencia.md`, seção 3.1). */
export const MAX_THESES = 5
/** Resposta escrita ao juiz no modo treino (spec fase 4: de 1 a 1500 caracteres). */
const MAX_ANSWER = 1500
/** Tese em rascunho (spec fase 4, tela): até 400 caracteres depois de tirar os espaços. */
export const MAX_DRAFT = 400
const trainField = 'w-full min-w-0 rounded-lg border border-line-strong bg-paper px-3 py-2 text-sm text-ink shadow-sm transition placeholder:text-faint hover:border-faint focus:border-brand focus:outline-none focus:ring-4 focus:ring-brand/10'
const strongWeakness = ['norma_problema', 'impugnada', 'rejeitada', 'sem_rebate']
const weaknessTone = (code: string): Tone => strongWeakness.includes(code) ? 'red' : 'amber'

/** Corpo de POST .../hearing/prep e .../hearing/simulations: `rascunho` só quando o texto não está vazio. */
function requestBody(theses: string[], draft: string) {
  return draft ? {theses, rascunho: draft} : {theses}
}

/** Simulador de audiência, fases 1 e 2 (spec seção 6, itens 1 a 4): escolha de até 5 teses do cliente, preparação sem IA,
 * simulação com os três agentes (como tarefa) e resultado em quatro blocos. */
export function HearingPanel({processId, client, theses, edit, docLink}: {processId: string; client: Side | null; theses: Argument[];
  edit: (section?: string) => void; docLink: DocLink}) {
  const [picked, setPicked] = useState<string[]>([])
  const [draft, setDraft] = useState('')
  const [dossier, setDossier] = useState<HearingDossier | null>(null)
  const [error, setError] = useState('')
  const [simulation, setSimulation] = useState<HearingSimulation | null>(null)
  const [stage, setStage] = useState<string | null>(null)
  const [simError, setSimError] = useState('')
  // 503 do servidor: sem provedor de IA aprovado e configurado. O botão fica desativado até recarregar a tela.
  const [blocked, setBlocked] = useState(false)
  // Histórico das simulações da sala (spec seção 6, item 5). `null` enquanto carrega.
  const [history, setHistory] = useState<HearingSimulation[] | null>(null)
  const [historyError, setHistoryError] = useState('')
  const [deleteError, setDeleteError] = useState('')
  const base = '/processes/' + encodeURIComponent(processId) + '/hearing/simulations'
  // Só vale o que ainda está no quadro: tese apagada ou desconfirmada sai da simulação.
  const ids = picked.filter(id => theses.some(t => t.id === id))
  const key = ids.join(',')
  // Rascunho (spec fase 4): sem espaços nas pontas. Conta no limite de teses e vai como `rascunho` no corpo.
  const text = draft.trim()
  const draftLong = text.length > MAX_DRAFT
  const total = ids.length + (text ? 1 : 0)
  const overLimit = total > MAX_THESES
  const canSimulate = total > 0 && !overLimit && !draftLong

  useEffect(() => {
    let alive = true
    let timer: number | undefined
    setError('')
    setDossier(null)
    setSimulation(null)
    setSimError('')
    // Espera a digitação parar antes de pedir a preparação; com limite ou rascunho inválidos, não pede.
    if (canSimulate) timer = window.setTimeout(() => {
      api('/processes/' + encodeURIComponent(processId) + '/hearing/prep', requestBody(key ? key.split(',') : [], text))
        .then((data: HearingDossier) => {if (alive) setDossier(data)})
        .catch((e: Error) => {if (alive) setError(e.message)})
    }, 300)
    return () => {alive = false; window.clearTimeout(timer)}
  }, [processId, key, text, canSimulate])

  useEffect(() => {
    setHistory(null)
    setDeleteError('')
    reloadHistory()
  }, [base])

  function reloadHistory() {
    return api(base)
      .then((data: HearingSimulation[]) => {setHistory(data); setHistoryError('')})
      .catch((e: Error) => setHistoryError(e.message))
  }

  // A simulação é uma tarefa: o job informa a etapa; ao concluir, a simulação é lida pelo GET por id.
  async function simulate() {
    setSimError(''); setSimulation(null); setStage('na fila')
    try {
      const job = await api(base, requestBody(ids, text))
      const done = await waitForJob(job.id, setStage)
      if (!done.result?.id) throw new Error('A simulação não devolveu identificador.')
      setSimulation(await api(base + '/' + encodeURIComponent(done.result.id)))
    } catch (e) {
      if (e instanceof ApiError && e.status === 503) setBlocked(true)
      setSimError((e as Error).message)
    } finally {
      setStage(null)
      void reloadHistory()
    }
  }

  // Mostra no bloco de resultado uma simulação anterior, lida pelo GET por id.
  async function open(sim: string) {
    setSimError('')
    try {
      setSimulation(await api(base + '/' + encodeURIComponent(sim)))
    } catch (e) {
      setSimError((e as Error).message)
    }
  }

  // Apaga só depois de confirmar. Recusa do servidor (403, por exemplo) aparece na tela sem derrubá-la.
  async function remove(sim: HearingSimulation) {
    if (!confirm(`Apagar a simulação de ${day(sim.date)}? Ela sai do histórico e não pode ser recuperada.`)) return
    setDeleteError('')
    try {
      await api('/processes/' + encodeURIComponent(processId) + '/hearing/simulations/' + encodeURIComponent(sim.id), undefined, 'DELETE')
      if (simulation?.id === sim.id) setSimulation(null)
    } catch (e) {
      setDeleteError((e as Error).message)
    }
    void reloadHistory()
  }

  if (!client) return <Notice tone="warn" action={<Button size="sm" variant="primary" onClick={() => edit()}>Completar ficha</Button>}>
    Defina o lado do cliente para simular a audiência.
  </Notice>

  const full = total >= MAX_THESES
  return <div className="space-y-6">
    <section aria-label="Escolha das teses" className="space-y-3">
      <SectionTitle count={total} hint={full ? `Limite de ${MAX_THESES} teses atingido.` : `Escolha até ${MAX_THESES} teses.`}>
        Teses do cliente · {client}</SectionTitle>
      {theses.length ? <ul className="grid gap-2 md:grid-cols-2">
        {theses.map(arg => {
          const on = ids.includes(arg.id)
          return <li key={arg.id}>
            <label className={cn('flex cursor-pointer items-start gap-3 rounded-xl p-3 ring-1 ring-inset transition-colors',
              on ? 'bg-brand-soft/40 ring-brand/30' : 'bg-paper ring-line', !on && full && 'opacity-60')}>
              <input type="checkbox" className="mt-1 size-4 shrink-0 accent-brand" checked={on} disabled={!on && full}
                onChange={() => setPicked(current => current.includes(arg.id) ? current.filter(id => id !== arg.id)
                  : [...current, arg.id])}/>
              <span className="min-w-0 space-y-1.5">
                <span className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-[11px] text-mute">{arg.id}</span><Badge tone="muted">{arg.kind}</Badge>
                </span>
                <span className="block text-sm leading-relaxed text-ink">{arg.text}</span>
              </span>
            </label>
          </li>
        })}
      </ul> : <Hint>Nenhuma tese confirmada do cliente. Confirme uma tese no Quadro para testá-la.</Hint>}
      <label className="block space-y-1.5 rounded-xl bg-sunk/60 p-3 ring-1 ring-line">
        <span className="text-sm font-medium text-ink">Testar tese em rascunho</span>
        <span className="block text-xs text-mute">Texto livre, sem cadastro no quadro. Conta no limite de {MAX_THESES} teses.</span>
        <textarea value={draft} rows={2} placeholder="Escreva a tese que quer testar" onChange={e => setDraft(e.target.value)}
          className={trainField}/>
        <span className={cn('block text-right text-xs tabular-nums', draftLong ? 'text-danger' : 'text-mute')}>
          {text.length}/{MAX_DRAFT} caracteres</span>
      </label>
    </section>

    <section aria-label="Preparação da audiência" aria-live="polite" className="space-y-4">
      {!total ? <Hint>Escolha de 1 a {MAX_THESES} teses, ou escreva um rascunho, para ver os pontos fracos.</Hint>
        : overLimit ? <Notice tone="warn">São {total} teses contando o rascunho. O limite é {MAX_THESES}: tire uma tese ou apague o rascunho.</Notice>
        : draftLong ? <Notice tone="warn">O rascunho tem mais de {MAX_DRAFT} caracteres. Encurte o texto para ver os pontos fracos.</Notice>
        : error ? <Notice tone="danger" role="alert">{error}</Notice>
        : !dossier ? <div role="status" aria-label="Carregando preparação" className="space-y-3">
          <Skeleton className="h-16 rounded-xl"/><Skeleton className="h-32 rounded-xl"/></div>
        : <Preparation dossier={dossier}/>}
    </section>

    <section aria-label="Simulação da audiência" className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" disabled={!canSimulate || !!stage || blocked} onClick={simulate}>Simular audiência</Button>
        {stage && <span role="status" className="text-sm text-mute">Etapa: {stage}</span>}
      </div>
      {simError && <Notice tone="danger" role="alert">{simError}</Notice>}
      {simulation && <div className="space-y-4">
        <p className="text-xs text-mute">Simulação de {day(simulation.date)}</p>
        {simulation.rascunho && <p className="text-xs text-ink-2">Tese em rascunho: {simulation.rascunho}</p>}
        <SimulationResult key={simulation.id} processId={processId} simulation={simulation} docLink={docLink}/>
      </div>}
    </section>

    <section aria-label="Simulações anteriores" className="space-y-3">
      <SectionTitle count={history?.length}>Simulações anteriores</SectionTitle>
      {deleteError && <Notice tone="danger" role="alert">{deleteError}</Notice>}
      {historyError && <Notice tone="danger" role="alert">{historyError}</Notice>}
      {!history ? !historyError && <div role="status" aria-label="Carregando simulações anteriores">
          <Skeleton className="h-14 rounded-xl"/></div>
        : !history.length ? <Hint>Nenhuma simulação ainda. Ao simular, o resultado fica guardado aqui.</Hint>
        : <ul className="divide-y divide-line overflow-hidden rounded-xl bg-paper ring-1 ring-line">
          {history.map(sim => <li key={sim.id} className="flex flex-wrap items-center gap-3 p-3">
            <button type="button" onClick={() => open(sim.id)}
              className="flex min-w-0 flex-1 cursor-pointer flex-wrap items-center gap-x-3 gap-y-1 rounded-md text-left hover:text-brand">
              <span className="text-sm font-medium text-ink">{day(sim.date)}</span>
              <span className="font-mono text-xs text-mute">{sim.theses.join(', ')}</span>
              {sim.rascunho && <span className="min-w-0 break-words text-xs text-ink-2">Tese em rascunho: {sim.rascunho}</span>}
              {sim.outdated && <Badge tone="amber">Desatualizada</Badge>}
            </button>
            <RoteiroButton processId={processId} sim={sim}/>
            <Button size="sm" variant="ghost" className="text-danger hover:bg-danger-soft" onClick={() => remove(sim)}>
              <Trash2 size={14} aria-hidden="true"/>Apagar</Button>
          </li>)}
        </ul>}
    </section>
  </div>
}

function Preparation({dossier}: {dossier: HearingDossier}) {
  return <>
    {dossier.missing.length > 0 && <Notice tone="warn" title="Peças que faltam">
      <ul className="flex flex-wrap gap-1.5">{dossier.missing.map(name => <li key={name}>
        <Badge tone="amber">Sem {name} nos autos</Badge></li>)}</ul>
    </Notice>}
    <div className="grid items-start gap-4 md:grid-cols-2">
      {dossier.theses.map(thesis => <ThesisCheck key={thesis.id} thesis={thesis} dossier={dossier}/>)}
    </div>
  </>
}

function ThesisCheck({thesis, dossier}: {thesis: HearingThesis; dossier: HearingDossier}) {
  const weak = dossier.weaknesses[thesis.id] ?? []
  // `rebuts` do oponente aponta para esta tese (ataque); `rebuts` desta tese aponta para o oponente (resposta).
  const attacks = dossier.opposing.filter(o => o.rebuts.includes(thesis.id))
  const answers = dossier.opposing.filter(o => thesis.rebuts.includes(o.id))
  return <article className="min-w-0 space-y-3 rounded-xl bg-paper p-4 shadow-card ring-1 ring-line">
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="font-mono text-[11px] text-mute">{thesis.id}</span>{thesis.kind && <Badge tone="muted">{thesis.kind}</Badge>}
    </div>
    <p className="text-sm leading-relaxed text-ink">{thesis.text}</p>
    {weak.length ? <ul className="space-y-2">{weak.map(w => <li key={w.code} className="space-y-1">
      <Badge tone={weaknessTone(w.code)}>{w.label}</Badge>
      <p className="text-xs leading-relaxed text-ink-2">{w.detail}</p>
    </li>)}</ul> : <Hint>Nenhum ponto fraco determinístico nesta tese.</Hint>}
    {(attacks.length > 0 || answers.length > 0) && <ul className="space-y-1 border-t border-line pt-3 text-xs text-ink-2">
      {attacks.map(o => <li key={o.id}><strong className="font-semibold">Rebate esta tese:</strong> {o.text}</li>)}
      {answers.map(o => <li key={o.id}><strong className="font-semibold">Esta tese rebate:</strong> {o.text}</li>)}
    </ul>}
  </article>
}

/** Resultado da simulação em quatro blocos com título (spec seção 6, item 4). Fonte de peça da sala vira link pelo
 * `docLink`. Fonte do acervo (`LEX-n`) não é peça da sala e fica como identificador. Item sem fonte vai por último. */
function SimulationResult({processId, simulation, docLink}: {processId: string; simulation: HearingSimulation; docLink: DocLink}) {
  const {dossier, result} = simulation
  if (result.status === 'unavailable') return <Notice tone="warn" title="Simulação sem resposta">
    Nenhuma etapa da simulação obteve resposta do modelo. Tente de novo.
  </Notice>
  const pieces = new Map(dossier.pieces.map(piece => [piece.id, piece.title]))
  const entries = Object.entries(result.por_tese)
  const thesisLabel = (id: string) => <p className="text-xs font-medium text-mute">
    {id} · {dossier.theses.find(thesis => thesis.id === id)?.text ?? ''}</p>
  const sources = (ids: string[]) => ids.length === 0 ? null : <ul className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
    {[...new Set(ids)].map(id => <li key={id}>{pieces.has(id)
      ? docLink(id, pieces.get(id))
      : <span className="font-mono text-mute">{id}</span>}</li>)}</ul>
  const loose = (passos: string[]) => [...result.sem_fonte, ...entries.flatMap(([, entry]) => entry.sem_fonte)]
    .filter(item => passos.includes(item.passo))

  return <div className="space-y-4">
    <RoteiroButton processId={processId} sim={simulation}/>
    <Block title="Roteiro">
      <Items value={result.roteiro} empty="Nenhum tema no roteiro." render={step => <>
        <p className="font-medium text-ink">{step.tema}</p>
        {step.pontos.length > 0 && <ul className="list-disc space-y-0.5 pl-5 text-xs text-ink-2">
          {step.pontos.map((point, i) => <li key={i}>{point}</li>)}</ul>}
        {step.teses.length > 0 && <p className="text-xs text-mute">Teses: {step.teses.join(', ')}</p>}
        {sources(step.fontes)}
      </>}/>
      <Loose items={loose(['roteiro'])}/>
    </Block>

    <Block title="Perguntas do juiz">
      {entries.map(([id, entry]) => <div key={id} className="space-y-2">
        {thesisLabel(id)}
        <Items value={entry.perguntas} empty="Nenhuma pergunta para esta tese." render={(question, index) => <>
          <p><strong className="font-semibold">Para {question.para}:</strong> {question.texto}</p>
          <p className="text-xs text-ink-2">Motivo: {question.motivo}</p>
          {sources(question.fontes)}
          <TrainAnswer processId={processId} simulation={simulation} thesis={id} index={index} sources={sources}/>
        </>}/>
      </div>)}
      <Loose items={loose(['perguntas'])}/>
    </Block>

    <Block title="Pontos fracos e lacunas">
      {entries.map(([id, entry]) => <div key={id} className="space-y-2">
        {thesisLabel(id)}
        <p className="text-xs font-medium text-ink-2">Pontos fracos</p>
        <Items value={entry.pontos_fracos} empty="Nenhum ponto fraco apontado." render={point => <>
          <p>{point.texto}</p>
          {sources(point.fontes)}
        </>}/>
        <p className="text-xs font-medium text-ink-2">Lacunas</p>
        <Items value={entry.lacunas} empty="Nenhuma lacuna apontada." render={gap => <p>{gap.texto}</p>}/>
      </div>)}
      <p className="text-xs font-medium text-ink-2">Temas sem prova</p>
      <Items value={result.temas_sem_prova} empty="Nenhum tema sem prova nas fontes." render={topic => <>
        <p>{topic.texto}</p>
        {sources(topic.fontes)}
      </>}/>
      <Loose items={loose(['pontos_fracos', 'temas_sem_prova'])}/>
    </Block>

    <Block title="Contra-argumentos">
      {entries.map(([id, entry]) => {
        const answers = Array.isArray(entry.respostas) ? entry.respostas : null
        return <div key={id} className="space-y-2">
          {thesisLabel(id)}
          <Items value={entry.contra_argumentos} empty="Nenhum contra-argumento para esta tese." render={attack => {
            const answer = answers?.find(item => item.contra === attack.texto)
            return <>
              <p>{attack.texto}</p>
              <p className="text-xs text-ink-2"><strong className="font-semibold">Resposta do cliente:</strong>{' '}
                {answer ? answer.texto : answers ? 'Sem resposta correspondente.' : 'Etapa indisponível'}</p>
              {sources([...attack.fontes, ...(answer?.fontes ?? [])])}
            </>
          }}/>
        </div>
      })}
      <Loose items={loose(['contra_argumentos', 'respostas'])}/>
    </Block>
  </div>
}

/** Baixa o roteiro da simulação em DOCX (`docs/specs/simulador-audiencia.md`, seção 11, item 2). Simulação sem resposta do
 * modelo (`unavailable`) não tem roteiro: o botão não aparece (a rota responde 409). Falha do download aparece abaixo do botão. */
function RoteiroButton({processId, sim}: {processId: string; sim: HearingSimulation}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (sim.result.status === 'unavailable') return null
  async function save() {
    setBusy(true); setError('')
    try {
      await download('/processes/' + encodeURIComponent(processId) + '/hearing/simulations/' + encodeURIComponent(sim.id)
        + '/roteiro.docx', 'roteiro-' + sim.id + '.docx')
    } catch (e) {
      setError((e as Error).message)
    } finally {setBusy(false)}
  }
  return <div className="space-y-1">
    <Button size="sm" disabled={busy} onClick={save}><FileText size={15} aria-hidden="true"/>Baixar roteiro (DOCX)</Button>
    {error && <p role="alert" className="text-xs text-danger">{error}</p>}
  </div>
}

/** Bloco de resultado com título. */
function Block({title, children}: {title: string; children: ReactNode}) {
  return <section aria-label={title} className="space-y-3 rounded-xl bg-paper p-4 shadow-card ring-1 ring-line">
    <SectionTitle>{title}</SectionTitle>
    {children}
  </section>
}

/** Itens de um passo. "Etapa indisponível" quando o modelo não respondeu a esse passo. `index` é a posição do item na lista. */
function Items<T>({value, empty, render}: {value: HearingStep<T>; empty: string; render: (item: T, index: number) => ReactNode}) {
  if (!Array.isArray(value)) return <Hint>Etapa indisponível</Hint>
  if (!value.length) return <Hint>{empty}</Hint>
  return <ul className="space-y-3">{value.map((item, i) => <li key={i} className="min-w-0 space-y-1 text-sm leading-relaxed text-ink">
    {render(item, i)}
  </li>)}</ul>
}

/** Modo treino (spec fase 4, tela): o advogado escreve a resposta à pergunta e o juiz devolve as lacunas. A resposta não
 * é gravada; o texto do 503 e outras falhas aparecem abaixo do botão. `index` é a posição da pergunta em `por_tese`. */
function TrainAnswer({processId, simulation, thesis, index, sources}: {processId: string; simulation: HearingSimulation;
  thesis: string; index: number; sources: (ids: string[]) => ReactNode}) {
  const [open, setOpen] = useState(false)
  const [answer, setAnswer] = useState('')
  const [stage, setStage] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [training, setTraining] = useState<HearingTraining | null>(null)
  const url = '/processes/' + encodeURIComponent(processId) + '/hearing/simulations/' + encodeURIComponent(simulation.id) + '/treino'

  async function send() {
    setError(''); setTraining(null); setStage('na fila')
    try {
      const job = await api(url, {tese: thesis, pergunta: index, resposta: answer})
      const done = await waitForJob(job.id, setStage)
      const data = done.result as HearingTraining | undefined
      if (!data) throw new Error('O juiz não devolveu resultado.')
      setTraining(data)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setStage(null)
    }
  }

  return <div className="space-y-3">
    <Button size="sm" aria-expanded={open} onClick={() => setOpen(current => !current)}>Treinar resposta</Button>
    {open && <div className="space-y-2 rounded-lg bg-sunk p-3 ring-1 ring-line">
      <label className="block space-y-1">
        <span className="text-xs font-medium text-ink-2">Sua resposta à pergunta</span>
        <textarea value={answer} rows={4} maxLength={MAX_ANSWER} onChange={e => setAnswer(e.target.value)} className={trainField}/>
      </label>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs tabular-nums text-mute">{answer.length}/{MAX_ANSWER} caracteres</span>
        <Button size="sm" variant="primary" disabled={!answer.trim() || !!stage} onClick={send}>Enviar ao juiz</Button>
      </div>
      {stage && <span role="status" className="text-sm text-mute">Etapa: {stage}</span>}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </div>}
    {training && (training.status === 'unavailable'
      ? <Notice tone="warn">O juiz não respondeu a esta resposta. Tente de novo.</Notice>
      : <div className="space-y-2">
        <p className="text-xs font-medium text-ink-2">Lacunas da resposta</p>
        <Items value={training.lacunas} empty="Nenhuma lacuna apontada." render={gap => <>
          <p>{gap.texto}</p>
          {sources(gap.fontes)}
        </>}/>
        <Loose items={training.sem_fonte}/>
      </div>)}
  </div>
}

/** Itens sem fonte nas peças, por último, com o aviso da spec 2.2. */
function Loose({items}: {items: HearingLoose[]}) {
  if (!items.length) return null
  return <Notice tone="warn" title="Hipótese do modelo, sem fonte nas peças">
    <ul className="space-y-1">{items.map((item, i) => <li key={i}>{item.texto ?? item.tema}</li>)}</ul>
  </Notice>
}
